# -*- coding: utf-8 -*-
"""无杠杆优化方向探索

用户约束：
- 只做ETF（不买个股）
- 万0.5费率（已优化）
- 不上杠杆
- 目标：尽可能接近1%日化

可能的优化方向：
1. 多策略组合（降低相关性）
2. T+0品种日内轮动（跨境ETF）
3. 行业轮动+市场择时
4. 低相关性策略叠加
"""
import json
import os
import sys
import numpy as np
import pandas as pd

BASE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(BASE, "out")
sys.path.insert(0, BASE)
import walkforward as wf

ANN = 250
COST = 0.00005
EXPOSURE_CAP = 0.95


def metrics(r):
    r = r.dropna()
    nav = (1 + r).cumprod()
    years = len(r) / ANN
    ann = nav.iloc[-1] ** (1 / years) - 1 if years else 0
    vol = r.std() * np.sqrt(ANN)
    dd = (nav / nav.cummax() - 1).min()
    return {"annualized": float(ann), "sharpe": float(ann / vol) if vol else 0.0,
            "max_drawdown": float(dd), "daily_mean": float(r.mean()),
            "win_rate": float((r>0).mean()), "volatility": float(vol)}


def scaled_run(score, ok, r1, dates, topk, rebal, weighting, cap=EXPOSURE_CAP):
    out = wf.run(score, ok, r1, dates, topk, rebal, weighting)
    if out is None:
        return None
    _, W = out
    W = W * cap
    rr = r1.reindex(index=dates, columns=W.columns).fillna(0.0)
    cash = r1[wf.CASH].reindex(dates).fillna(0.0)
    gross = W.sum(axis=1)
    turn = W.diff().abs().sum(axis=1).fillna(0.0)
    ret = (W * rr).sum(axis=1) + (1-gross).clip(lower=0)*cash - turn*COST
    return ret, W


def blend_uncorrelated(returns_dict, method='min_corr'):
    """组合低相关性策略"""
    df = pd.DataFrame(returns_dict)
    corr = df.corr()

    if method == 'equal':
        weights = {k: 1.0/len(returns_dict) for k in returns_dict}
    elif method == 'min_corr':
        # 相关性越低权重越高
        avg_corr = corr.mean()
        inv_corr = 1 / (avg_corr + 0.5)
        weights = (inv_corr / inv_corr.sum()).to_dict()
    elif method == 'sharpe_weighted':
        # 按Sharpe加权
        sharpes = {k: metrics(v)['sharpe'] for k, v in returns_dict.items()}
        total = sum(max(0, s) for s in sharpes.values())
        weights = {k: max(0, sharpes[k])/total for k in returns_dict}

    result = sum(returns_dict[k] * weights[k] for k in returns_dict)
    return result, weights


