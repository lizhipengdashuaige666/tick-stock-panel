# -*- coding: utf-8 -*-
"""ETF 截面因子轮动：因子 IC 检验 + 参数稳健性 + 组合回测

数据: data/*.csv (腾讯前复权日线, 760 根)
原则:
  - 信号日 t 收盘算分, t+1 生效 (weights.shift(1)), 不做未来函数
  - 只做上升趋势 (close > ma60 且 ma20 > ma60 才进候选池), 空仓拿货币 ETF 收益
  - 成本: turnover * (佣金 0.02% + 滑点 0.03%) 单边
  - 结论必须可复现: 参数表全量打印, 不挑单点最优
"""
import json
import os
import numpy as np
import pandas as pd

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "data")
OUT = os.path.join(BASE, "out")
os.makedirs(OUT, exist_ok=True)

CASH = "sh511990"          # 货币 ETF = 空仓收益
COST_ONE_WAY = 0.0005      # 单边 5bp
ANN = 250.0

# ---------- 载入 ----------
meta = json.load(open(os.path.join(BASE, "universe.json"), encoding="utf-8"))
name_map = {m["code"]: m["name"] for m in meta}
group_map = {m["code"]: m["group"] for m in meta}

frames = {}
for c in name_map:
    p = os.path.join(DATA, f"{c}.csv")
    if not os.path.exists(p):
        continue
    df = pd.read_csv(p, dtype={"date": str})
    df["date"] = pd.to_datetime(df["date"])
    frames[c] = df.set_index("date").sort_index()

close = pd.DataFrame({c: d["close"] for c, d in frames.items()})
high = pd.DataFrame({c: d["high"] for c, d in frames.items()})
low = pd.DataFrame({c: d["low"] for c, d in frames.items()})
vol = pd.DataFrame({c: d["volume"] for c, d in frames.items()})
close = close.dropna(how="all").ffill()
high = high.reindex(close.index).ffill()
low = low.reindex(close.index).ffill()
vol = vol.reindex(close.index).ffill()

CODES = [c for c in close.columns if c != CASH]
close_c, high_c, low_c, vol_c = close[CODES], high[CODES], low[CODES], vol[CODES]
ret1 = close_c.pct_change()
cash_ret = close[CASH].pct_change().reindex(close.index).fillna(0.0)

print(f"交易日 {close.index[0].date()} ~ {close.index[-1].date()} 共 {len(close)} 天, 候选池 {len(CODES)} 只")

# ---------- 因子 ----------
def zs(df):
    """截面 z-score, 每日在池内标准化"""
    r = df.rank(axis=1, pct=True)
    return (r - 0.5) * 2.0     # 映射到 [-1,1], 对异常值比真 z 更稳

ma20 = close_c.rolling(20).mean()
ma60 = close_c.rolling(60).mean()
ma120 = close_c.rolling(120).mean()

F = {}
F["mom5"] = close_c / close_c.shift(5) - 1
F["mom20"] = close_c / close_c.shift(20) - 1
F["mom60"] = close_c / close_c.shift(60) - 1
F["mom120"] = close_c / close_c.shift(120) - 1
F["rev5"] = -F["mom5"]                                   # 短期反转
F["lowvol"] = -ret1.rolling(20).std()                     # 低波
F["prox60"] = close_c / close_c.rolling(60).max()          # 距 60 日高点
F["trend_a"] = close_c / ma20 - 1                          # 价格偏离 20 均
F["slope"] = ma20 / ma20.shift(10) - 1                     # 中期斜率
F["volratio"] = vol_c.rolling(5).mean() / vol_c.rolling(20).mean()  # 量能放大
F["accel"] = F["mom20"] - F["mom60"] / 3                   # 动量加速度

DIRN = {"mom5": 0, "mom20": 1, "mom60": 1, "mom120": 1, "rev5": 1,
        "lowvol": 1, "prox60": 1, "trend_a": 1, "slope": 1, "volratio": 1, "accel": 1}

ZF = {k: zs(v) for k, v in F.items()}

# ---------- 因子 IC (Spearman, 截面) ----------
def ic_table(fwd=5):
    fwd_ret = close_c.shift(-fwd) / close_c - 1
    rows = []
    for k, v in F.items():
        # 手算秩相关, 避开 scipy 依赖: 截面 rank 后取行内 Pearson
        ic = v.rank(axis=1).corrwith(fwd_ret.rank(axis=1), axis=1)
        ic = ic.dropna()
        if len(ic) < 60:
            continue
        ir = ic.mean() / ic.std() if ic.std() > 0 else np.nan
        # 分年度稳定性
        by_year = ic.groupby(ic.index.year).mean()
        pos_years = int((by_year > 0).sum())
        rows.append({"factor": k, "dir": DIRN[k], "mean_ic": ic.mean(),
                     "ic_ir": ir, "pos_rate": (ic > 0).mean(),
                     "years": len(by_year), "pos_years": pos_years,
                     "ic_2016_2023": np.nan})
    t = pd.DataFrame(rows).sort_values("ic_ir", ascending=False)
    return t

