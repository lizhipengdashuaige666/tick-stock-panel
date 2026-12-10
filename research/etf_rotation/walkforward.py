# -*- coding: utf-8 -*-
"""ETF 轮动策略 —— 滚动样本外（walk-forward）验证

目的：给出"不过拟合"的可信数字。
做法：
  1) 在 4 套因子权重 × topK × 调仓周期 × 加权方式 × 趋势过滤 的网格里，
     只用一个回看窗口（trailing 250 日）挑参数；
  2) 用挑出的参数在接下来的 60 个交易日上跑，只累加这段的收益（样本外）；
  3) 拼起来才是真实业绩。全样本最优 ≠ 样本外最优，两者差距就是过拟合量。

因子全部来自 tick-stock-panel 的 factor_rank_research 思路：截面排名打分 + topK 轮动 + 趋势过滤。
"""
import glob
import json
import os

import numpy as np
import pandas as pd

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "data")
OUT = os.path.join(BASE, "out")
CASH = "sh511990"
ANN = 250.0
COST = 0.0005          # 单边 5bp

WEIGHTS = {
    "动量": {"mom20": .35, "mom60": .35, "mom120": .30},
    "动量+趋势": {"mom20": .25, "mom60": .25, "mom120": .15, "prox60": .15, "slope": .20},
    "全因子": {"mom20": .20, "mom60": .20, "mom120": .12, "prox60": .13, "slope": .13,
             "lowvol": .10, "rev5": .12},
    "防过拟合": {"mom20": .15, "mom60": .15, "mom120": .10, "prox60": .10, "slope": .10,
              "lowvol": .10, "rev5": .10, "trend_a": .10, "accel": .05, "volratio": .05},
}


def load():
    close, vol, names = {}, {}, {}
    for f in sorted(glob.glob(os.path.join(DATA, "*.csv"))):
        code = os.path.basename(f)[:-4]
        d = pd.read_csv(f, parse_dates=["date"]).set_index("date").sort_index()
        d = d[~d.index.duplicated()]
        if len(d) < 200:
            continue
        close[code] = d["close"]
        vol[code] = d["volume"]
    C = pd.DataFrame(close).sort_index()
    V = pd.DataFrame(vol).reindex(C.index)
    uni = {}
    p = os.path.join(BASE, "universe.json")
    if os.path.exists(p):
        for m in json.load(open(p, encoding="utf-8")):
            uni[m["code"]] = m.get("name", m["code"])
    return C, V, uni


def factor_panel(C, V):
    r1 = C.pct_change()
    f = {}
    for n in (5, 20, 60, 120):
        f[f"mom{n}"] = C / C.shift(n) - 1
    f["rev5"] = -(C / C.shift(5) - 1)
    f["lowvol"] = -r1.rolling(20).std()
    f["prox60"] = C / C.rolling(60).max()
    ma20 = C.rolling(20).mean()
    ma60 = C.rolling(60).mean()
    f["trend_a"] = C / ma20 - 1
    f["slope"] = ma20 / ma20.shift(10) - 1
    f["volratio"] = V.rolling(5).mean() / V.rolling(20).mean()
    f["accel"] = f["mom20"] - f["mom60"] / 3.0
    ok = (C > ma60) & (ma20 > ma60)          # 逐只趋势过滤
    return f, r1, ok


def zs(df):
    return df.rank(axis=1, pct=True) * 2 - 1


def build_score(f, weights):
    out = None
    for k, w in weights.items():
        z = zs(f[k])
        out = z * w if out is None else out + z * w
    return out


