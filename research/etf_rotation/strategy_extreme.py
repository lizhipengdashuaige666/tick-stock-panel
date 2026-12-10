# -*- coding: utf-8 -*-
"""极限版本：测试纯ETF策略的理论收益上限

警告：此版本追求极致收益，风险极高！
- 100%仓位（无现金缓冲）
- Top1持仓（极度集中）
- 每日调仓（最高频率）
- 无趋势过滤（允许任何市场环境）
- 可选2倍杠杆（融资融券）
"""
import json
import os
import sys

import numpy as np
import pandas as pd

BASE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(BASE, "out")
os.makedirs(OUT, exist_ok=True)
sys.path.insert(0, BASE)
import walkforward as wf

ANN = 250
COST = 0.00005         # 万0.5
EXPOSURE_MAX = 1.00    # 100%仓位


def metrics(r):
    r = r.dropna()
    nav = (1 + r).cumprod()
    years = len(r) / ANN
    ann = nav.iloc[-1] ** (1 / years) - 1 if years else 0
    vol = r.std() * np.sqrt(ANN)
    dd = (nav / nav.cummax() - 1).min()
    return {"days": int(len(r)), "annualized": float(ann),
            "sharpe": float(ann / vol) if vol else 0.0,
            "max_drawdown": float(dd), "total_return": float(nav.iloc[-1]-1),
            "daily_mean": float(r.mean()), "win_rate": float((r>0).mean())}


def scaled_run(score, ok, r1, dates, topk, rebal, weighting, cap=1.0, use_trend_filter=True):
    """极限运行"""
    # 如果不用趋势过滤，创建全True的DataFrame
    ok_filter = ok if use_trend_filter else pd.DataFrame(True, index=score.index, columns=score.columns)
    out = wf.run(score, ok_filter, r1, dates, topk, rebal, weighting)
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