ic5 = ic_table(5)
ic20 = ic_table(20)
print("\n===== 因子 IC (未来 5 日) =====")
print(ic5.to_string(index=False, float_format=lambda x: f"{x: .3f}"))
print("\n===== 因子 IC (未来 20 日) =====")
print(ic20.to_string(index=False, float_format=lambda x: f"{x: .3f}"))

# ---------- 综合分 ----------
WEIGHT_SETS = {
    "动量":   {"mom20": .35, "mom60": .35, "mom120": .30},
    "动量+趋势": {"mom20": .25, "mom60": .25, "mom120": .15, "prox60": .15, "slope": .20},
    "全因子":  {"mom20": .20, "mom60": .20, "mom120": .12, "prox60": .13,
              "slope": .13, "lowvol": .10, "rev5": .12},
    "防过拟合": {"mom20": .15, "mom60": .15, "mom120": .10, "prox60": .10,
              "slope": .10, "lowvol": .10, "rev5": .10, "trend_a": .10,
              "accel": .05, "volratio": .05},
}

def make_score(weights):
    s = None
    for k, w in weights.items():
        v = ZF[k] * DIRN[k] * w
        s = v if s is None else s + v
    return s

# ---------- 回测 ----------
def backtest(score, topK=3, rebal=5, weighting="equal", trend_filter=True,
             start=None, end=None):
    sig = score.copy()
    # 趋势过滤: 只留上升趋势
    if trend_filter:
        mask = (close_c > ma60) & (ma20 > ma60)
        sig = sig.where(mask)
    # 每 rebal 天取一次信号, 中间 ffill
    idx = sig.index
    keep = [i for i in range(len(idx)) if i % rebal == 0]
    sig_r = pd.DataFrame(np.nan, index=idx, columns=sig.columns)
    sig_r.iloc[keep] = sig.iloc[keep]
    sig_r = sig_r.ffill()

    # 每日目标权重: 调仓日写整行(未选中=0), 非调仓日 NaN 后 ffill
    # 注意: 不能对 0 做 replace->ffill, 否则旧持仓永远清不掉(会把策略退化成全池等权)
    W = pd.DataFrame(np.nan, index=idx, columns=sig.columns, dtype=float)
    if weighting == "equal":
        for t in keep:
            row = sig.iloc[t].dropna()
            W.iloc[t] = 0.0
            if len(row) == 0:
                continue
            sel = row.nlargest(topK).index
            W.iloc[t, [W.columns.get_loc(c) for c in sel]] = 1.0 / len(sel)
    else:  # 波动率倒数
        invv = 1.0 / ret1.rolling(20).std()
        for t in keep:
            row = sig.iloc[t].dropna()
            W.iloc[t] = 0.0
            if len(row) == 0:
                continue
            sel = row.nlargest(topK).index
            w = invv.iloc[t][sel].fillna(0.0)
            if w.sum() <= 0:
                w = pd.Series(1.0 / len(sel), index=sel)
            else:
                w = w / w.sum()
            W.iloc[t, [W.columns.get_loc(c) for c in sel]] = w.values
    Wn = W.ffill().fillna(0.0)
    Wn_eff = Wn.shift(1).fillna(0.0)                            # t 信号, t+1 生效

    r = ret1.fillna(0.0)
    pos_r = (Wn_eff * r).sum(axis=1)
    cash_w = (1.0 - Wn_eff.sum(axis=1)).clip(0, 1)
    port = pos_r + cash_w * cash_ret

    # 换手 & 成本
    turn = Wn_eff.diff().abs().sum(axis=1) / 2.0
    port = port - turn * COST_ONE_WAY

    port = port.loc[start:end] if start else port
    turn = turn.loc[port.index]
    Wn_eff = Wn_eff.loc[port.index]

    nav = (1 + port).cumprod()
    n = len(port)
    ann = nav.iloc[-1] ** (ANN / n) - 1
    vola = port.std() * np.sqrt(ANN)
    sharpe = ann / vola if vola > 0 else np.nan
    dd = (nav / nav.cummax() - 1).min()
    win = (port > 0).mean()
    calmar = ann / abs(dd) if dd != 0 else np.nan
    avg_daily = port.mean()
    return {
        "年化": ann, "夏普": sharpe, "最大回撤": dd, "Calmar": calmar,
        "日均": avg_daily, "日胜率": win, "年化波动": vola,
        "总收益": nav.iloc[-1] - 1, "交易天数": n,
        "日均换手": turn.mean(), "年换手": turn.mean() * ANN,
        "nav": nav, "port": port, "W": Wn_eff,
    }