def main():
    C, V, names = wf.load()
    F, r1, trend = wf.factor_panel(C, V)
    dates = C.index

    # 读取universe判断T+0品种
    uni_path = os.path.join(BASE, "universe.json")
    t0_etfs = set()
    if os.path.exists(uni_path):
        uni = json.load(open(uni_path, encoding="utf-8"))
        t0_etfs = {m['code'] for m in uni if m.get('t0')}

    # 分离T+0和T+1池
    t0_cols = [c for c in C.columns if c in t0_etfs]
    t1_cols = [c for c in C.columns if c not in t0_etfs and c != wf.CASH]

    print(f"T+0品种: {len(t0_cols)}只")
    print(f"T+1品种: {len(t1_cols)}只")

    # 策略1: 趋势强度（已验证最优）
    score_trend = wf.zs(F["slope"]) * .5 + wf.zs(F["prox60"]) * .3 + wf.zs(F["mom20"]) * .2

    # 策略2: 低波防守（低相关性）
    score_def = wf.zs(F["lowvol"]) * .6 + wf.zs(F["prox60"]) * .2 + wf.zs(F["trend_a"]) * .2

    # 策略3: 纯动量（高波动）
    score_mom = wf.zs(F["mom20"]) * .4 + wf.zs(F["mom60"]) * .4 + wf.zs(F["mom120"]) * .2

    # 策略4: 反转（负相关）
    score_rev = wf.zs(F["rev5"]) * .5 + wf.zs(F["lowvol"]) * .3 + wf.zs(F["prox60"]) * .2

    # 策略5: T+0专属（如果有T+0品种）
    strategies = {}

    # 主策略
    strategies["趋势强度"] = scaled_run(score_trend, trend, r1, dates, 3, 5, "equal")
    strategies["低波防守"] = scaled_run(score_def, trend, r1, dates, 3, 5, "invvol")
    strategies["纯动量"] = scaled_run(score_mom, trend, r1, dates, 2, 3, "equal")
    strategies["短期反转"] = scaled_run(score_rev, trend, r1, dates, 3, 5, "invvol")

    # 只用T+0池的策略（快速轮动）
    if len(t0_cols) >= 3:
        # 限制因子池到T+0品种
        F_t0 = {k: v[t0_cols] for k, v in F.items()}
        r1_t0 = r1[t0_cols]
        trend_t0 = trend[t0_cols]
        score_t0 = wf.zs(F_t0["mom20"]) * .5 + wf.zs(F_t0["slope"]) * .5
        strategies["T+0轮动"] = scaled_run(score_t0, trend_t0, r1, dates, 2, 1, "equal")  # 每日调仓

    # 过滤None
    strategies = {k: v for k, v in strategies.items() if v is not None}
    returns = {k: v[0] for k, v in strategies.items()}

    start = dates[250]
    base_metrics = {k: metrics(v.loc[start:]) for k, v in returns.items()}

    # 计算相关性
    ret_df = pd.DataFrame({k: v.loc[start:] for k, v in returns.items()})
    corr_matrix = ret_df.corr()

    print("\n策略相关性矩阵:")
    print(corr_matrix.round(2))
    print()

    # 多种组合方式
    combinations = {}

    # 1. 等权组合
    equal_ret, equal_w = blend_uncorrelated(returns, 'equal')
    combinations["等权组合"] = equal_ret

    # 2. 低相关性加权
    mincorr_ret, mincorr_w = blend_uncorrelated(returns, 'min_corr')
    combinations["低相关加权"] = mincorr_ret

    # 3. Sharpe加权
    sharpe_ret, sharpe_w = blend_uncorrelated(returns, 'sharpe_weighted')
    combinations["Sharpe加权"] = sharpe_ret

    # 4. 双策略组合（选两个相关性最低的）
    min_corr_pair = None
    min_corr_val = 1.0
    for i, s1 in enumerate(returns.keys()):
        for s2 in list(returns.keys())[i+1:]:
            if abs(corr_matrix.loc[s1, s2]) < min_corr_val:
                min_corr_val = abs(corr_matrix.loc[s1, s2])
                min_corr_pair = (s1, s2)

    if min_corr_pair:
        dual_ret = (returns[min_corr_pair[0]] + returns[min_corr_pair[1]]) / 2
        combinations[f"双策略({min_corr_pair[0][:2]}+{min_corr_pair[1][:2]})"] = dual_ret

    comb_metrics = {k: metrics(v.loc[start:]) for k, v in combinations.items()}

    # 汇总报告
    report = {
        "constraint": {
            "leverage": "无杠杆",
            "cost": "万0.5",
            "universe": "仅ETF",
            "t0_count": len(t0_cols),
            "t1_count": len(t1_cols)
        },
        "individual_strategies": base_metrics,
        "correlation_matrix": corr_matrix.to_dict(),
        "combinations": comb_metrics,
        "best_individual": max(base_metrics.items(), key=lambda x: x[1]['daily_mean']),
        "best_combination": max(comb_metrics.items(), key=lambda x: x[1]['daily_mean']),
    }

    with open(os.path.join(OUT, "no_leverage_analysis.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    print("=" * 70)
    print("无杠杆策略分析")
    print("=" * 70)

    print("\n单策略表现:")
    for name, m in sorted(base_metrics.items(), key=lambda x: x[1]['daily_mean'], reverse=True):
        print(f"{name:12s}: 日化{m['daily_mean']*100:.4f}% 年化{m['annualized']*100:6.2f}% Sharpe{m['sharpe']:5.2f}")

    print("\n组合策略表现:")
    for name, m in sorted(comb_metrics.items(), key=lambda x: x[1]['daily_mean'], reverse=True):
        print(f"{name:16s}: 日化{m['daily_mean']*100:.4f}% 年化{m['annualized']*100:6.2f}% Sharpe{m['sharpe']:5.2f}")

    best_name, best_m = max(comb_metrics.items(), key=lambda x: x[1]['daily_mean'])
    print(f"\n当前最优: {best_name}")
    print(f"  日化: {best_m['daily_mean']*100:.4f}%")
    print(f"  年化: {best_m['annualized']*100:.2f}%")
    print(f"  距离1%日化: {1.0/(best_m['daily_mean']*100):.1f}倍")

    print(f"\n已保存: {os.path.join(OUT, 'no_leverage_analysis.json')}")


if __name__ == "__main__":
    main()
