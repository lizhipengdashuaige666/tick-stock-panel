# -*- coding: utf-8 -*-
"""拉取 ETF 前复权日线（腾讯 ifzq），落地 CSV。数据来源唯一：web.ifzq.gtimg.cn"""
import json, os, sys, time, urllib.request

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
os.makedirs(OUT, exist_ok=True)

# code, 名称, 分组, 是否T+0
UNIVERSE = [
    # ===== 进攻：AI / 科技 / 机器人 / CPO 光模块 / 半导体 =====
    ("sh588000", "科创50ETF", "进攻", "T+1"),
    ("sh588080", "科创板50ETF", "进攻", "T+1"),
    ("sz159995", "芯片ETF", "进攻", "T+1"),
    ("sh512480", "半导体ETF", "进攻", "T+1"),
    ("sh512760", "芯片ETF", "进攻", "T+1"),
    ("sz159819", "人工智能ETF", "进攻", "T+1"),
    ("sh515070", "人工智能AIETF", "进攻", "T+1"),
    ("sh562500", "机器人ETF", "进攻", "T+1"),
    ("sz159770", "机器人ETF", "进攻", "T+1"),
    ("sh515880", "通信ETF", "进攻", "T+1"),
    ("sz159890", "云计算ETF", "进攻", "T+1"),
    ("sh516010", "游戏动漫ETF", "进攻", "T+1"),
    ("sz159869", "游戏ETF", "进攻", "T+1"),
    ("sh512660", "军工ETF", "进攻", "T+1"),
    ("sh512880", "证券ETF", "进攻", "T+1"),
    ("sh512000", "券商ETF", "进攻", "T+1"),
    ("sh515790", "光伏ETF", "进攻", "T+1"),
    ("sh515030", "新能源车ETF", "进攻", "T+1"),
    ("sz159806", "新能源车ETF", "进攻", "T+1"),
    ("sh516110", "汽车ETF", "进攻", "T+1"),
    ("sh512400", "有色金属ETF", "进攻", "T+1"),
    ("sh515220", "煤炭ETF", "进攻", "T+1"),
    ("sh515210", "钢铁ETF", "进攻", "T+1"),
    # ===== 进攻：跨境（T+0）=====
    ("sh513050", "中概互联ETF", "进攻跨境", "T+0"),
    ("sh513180", "恒生科技ETF", "进攻跨境", "T+0"),
    ("sh513130", "恒生科技ETF", "进攻跨境", "T+0"),
    ("sh159509", "纳指科技ETF", "进攻跨境", "T+0"),
    ("sh513100", "纳指ETF", "进攻跨境", "T+0"),
    ("sh513500", "标普500ETF", "进攻跨境", "T+0"),
    ("sh513520", "日经ETF", "进攻跨境", "T+0"),
    ("sh513030", "德国ETF", "进攻跨境", "T+0"),
    # ===== 稳健：消费 / 食品 / 化工 / 银行 / 医药 =====
    ("sh515170", "食品饮料ETF", "稳健", "T+1"),
    ("sz159928", "消费ETF", "稳健", "T+1"),
    ("sh516020", "化工ETF", "稳健", "T+1"),
    ("sz159870", "化工ETF", "稳健", "T+1"),
    ("sh512800", "银行ETF", "稳健", "T+1"),
    ("sh512010", "医药ETF", "稳健", "T+1"),
    ("sh512170", "医疗ETF", "稳健", "T+1"),
    ("sz159825", "农业ETF", "稳健", "T+1"),
    ("sh159766", "旅游ETF", "稳健", "T+1"),
    ("sz159611", "电力ETF", "稳健", "T+1"),
    ("sh516970", "基建ETF", "稳健", "T+1"),
    # ===== 防御 / 现金替代（T+0 或低波）=====
    ("sh510300", "沪深300ETF", "宽基", "T+1"),
    ("sh510500", "中证500ETF", "宽基", "T+1"),
    ("sh512100", "中证1000ETF", "宽基", "T+1"),
    ("sh510050", "上证50ETF", "宽基", "T+1"),
    ("sh515450", "红利低波ETF", "防御", "T+1"),
    ("sh510880", "红利ETF", "防御", "T+1"),
    ("sh512890", "红利低波ETF", "防御", "T+1"),
    ("sh518880", "黄金ETF", "防御T0", "T+0"),
    ("sh511990", "华宝添益", "现金T0", "T+0"),
]

URL = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={code},day,,,{n},qfq"
HDR = {"User-Agent": "Mozilla/5.0", "Referer": "https://gu.qq.com/"}


def get(url, timeout=20):
    req = urllib.request.Request(url, headers=HDR)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "ignore")


def fetch(code, n=760):
    txt = get(URL.format(code=code, n=n))
    j = json.loads(txt)
    node = j.get("data", {}).get(code, {})
    rows = node.get("qfqday") or node.get("day") or []
    out = []
    for r in rows:
        # [date, open, close, high, low, volume, ...]
        if len(r) < 6:
            continue
        out.append((r[0], float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[5])))
    return out


def main():
    meta = []
    ok = fail = 0
    for code, name, grp, t0 in UNIVERSE:
        path = os.path.join(OUT, f"{code}.csv")
        rows = []
        for attempt in range(3):
            try:
                rows = fetch(code)
                if rows:
                    break
            except Exception as e:
                time.sleep(0.6)
        if not rows:
            fail += 1
            print(f"[FAIL] {code} {name}", flush=True)
            continue
        with open(path, "w", encoding="utf-8") as f:
            f.write("date,open,close,high,low,volume\n")
            for r in rows:
                f.write(",".join([r[0]] + [f"{v:.6f}" for v in r[1:]]) + "\n")
        ok += 1
        meta.append({"code": code, "name": name, "group": grp, "t0": t0,
                     "rows": len(rows), "start": rows[0][0], "end": rows[-1][0]})
        print(f"[OK] {code} {name} rows={len(rows)} {rows[0][0]}~{rows[-1][0]}", flush=True)
        time.sleep(0.12)
    meta.sort(key=lambda x: -x["rows"])
    with open(os.path.join(OUT, "..", "universe.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    print(f"\n===== done ok={ok} fail={fail} =====", flush=True)


if __name__ == "__main__":
    main()
