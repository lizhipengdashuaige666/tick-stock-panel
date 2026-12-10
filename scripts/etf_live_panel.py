#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
场内 ETF 实时监控面板（只观察场内 ETF，T+0 / T+1 全覆盖）

数据源（与日常在用的那两个一致，无需 key）：
  · 清单/快照：东财  push2.eastmoney.com/api/qt/clist/get   fs=b:MK0021,b:MK0022
  · 实时报价：腾讯  qt.gtimg.cn/q=sh510300,sz159915,...

用法：
  python scripts/etf_live_panel.py            # 启动面板 http://127.0.0.1:8770
  python scripts/etf_live_panel.py --once     # 只跑一次，打印统计并落盘 JSON
  python scripts/etf_live_panel.py --port 8790
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import sys
import threading
import time
import urllib.request
import urllib.error
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# ---------------------------------------------------------------- 网络基础
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) tick-stock-panel/etf-live"
TIMEOUT = 12

EASTMONEY_LIST = (
    "https://push2.eastmoney.com/api/qt/clist/get"
    "?pn={pn}&pz={pz}&po=1&np=1&fltt=2&invt=2&fid=f3"
    "&fs=b:MK0021,b:MK0022"
    "&fields=f12,f13,f14,f2,f3,f4,f5,f6,f15,f16,f17,f18,f20,f21"
)
TENCENT_Q = "https://qt.gtimg.cn/q={codes}"


def _get(url: str, encoding: str | None = None) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": "https://quote.eastmoney.com/"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        raw = r.read()
    if encoding:
        return raw.decode(encoding, errors="replace")
    return raw.decode("utf-8", errors="replace")


# ---------------------------------------------------------------- T+0 / T+1 判定
# 场内 ETF 的 T+0 只有四类：跨境(QDII)、债券、货币、商品(黄金/白银/期货类)。
T0_STRONG = (
    # 跨境 / QDII
    "港股", "香港", "恒生", "H股", "中概", "海外", "全球", "国际",
    "纳指", "纳斯达克", "标普", "道琼斯", "道指", "美国",
    "日经", "日本", "东京", "德国", "法国", "欧洲", "英国",
    "东南亚", "亚太", "越南", "印度", "沙特", "新兴市场", "MSCI",
    # 债券
    "国债", "政金债", "信用债", "可转债", "转债", "城投债", "短融",
    "公司债", "地方债", "债券", "金融债", "科创债", "绿色债",
    # 货币 / 现金
    "货币", "现金", "保证金", "添益", "快线",
    # 商品
    "黄金", "白银", "豆粕", "能源化工", "原油", "商品", "有色期货",
    "铜期货", "铝期货", "期货",
)
# 名字里带上面字样但其实还是 A 股股票 ETF（T+1）的，强制拉回
T0_EXCLUDE = (
    "黄金股", "黄金股票", "有色", "能源etf", "能源50", "煤炭", "石油",
    "油气", "资源", "矿业", "稀土", "钢铁",
)
T0_EXCLUDE_UNLESS = ("期货", "商品", "etf商品")


def classify(name: str) -> tuple[bool, str]:
    """返回 (是否 T+0, 品类)。"""
    n = (name or "").upper().replace(" ", "")
    nl = n.lower()

    def hit(kws):
        return any(k.upper() in n for k in kws)

    # 1) 类别判定
    cat = "股票型"
    if hit(["港股", "香港", "恒生", "H股", "中概", "海外", "全球", "国际",
            "纳指", "纳斯达克", "标普", "道琼斯", "道指", "美国",
            "日经", "日本", "东京", "德国", "法国", "欧洲", "英国",
            "东南亚", "亚太", "越南", "印度", "沙特", "新兴市场", "MSCI"]):
        cat = "跨境QDII"
    elif hit(["国债", "政金债", "信用债", "可转债", "转债", "城投债", "短融",
              "公司债", "地方债", "债券", "金融债", "科创债", "绿色债"]):
        cat = "债券"
    elif hit(["货币", "现金", "保证金", "添益", "快线"]):
        cat = "货币"
    elif hit(["黄金", "白银", "豆粕", "能源化工", "原油", "商品", "期货"]):
        cat = "商品"

    # 2) T+0 判定
    is_t0 = cat in ("跨境QDII", "债券", "货币", "商品")
    if is_t0 and cat == "商品":
        # 黄金股 / 有色金属 / 能源 / 稀土 这类是 A 股股票 ETF，T+1
        if hit(["黄金股", "黄金股票"]):
            is_t0, cat = False, "股票型"
        elif hit(["有色", "能源", "煤炭", "石油", "油气", "资源", "矿业", "稀土", "钢铁"]) \
                and not hit(["期货", "商品"]):
            is_t0, cat = False, "股票型"
    if is_t0 and cat == "跨境QDII":
        if hit(["黄金股"]):
            is_t0, cat = False, "股票型"
    return is_t0, cat