def run(score, ok, r1, dates, topK, rebal, weighting):
    """在 dates 这段索引上跑，因子/趋势掩码用全期已算好的，避免窗口内 warmup 失效。"""
    sub_s = score.reindex(index=dates, columns=score.columns)
    sub_ok = ok.reindex(index=dates, columns=score.columns)
    sub_r = r1.reindex(index=dates, columns=r1.columns)
    sc = sub_s.where(sub_ok)
    if len(dates) < 30:
        return None
    invv = 1.0 / sub_r.rolling(20).std()
    W = pd.DataFrame(np.nan, index=dates, columns=score.columns, dtype=float)
    cols = list(W.columns)
    pos = {c: i for i, c in enumerate(cols)}
    keep = list(range(0, len(dates), rebal))
    for t in keep:
        row = sc.iloc[t].dropna()
        W.iloc[t] = 0.0
        if len(row) == 0:
            continue
        sel = list(row.nlargest(min(topK, len(row))).index)
        idxs = [pos[c] for c in sel]
        if weighting == "equal":
            W.iloc[t, idxs] = 1.0 / len(sel)
        else:
            w = invv.iloc[t][sel].fillna(0.0)
            if w.sum() <= 0:
                W.iloc[t, idxs] = 1.0 / len(sel)
            else:
                W.iloc[t, idxs] = (w / w.sum()).values
    Wn = W.ffill().fillna(0.0).shift(1).fillna(0.0)
    gross = Wn.sum(axis=1)
    r = (Wn * sub_r).sum(axis=1) + (1 - gross).clip(lower=0) * sub_r[CASH].fillna(0.0)
    turn = Wn.diff().abs().sum(axis=1).fillna(0.0)
    r = r - turn * COST
    return r.fillna(0.0), Wn


def metrics(r):
    r = r.dropna()
    if len(r) < 20:
        return None
    nav = (1 + r).cumprod()
    yrs = len(r) / ANN
    ann = nav.iloc[-1] ** (1 / yrs) - 1
    vol = r.std() * np.sqrt(ANN)
    sharpe = ann / vol if vol > 0 else 0.0
    dd = (nav / nav.cummax() - 1).min()
    return {
        "days": int(len(r)),
        "ann": round(float(ann), 4),
        "sharpe": round(float(sharpe), 3),
        "mdd": round(float(dd), 4),
        "calmar": round(float(ann / abs(dd)), 2) if dd < 0 else 0.0,
        "daily_mean": round(float(r.mean() * 100), 4),
        "win": round(float((r > 0).mean() * 100), 2),
        "vol": round(float(vol), 4),
        "total": round(float(nav.iloc[-1] - 1), 4),
    }