def main():
    C, V, names = wf.load()
    F, r1, trend = wf.factor_panel(C, V)
    dates = C.index

    # 极限策略配置
    score_trend = wf.zs(F["slope"]) * .5 + wf.zs(F["prox60"]) * .3 + wf.zs(F["mom20"]) * .2
    score_momentum = wf.zs(F["mom20"]) * .4 + wf.zs(F["mom60"]) * .4 + wf.zs(F["mom120"]) * .2
    score_hybrid = wf.zs(F["mom20"]) * .3 + wf.zs(F["lowvol"]) * .3 + wf.zs(F["prox60"]) * .2 + wf.zs(F["slope"]) * .2

    configs = {
        # 格式：(名称, score, 趋势过滤, topK, 调仓天数, 加权, 仓位, 说明)
        "极限趋势-Top1-1天": (score_trend, False, 1, 1, "equal", 1.0, "最激进配置"),
        "极限趋势-Top1-3天": (score_trend, False, 1, 3, "equal", 1.0, "略缓和"),
        "极限动量-Top1-1天": (score_momentum, False, 1, 1, "equal", 1.0, "纯动量极限"),
        "极限混合-Top1-1天": (score_hybrid, False, 1, 1, "equal", 1.0, "混合因子极限"),

        "趋势-Top2-1天": (score_trend, True, 2, 1, "equal", 1.0, "Top2+趋势过滤"),
        "混合-Top2-1天": (score_hybrid, True, 2, 1, "invvol", 1.0, "风险加权"),
    }

    returns, weights = {}, {}
    for name, (score, use_filter, k, rb, wg, cap, desc) in configs.items():
        result = scaled_run(score, trend, r1, dates, k, rb, wg, cap, use_filter)
        if result is not None:
            returns[name], weights[name] = result

    # 2倍杠杆版本（融资融券）
    leveraged_returns = {}
    for name in ["极限趋势-Top1-3天", "混合-Top2-1天"]:
        if name in returns:
            # 简化：直接2倍收益（实际融资有成本，这里忽略）
            leveraged_returns[f"{name}-2x杠杆"] = returns[name] * 2

    all_returns = {**returns, **leveraged_returns}

    # 计算所有策略的指标
    start = dates[250]
    all_metrics = {k: metrics(v.loc[start:]) for k, v in all_returns.items()}

    # 排序：按年化收益
    sorted_by_return = sorted(all_metrics.items(), key=lambda x: x[1]['annualized'], reverse=True)
    # 排序：按Sharpe
    sorted_by_sharpe = sorted(all_metrics.items(), key=lambda x: x[1]['sharpe'], reverse=True)
    # 排序：按日均收益
    sorted_by_daily = sorted(all_metrics.items(), key=lambda x: x[1]['daily_mean'], reverse=True)

    report = {
        "data_range": [str(dates[0].date()), str(dates[-1].date()), len(dates)],
        "test_range": [str(start.date()), str(dates[-1].date())],
        "warning": "极限配置，仅供测试理论上限，实盘风险极高！",
        "all_metrics": all_metrics,
        "top5_by_return": {k: all_metrics[k] for k, _ in sorted_by_return[:5]},
        "top5_by_sharpe": {k: all_metrics[k] for k, _ in sorted_by_sharpe[:5]},
        "top5_by_daily": {k: all_metrics[k] for k, _ in sorted_by_daily[:5]},
    }

    with open(os.path.join(OUT, "extreme_report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    pd.DataFrame(all_returns).to_csv(os.path.join(OUT, "extreme_returns.csv"), encoding="utf-8-sig")

    print("=" * 70)
    print("极限版本回测 - 纯ETF策略理论上限")
    print("=" * 70)
    print("[警告] 以下配置风险极高，仅供参考！\n")

    print("【按年化收益排序 Top5】")
    for i, (name, m) in enumerate(sorted_by_return[:5], 1):
        daily_pct = m['daily_mean'] * 100
        print(f"{i}. {name:30s}")
        print(f"   年化: {m['annualized']*100:6.2f}%  Sharpe: {m['sharpe']:5.2f}  回撤: {m['max_drawdown']*100:6.2f}%")
        print(f"   日均: {daily_pct:.4f}%  胜率: {m['win_rate']*100:.1f}%\n")

    print("\n【按Sharpe比率排序 Top5】")
    for i, (name, m) in enumerate(sorted_by_sharpe[:5], 1):
        print(f"{i}. {name:30s}  Sharpe: {m['sharpe']:5.2f}  年化: {m['annualized']*100:6.2f}%")

    print("\n【按日均收益排序 Top5】")
    for i, (name, m) in enumerate(sorted_by_daily[:5], 1):
        daily_pct = m['daily_mean'] * 100
        print(f"{i}. {name:30s}  日均: {daily_pct:.4f}%  年化: {m['annualized']*100:6.2f}%")

    # 收益阶梯对比
    print("\n" + "=" * 70)
    print("收益阶梯对比：")
    print("=" * 70)

    milestones = [
        ("原始策略（70%仓位+5bp成本）", 0.0579),
        ("激进优化（95%仓位+0.5bp成本）", 0.1119),
        ("极限单策略", max(m['daily_mean'] for k, m in all_metrics.items() if '2x杠杆' not in k) * 100),
        ("2倍杠杆（融资融券）", max(m['daily_mean'] for k, m in all_metrics.items() if '2x杠杆' in k) * 100),
        ("目标（1%日化）", 1.0),
    ]

    for name, daily in milestones:
        annual = (1 + daily/100) ** 250 - 1
        print(f"{name:30s}  日均: {daily:.4f}%  年化: {annual*100:7.1f}%")

    print("\n" + "=" * 70)
    print("结论：")
    print(f"- 纯ETF现货策略最优日化约：{sorted_by_daily[0][1]['daily_mean']*100:.4f}%")
    print(f"- 加2倍杠杆后最优日化约：{max(m['daily_mean'] for k, m in all_metrics.items() if '2x杠杆' in k)*100:.4f}%")
    print(f"- 距离1%日化目标还差：{1.0 / (sorted_by_daily[0][1]['daily_mean']*100):.1f}倍")
    print("- 要达到1%日化，需要：")
    print("  * 10倍以上杠杆（但回撤会超过100%，账户爆仓）")
    print("  * 或加入高频策略（需要分钟/Tick级数据）")
    print("  * 或统计套利（需要盘中IOPV、折溢价数据）")
    print("=" * 70)

    print(f"\n已保存: {os.path.join(OUT, 'extreme_report.json')}")
    print(f"已保存: {os.path.join(OUT, 'extreme_returns.csv')}")


if __name__ == "__main__":
    main()