STYLE_KEYS = [
    ("宽基", ["沪深300", "上证50", "中证500", "中证1000", "中证2000", "中证100",
              "中证200", "中证800", "创业板", "科创50", "科创100", "科创200",
              "北证50", "深证100", "上证180", "上证380", "A500", "A50", "A100",
              "双创", "深成", "上证综指", "中证全指", "超大盘", "大盘", "中盘", "小盘"]),
    ("红利/价值", ["红利", "低波", "价值", "质量", "股息", "自由现金流", "基本面", "成长", "动quant", "质量"]),
    ("科技", ["芯片", "半导体", "集成电路", "软件", "计算机", "通信", "5G", "云计算",
              "大数据", "人工智能", "AI", "机器人", "消费电子", "电子", "信创", "游戏",
              "传媒", "科创信息", "数字经济", "算力", "光模块", "存储"]),
    ("医药", ["医药", "医疗", "生物", "创新药", "疫苗", "中药", "CXO", "器械"]),
    ("消费", ["消费", "白酒", "食品", "饮料", "家电", "旅游", "养殖", "农业", "畜牧", "零售"]),
    ("新能源", ["新能源", "光伏", "电池", "储能", "锂电", "风电", "氢能", "碳中和", "新能源车", "有色", "稀土"]),
    ("金融", ["证券", "银行", "保险", "金融", "非银"]),
    ("周期/资源", ["煤炭", "钢铁", "化工", "建材", "石油", "油气", "资源", "矿业", "能源"]),
    ("军工/央企", ["军工", "国防", "央企", "国企", "一带一路", "国资"]),
    ("地产基建", ["地产", "房地产", "基建", "建筑"]),
]


def style_of(name: str) -> str:
    n = (name or "").upper()
    for label, kws in STYLE_KEYS:
        if any(k.upper() in n for k in kws):
            return label
    return "其他"


# ---------------------------------------------------------------- 数据抓取
def pull_universe() -> list[dict]:
    """东财全市场场内 ETF 清单（沪 b:MK0021 + 深 b:MK0022）。"""
    out: list[dict] = []
    pn = 1
    pz = 100          # 东财单页硬上限 100，pz>100 只返回 100 条
    total = None
    while True:
        url = EASTMONEY_LIST.format(pn=pn, pz=pz)
        js = None
        for attempt in range(4):          # 东财偶尔直接掐连接，重试即可
            try:
                js = json.loads(_get(url))
                break
            except Exception as e:
                if attempt == 3:
                    print(f"[warn] 东财清单第 {pn} 页失败(已重试4次): {e}", file=sys.stderr)
                else:
                    time.sleep(1.2 * (attempt + 1))
        if js is None:
            pn += 1
            if pn > 30:
                break
            continue
        data = (js or {}).get("data") or {}
        if total is None:
            total = data.get("total") or 0
        diff = data.get("diff") or []
        if not diff:
            break
        for d in diff:
            code = str(d.get("f12") or "").strip()
            if len(code) != 6 or not code.isdigit():
                continue
            market = d.get("f13")
            out.append({
                "code": code,
                "market": market,                       # 1=沪 0=深
                "symbol": ("sh" if market == 1 else "sz") + code,
                "name": str(d.get("f14") or "").strip(),
                "price": _num(d.get("f2")),
                "pct": _num(d.get("f3")),
                "chg": _num(d.get("f4")),
                "vol": _num(d.get("f5")),               # 手
                "amount": _num(d.get("f6")),            # 元
                "high": _num(d.get("f15")),
                "low": _num(d.get("f16")),
                "open": _num(d.get("f17")),
                "prev": _num(d.get("f18")),
                "mktcap": _num(d.get("f20")),
            })
        if total and len(out) >= total:
            break
        if len(diff) < pz:
            break
        pn += 1
        if pn > 30:
            break
        time.sleep(0.15)
    return out