# ---------- 参数稳健性扫描 ----------
print("\n===== 参数扫描 (起始 2024-01-01, 全候选池) =====")
scan = []
for wname, wts in WEIGHT_SETS.items():
    sc = make_score(wts)
    for topK in [1, 2, 3, 5]:
        for rebal in [3, 5, 10, 20]:
            for wt in ["equal", "invvol"]:
                for tf in [True, False]:
                    r = backtest(sc, topK=topK, rebal=rebal, weighting=wt,
                                 trend_filter=tf, start="2024-01-01")
                    scan.append({"因子组": wname, "持仓": topK, "调仓": rebal,
                                 "加权": wt, "趋势过滤": tf,
                                 "年化": r["年化"], "夏普": r["夏普"],
                                 "回撤": r["最大回撤"], "日均": r["日均"],
                                 "日胜率": r["日胜率"], "年换手": r["年换手"]})
S = pd.DataFrame(scan).sort_values("夏普", ascending=False)
S.to_csv(os.path.join(OUT, "param_scan.csv"), index=False, encoding="utf-8-sig")
print(S.head(20).to_string(index=False, float_format=lambda x: f"{x: .3f}"))
print("\n--- 最差 5 组 ---")
print(S.tail(5).to_string(index=False, float_format=lambda x: f"{x: .3f}"))
print(f"\n全 {len(S)} 组: 夏普 中位数 {S['夏普'].median():.2f}, "
      f"年化 中位数 {S['年化'].median():.1%}, 正收益组 {int((S['年化']>0).sum())}/{len(S)}")

# ---------- 两个正式组合 ----------
CONFIGS = {
    "稳健轮动": dict(weights="防过拟合", topK=3, rebal=5, weighting="invvol", trend_filter=True),
    "激进轮动": dict(weights="动量+趋势", topK=2, rebal=3, weighting="equal", trend_filter=True),
}

report = {}
for nm, cfg in CONFIGS.items():
    sc = make_score(WEIGHT_SETS[cfg["weights"]])
    r = backtest(sc, topK=cfg["topK"], rebal=cfg["rebal"],
                 weighting=cfg["weighting"], trend_filter=cfg["trend_filter"],
                 start="2024-01-01")
    report[nm] = {k: v for k, v in r.items() if k not in ("nav", "port", "W")}
    print(f"\n===== {nm} =====  (因子组={cfg['weights']} 持仓={cfg['topK']} "
          f"调仓={cfg['rebal']}日 加权={cfg['weighting']})")
    for k, v in report[nm].items():
        if k in ("年化", "最大回撤", "日均", "日胜率", "年化波动", "总收益", "日均换手", "年换手"):
            print(f"  {k}: {v:.2%}" if k not in ("日均换手", "年换手") else f"  {k}: {v:.4f}")
        else:
            print(f"  {k}: {v:.2f}")
    # 年度分解
    yr = r["port"].groupby(r["port"].index.year).apply(lambda x: (1 + x).prod() - 1)
    print("  分年度:", "  ".join(f"{y}:{v:.1%}" for y, v in yr.items()))
    # 日收益分布
    p = r["port"]
    print(f"  日收益 ≥10% 的天数: {int((p >= 0.10).sum())} / {len(p)}"
          f"  ({(p>=0.10).mean():.2%})   ≥5%: {int((p>=0.05).sum())}  "
          f"最大单日: {p.max():.2%}  最差单日: {p.min():.2%}")
    # 净值与持仓落盘
    r["nav"].to_csv(os.path.join(OUT, f"nav_{nm}.csv"), encoding="utf-8-sig")
    last = r["W"].iloc[-1]
    last = last[last > 0].sort_values(ascending=False)
    print("  最新持仓:", ", ".join(f"{name_map.get(c,c)}({c}) {w:.1%}" for c, w in last.items()))
    report[nm]["最新持仓"] = {f"{name_map.get(c,c)}({c})": round(float(w), 4) for c, w in last.items()}
    report[nm]["分年度"] = {int(y): round(float(v), 4) for y, v in yr.items()}
    report[nm]["日收益≥10%天数"] = int((p >= 0.10).sum())
    report[nm]["最大单日"] = float(p.max())
    report[nm]["最差单日"] = float(p.min())

# ---------- 10% 日化的数学现实 ----------
need = 1.10 ** 250
report["日化10%所需年化倍数"] = need
report["IC"] = ic5.to_dict(orient="records")
report["扫描组数"] = len(S)
report["扫描夏普中位数"] = float(S["夏普"].median())
report["扫描年化中位数"] = float(S["年化"].median())

with open(os.path.join(OUT, "report.json"), "w", encoding="utf-8") as f:
    json.dump(report, f, ensure_ascii=False, indent=1, default=float)

print(f"\n日化 10% => 年化 {need:,.0f} 倍 (1.1^250)")
print("\n报告已写入", os.path.join(OUT, "report.json"))