def main():
    C, V, uni = load()
    f, r1, ok = factor_panel(C, V)
    idx = C.index
    print(f"面板: {idx[0].date()} ~ {idx[-1].date()} 共 {len(idx)} 天, 候选池 {len(C.columns)-1} 只")

    scores = {k: build_score(f, w) for k, w in WEIGHTS.items()}
    grid = [(ws, k, rb, wg) for ws in WEIGHTS for k in (2, 3, 5)
            for rb in (3, 5, 10) for wg in ("equal", "invvol")]

    # ---------- 1) 全样本最优（有偏，仅作对比） ----------
    full_start = idx[150]
    best_full = None
    for ws, k, rb, wg in grid:
        out = run(scores[ws], ok, r1, idx[idx >= full_start], k, rb, wg)
        if out is None:
            continue
        m = metrics(out[0])
        if m and (best_full is None or m["sharpe"] > best_full[0]["sharpe"]):
            best_full = (m, ws, k, rb, wg)
    m_f, ws_f, k_f, rb_f, wg_f = best_full
    print(f"\n全样本最优(含样本内偏差): {ws_f} topK={k_f} rebal={rb_f} {wg_f}")
    print(f"  年化 {m_f['ann']*100:.2f}%  夏普 {m_f['sharpe']}  回撤 {m_f['mdd']*100:.2f}%  日胜率 {m_f['win']}%")

    # ---------- 2) 滚动样本外 ----------
    train, step = 250, 60
    i = 190
    segs, oos_r, oos_w = [], [], []
    while i + step <= len(idx):
        tr = idx[max(0, i - train):i]
        best = None
        for ws, k, rb, wg in grid:
            out = run(scores[ws], ok, r1, tr, k, rb, wg)
            if out is None:
                continue
            m = metrics(out[0])
            if m and (best is None or m["sharpe"] > best[0]["sharpe"]):
                best = (m, ws, k, rb, wg)
        if best is None:
            i += step
            continue
        m_tr, ws, k, rb, wg = best
        te = idx[i:min(i + step, len(idx))]
        out = run(scores[ws], ok, r1, te, k, rb, wg)
        if out is None:
            i += step
            continue
        rr, Wn = out
        m_oos = metrics(rr)
        segs.append({"train_end": str(tr[-1].date()), "test": [str(te[0].date()), str(te[-1].date())],
                     "pick": {"weights": ws, "topK": k, "rebal": rb, "weighting": wg},
                     "train_sharpe": m_tr["sharpe"], "train_ann": m_tr["ann"],
                     "oos": m_oos})
        oos_r.append(rr)
        oos_w.append(Wn)
        print(f"  [{tr[-1].date()} 训练定参] {ws} topK={k} rebal={rb} {wg}"
              f" 训练夏普{m_tr['sharpe']:.2f} -> 样本外 {te[0].date()}~{te[-1].date()}"
              f" 收益{(m_oos['total'] if m_oos else 0)*100:.2f}%")
        i += step

    r_all = pd.concat(oos_r).sort_index()
    r_all = r_all[~r_all.index.duplicated()]
    m_wf = metrics(r_all)
    print(f"\n===== 滚动样本外合计 ({r_all.index[0].date()} ~ {r_all.index[-1].date()}) =====")
    for k, v in m_wf.items():
        print(f"  {k}: {v}")
    y10 = (r_all >= 0.10).sum()
    print(f"  单日 ≥10% 的天数: {y10} / {len(r_all)}")
    print(f"  历史最好单日: {r_all.max()*100:.2f}%   最差单日: {r_all.min()*100:.2f}%")

    # ---------- 3) 最终实盘参数：用防过拟合权重族，参数取滚动窗口的众数 ----------
    from collections import Counter
    modes = Counter((s["pick"]["weights"], s["pick"]["topK"], s["pick"]["rebal"], s["pick"]["weighting"])
                    for s in segs)
    pick = modes.most_common(1)[0][0]
    print(f"\n滚动窗口最常选中的参数: {pick}")
    out = run(scores[pick[0]], ok, r1, idx[idx >= idx[150]], pick[1], pick[2], pick[3])
    m_fin = metrics(out[0])
    print(f"  该参数全期表现: 年化 {m_fin['ann']*100:.2f}%  夏普 {m_fin['sharpe']}  回撤 {m_fin['mdd']*100:.2f}%"
          f"  日胜率 {m_fin['win']}%  日≥10% {int((out[0]>=0.10).sum())}/{len(out[0])}")

    # 最新持仓
    Wlast = out[1].iloc[-1]
    hold = [(c, float(w)) for c, w in Wlast.items() if w > 1e-6]
    hold.sort(key=lambda x: -x[1])
    print(f"\n最新持仓 ({idx[-1].date()}), 现金 {1-sum(w for _, w in hold):.1%}:")
    for c, w in hold:
        print(f"  {uni.get(c, c):<18} {c}  {w*100:5.1f}%")

    os.makedirs(OUT, exist_ok=True)
    pd.DataFrame({"ret": r_all}).to_csv(os.path.join(OUT, "wf_oos_returns.csv"))
    rep = {"panel": [str(idx[0].date()), str(idx[-1].date()), len(idx)],
           "full_sample_best": {"pick": {"weights": ws_f, "topK": k_f, "rebal": rb_f, "weighting": wg_f}, **m_f},
           "walk_forward": m_wf, "segments": segs,
           "final_pick": {"weights": pick[0], "topK": pick[1], "rebal": pick[2], "weighting": pick[3]},
           "final_full": m_fin,
           "holdings": [{"code": c, "name": uni.get(c, c), "w": w} for c, w in hold],
           "day_ge_10pct": int(y10)}
    json.dump(rep, open(os.path.join(OUT, "wf_report.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    print(f"\n已写入 {os.path.join(OUT, 'wf_report.json')}")


if __name__ == "__main__":
    main()