def _num(v):
    if v is None or v == "-" or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def pull_tencent(symbols: list[str], chunk: int = 60) -> dict[str, dict]:
    """腾讯实时报价，返回 {symbol: {...}}。字段位见模块说明。"""
    out: dict[str, dict] = {}
    for i in range(0, len(symbols), chunk):
        batch = symbols[i:i + chunk]
        url = TENCENT_Q.format(codes=",".join(batch))
        try:
            txt = _get(url, encoding="gb18030")
        except Exception as e:
            print(f"[warn] 腾讯行情批次 {i//chunk+1} 失败: {e}", file=sys.stderr)
            continue
        for line in txt.split(";"):
            line = line.strip()
            if not line.startswith("v_"):
                continue
            head, _, body = line.partition("=")
            sym = head[2:].strip()
            p = body.strip().strip('"').split("~")
            if len(p) < 40:
                continue
            out[sym] = {
                "t_name": p[1],
                "t_price": _num(p[3]),
                "t_prev": _num(p[4]),
                "t_open": _num(p[5]),
                "t_vol": _num(p[6]),          # 手
                "t_time": p[30],
                "t_chg": _num(p[31]),
                "t_pct": _num(p[32]),
                "t_high": _num(p[33]),
                "t_low": _num(p[34]),
                "t_amount": _num(p[37]),      # 万元
                "t_turnover": _num(p[38]),    # 换手 %
                "t_amp": _num(p[43]) if len(p) > 43 else None,
            }
        time.sleep(0.05)
    return out


def build_rows() -> dict:
    uni = pull_universe()
    quotes = pull_tencent([r["symbol"] for r in uni])
    rows = []
    for r in uni:
        q = quotes.get(r["symbol"]) or {}
        name = q.get("t_name") or r["name"]
        price = q.get("t_price") if q.get("t_price") is not None else r["price"]
        pct = q.get("t_pct") if q.get("t_pct") is not None else r["pct"]
        amount_wan = q.get("t_amount")
        amount = amount_wan * 10000 if amount_wan is not None else r["amount"]
        is_t0, cat = classify(name)
        rows.append({
            "code": r["code"],
            "symbol": r["symbol"],
            "name": name,
            "price": price,
            "pct": pct,
            "chg": q.get("t_chg") if q.get("t_chg") is not None else r["chg"],
            "high": q.get("t_high") if q.get("t_high") is not None else r["high"],
            "low": q.get("t_low") if q.get("t_low") is not None else r["low"],
            "open": q.get("t_open") if q.get("t_open") is not None else r["open"],
            "prev": q.get("t_prev") if q.get("t_prev") is not None else r["prev"],
            "amount": amount,
            "amount_yi": round(amount / 1e8, 3) if amount else None,
            "turnover": q.get("t_turnover"),
            "amp": q.get("t_amp"),
            "t0": is_t0,
            "trade": "T+0" if is_t0 else "T+1",
            "category": cat,
            "style": style_of(name),
            "live": bool(q),
            "quote_time": q.get("t_time") or "",
        })
    rows.sort(key=lambda x: (x["pct"] is None, -(x["pct"] or 0)))
    t0 = [r for r in rows if r["t0"]]
    t1 = [r for r in rows if not r["t0"]]
    up = sum(1 for r in rows if (r["pct"] or 0) > 0)
    down = sum(1 for r in rows if (r["pct"] or 0) < 0)
    flat = len(rows) - up - down
    tot_amount = sum(r["amount"] or 0 for r in rows)

    def cat_stat(items):
        d: dict[str, int] = {}
        for r in items:
            d[r["category"]] = d.get(r["category"], 0) + 1
        return d

    return {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "source": {
            "universe": "eastmoney push2 clist b:MK0021,b:MK0022",
            "quote": "tencent qt.gtimg.cn",
        },
        "counts": {
            "total": len(rows),
            "t0": len(t0),
            "t1": len(t1),
            "up": up,
            "down": down,
            "flat": flat,
            "amount_yi": round(tot_amount / 1e8, 1),
            "live": sum(1 for r in rows if r["live"]),
        },
        "t0_by_category": cat_stat(t0),
        "t1_by_category": cat_stat(t1),
        "rows": rows,
    }


# ---------------------------------------------------------------- HTML
HTML = r"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>场内 ETF 实时 · T+0 / T+1</title>
<style>
:root{--bg:#0b0f14;--panel:#121821;--line:#1e2733;--txt:#e6edf3;--dim:#8b98a5;
--up:#ef4444;--down:#22c55e;--t0:#f59e0b;--t1:#38bdf8;--accent:#6366f1}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--txt);
font:14px/1.5 -apple-system,"Segoe UI","Microsoft YaHei",sans-serif}
header{position:sticky;top:0;z-index:9;background:linear-gradient(180deg,#0b0f14 70%,rgba(11,15,20,.85));
border-bottom:1px solid var(--line);padding:14px 20px 10px}
h1{margin:0 0 2px;font-size:17px;letter-spacing:.3px}
h1 b{color:var(--accent)}
.sub{color:var(--dim);font-size:12px}
.kpis{display:flex;gap:10px;flex-wrap:wrap;margin:12px 0 10px}
.kpi{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:8px 14px;min-width:96px}
.kpi .v{font-size:19px;font-weight:700;font-variant-numeric:tabular-nums}
.kpi .l{font-size:11px;color:var(--dim);letter-spacing:.5px}
.kpi.t0 .v{color:var(--t0)} .kpi.t1 .v{color:var(--t1)}
.kpi.up .v{color:var(--up)} .kpi.down .v{color:var(--down)}
.bar{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.chip{background:var(--panel);border:1px solid var(--line);color:var(--dim);
border-radius:999px;padding:5px 13px;font-size:12.5px;cursor:pointer;user-select:none;transition:.12s}
.chip:hover{border-color:#334155;color:var(--txt)}
.chip.on{background:var(--accent);border-color:var(--accent);color:#fff;font-weight:600}
.chip.on.t0{background:var(--t0);border-color:var(--t0);color:#111}
.chip.on.t1{background:var(--t1);border-color:var(--t1);color:#0b0f14}
input#q{background:var(--panel);border:1px solid var(--line);color:var(--txt);
border-radius:999px;padding:6px 14px;font-size:12.5px;outline:none;width:190px}
input#q:focus{border-color:var(--accent)}
main{padding:0 20px 60px}
table{width:100%;border-collapse:collapse;margin-top:10px;font-variant-numeric:tabular-nums}
th{position:sticky;top:0;background:#0f1520;color:var(--dim);font-weight:500;font-size:12px;
text-align:right;padding:9px 8px;border-bottom:1px solid var(--line);cursor:pointer;white-space:nowrap}
th:first-child,th:nth-child(2),td:first-child,td:nth-child(2){text-align:left}
th.l,td.l{text-align:left}
td{padding:7px 8px;border-bottom:1px solid #161d27;text-align:right;font-size:13px;white-space:nowrap}
tbody tr:hover{background:#151d28}
.code{color:var(--dim);font-size:12px;font-variant-numeric:tabular-nums}
.nm{max-width:260px;overflow:hidden;text-overflow:ellipsis}
.up{color:var(--up)} .down{color:var(--down)} .flat{color:var(--dim)}
.tag{display:inline-block;padding:1.5px 8px;border-radius:5px;font-size:11.5px;font-weight:700;letter-spacing:.4px}
.tag.t0{background:rgba(245,158,11,.16);color:var(--t0);border:1px solid rgba(245,158,11,.35)}
.tag.t1{background:rgba(56,189,248,.13);color:var(--t1);border:1px solid rgba(56,189,248,.3)}
.cat{color:var(--dim);font-size:12px}
.dot{display:inline-block;width:6px;height:6px;border-radius:50%;background:var(--down);margin-left:5px;vertical-align:middle}
.dot.off{background:#475569}
footer{color:var(--dim);font-size:11.5px;padding:16px 20px;border-top:1px solid var(--line)}
.err{background:#3b1219;border:1px solid #7f1d1d;color:#fecaca;padding:10px 14px;
border-radius:8px;margin:12px 20px;font-size:12.5px;display:none}
</style></head><body>
<header>
  <h1>场内 ETF 实时 · <b>T+0 / T+1</b> 全覆盖</h1>
  <div class="sub" id="ts">载入中…</div>
  <div class="kpis" id="kpis"></div>
  <div class="bar" id="filters">
    <div class="chip on" data-k="trade" data-v="all">全部</div>
    <div class="chip t0" data-k="trade" data-v="T+0">T+0</div>
    <div class="chip t1" data-k="trade" data-v="T+1">T+1</div>
    <span style="width:12px"></span>
    <div class="chip on" data-k="cat" data-v="all">全部品类</div>
    <div class="chip" data-k="cat" data-v="股票型">股票型</div>
    <div class="chip" data-k="cat" data-v="跨境QDII">跨境QDII</div>
    <div class="chip" data-k="cat" data-v="债券">债券</div>
    <div class="chip" data-k="cat" data-v="货币">货币</div>
    <div class="chip" data-k="cat" data-v="商品">商品</div>
    <span style="flex:1"></span>
    <input id="q" placeholder="搜索代码 / 名称">
  </div>
</header>
<div class="err" id="err"></div>
<main>
<table>
<thead><tr>
  <th class="l" data-s="code">代码</th>
  <th class="l" data-s="name">名称</th>
  <th data-s="price">现价</th>
  <th data-s="pct">涨跌幅</th>
  <th data-s="chg">涨跌</th>
  <th data-s="amount">成交额</th>
  <th data-s="turnover">换手</th>
  <th data-s="amp">振幅</th>
  <th class="l" data-s="trade">交收</th>
  <th class="l" data-s="category">品类</th>
  <th class="l" data-s="style">细分</th>
</tr></thead>
<tbody id="tb"></tbody>
</table>
</main>
<footer id="ft"></footer>
<script>
let DATA=null, F={trade:'all', cat:'all'}, Q='', SORT={k:'pct', dir:-1};
const $=s=>document.querySelector(s);
const fmt2=v=>v==null?'-':(+v).toFixed(2);
const pctCls=v=>v==null?'flat':(v>0?'up':(v<0?'down':'flat'));
const pctTxt=v=>v==null?'-':((v>0?'+':'')+(+v).toFixed(2)+'%');
const amtTxt=v=>{ if(v==null) return '-'; const y=v/1e8; return y>=1?y.toFixed(2)+'亿':(v/1e4).toFixed(0)+'万'; };

function kpis(c){
  $('#kpis').innerHTML=`
   <div class="kpi"><div class="v">${c.total}</div><div class="l">场内ETF</div></div>
   <div class="kpi t0"><div class="v">${c.t0}</div><div class="l">T+0 可做</div></div>
   <div class="kpi t1"><div class="v">${c.t1}</div><div class="l">T+1</div></div>
   <div class="kpi up"><div class="v">${c.up}</div><div class="l">上涨</div></div>
   <div class="kpi down"><div class="v">${c.down}</div><div class="l">下跌</div></div>
   <div class="kpi"><div class="v">${c.amount_yi}</div><div class="l">成交额(亿)</div></div>
   <div class="kpi"><div class="v">${c.live}</div><div class="l">实时命中</div></div>`;
}

function render(){
  if(!DATA) return;
  kpis(DATA.counts);
  let rows=DATA.rows.filter(r=>{
    if(F.trade!=='all' && r.trade!==F.trade) return false;
    if(F.cat!=='all' && r.category!==F.cat) return false;
    if(Q){ const s=Q.toLowerCase(); if(!(r.code.includes(s)||r.name.toLowerCase().includes(s))) return false; }
    return true;
  });
  const {k,dir}=SORT;
  rows.sort((a,b)=>{
    let x=a[k],y=b[k];
    if(k==='trade'||k==='category'||k==='style'||k==='name'||k==='code'){
      x=String(x); y=String(y); return x.localeCompare(y,'zh')*dir;
    }
    if(x==null&&y==null) return 0; if(x==null) return 1; if(y==null) return -1;
    return (x-y)*dir;
  });
  $('#tb').innerHTML=rows.map(r=>`<tr>
    <td class="l code">${r.code}</td>
    <td class="l nm" title="${r.name}">${r.name}<span class="dot ${r.live?'':'off'}"></span></td>
    <td>${fmt2(r.price)}</td>
    <td class="${pctCls(r.pct)}">${pctTxt(r.pct)}</td>
    <td class="${pctCls(r.chg)}">${r.chg==null?'-':(r.chg>0?'+':'')+fmt2(r.chg)}</td>
    <td>${amtTxt(r.amount)}</td>
    <td>${r.turnover==null?'-':fmt2(r.turnover)+'%'}</td>
    <td>${r.amp==null?'-':fmt2(r.amp)+'%'}</td>
    <td class="l"><span class="tag ${r.t0?'t0':'t1'}">${r.trade}</span></td>
    <td class="l cat">${r.category}</td>
    <td class="l cat">${r.style}</td>
  </tr>`).join('');
  $('#ts').textContent=`数据时间 ${DATA.generated_at} · 共 ${rows.length} 只（筛选后）· 东财清单 + 腾讯实时 · 每 5 秒刷新`;
  $('#ft').textContent='数据源：push2.eastmoney.com（ETF 清单） / qt.gtimg.cn（实时报价）。T+0 判定口径：跨境QDII、债券、货币、商品（黄金/白银/期货类）为 T+0，其余 A 股股票型 ETF 为 T+1。';
}

async function load(){
  try{
    const r=await fetch('/api/etf?t='+Date.now());
    if(!r.ok) throw new Error('HTTP '+r.status);
    DATA=await r.json();
    $('#err').style.display='none';
    render();
  }catch(e){
    $('#err').style.display='block';
    $('#err').textContent='拉取失败：'+e.message+'（面板进程还在的话会自动重试）';
  }
}

document.querySelectorAll('.chip').forEach(el=>el.onclick=()=>{
  const k=el.dataset.k, v=el.dataset.v;
  F[k]=v;
  document.querySelectorAll(`.chip[data-k="${k}"]`).forEach(x=>x.classList.toggle('on',x===el));
  render();
});
$('#q').oninput=e=>{Q=e.target.value.trim(); render();};
document.querySelectorAll('th[data-s]').forEach(th=>th.onclick=()=>{
  const k=th.dataset.s;
  SORT = (SORT.k===k)? {k, dir:-SORT.dir} : {k, dir:(k==='pct'||k==='amount'||k==='turnover'||k==='amp'||k==='price')?-1:1};
  render();
});
load(); setInterval(load,5000);
</script></body></html>
"""


# ---------------------------------------------------------------- 缓存
class Cache:
    def __init__(self, ttl: float = 4.0):
        self.ttl = ttl
        self.lock = threading.Lock()
        self.data: dict | None = None
        self.at = 0.0

    def get(self) -> dict:
        with self.lock:
            now = time.time()
            if self.data and now - self.at < self.ttl:
                return self.data
            data = build_rows()
            self.data, self.at = data, now
            return data


CACHE = Cache()


class Handler(BaseHTTPRequestHandler):
    server_version = "ETF-Live/1.0"

    def log_message(self, fmt, *args):
        pass

    def _send(self, code: int, body: bytes, ctype: str):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "no-store, no-cache")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            self._send(200, HTML.encode("utf-8"), "text/html; charset=utf-8")
        elif path == "/api/etf":
            try:
                data = CACHE.get()
                self._send(200, json.dumps(data, ensure_ascii=False).encode("utf-8"),
                           "application/json; charset=utf-8")
            except Exception as e:
                msg = json.dumps({"error": str(e)}, ensure_ascii=False)
                self._send(500, msg.encode("utf-8"), "application/json; charset=utf-8")
        else:
            self._send(404, b"not found", "text/plain")


def free_port(start: int) -> int:
    for p in range(start, start + 40):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", p))
                return p
            except OSError:
                continue
    return start


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8770)
    ap.add_argument("--once", action="store_true", help="只跑一次并落盘 JSON")
    ap.add_argument("--out", default=None, help="--once 时的输出路径")
    args = ap.parse_args()

    here = os.path.dirname(os.path.abspath(__file__))
    default_out = os.path.join(os.path.dirname(here), "data", "etf_live", "etf_live.json")

    if args.once:
        t0 = time.time()
        data = build_rows()
        out = args.out or default_out
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        c = data["counts"]
        print(f"ETF 总量 {c['total']}   T+0 {c['t0']}   T+1 {c['t1']}   "
              f"涨 {c['up']} / 跌 {c['down']}   成交额 {c['amount_yi']} 亿   实时命中 {c['live']}")
        print("T+0 品类分布:", data["t0_by_category"])
        print("T+1 品类分布:", data["t1_by_category"])
        print(f"落盘: {out}   耗时 {time.time()-t0:.1f}s")
        return

    port = free_port(args.port)
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{port}/"
    print("=" * 58)
    print("  场内 ETF 实时监控面板  (T+0 / T+1 全覆盖)")
    print(f"  {url}")
    print("  关闭窗口即停止")
    print("=" * 58)
    threading.Timer(1.0, lambda: os.system(f'start "" "{url}"')).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
