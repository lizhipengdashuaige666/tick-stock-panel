# -*- coding: utf-8 -*-
"""激进优化版：追求更高日化收益

优化点：
1. 仓位从70%提到95%（留5%应对滑点）
2. 成本从5bp降到0.5bp（银河万0.5）
3. 调仓从10天加快到5天
4. 加入参数扫描最优策略
5. 动态杠杆：好环境1.2x，差环境0.8x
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
COST = 0.00005         # 万0.5，ETF无印花税
EXPOSURE_BASE = 0.95   # 基础仓位95%
TRAIN = 250
HYSTERESIS = 0.10      # 降低切换阈值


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


def scaled_run(score, ok, r1, dates, topk, rebal, weighting, cap=EXPOSURE_BASE):
    """运行策略并缩放到指定仓位"""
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


def dynamic_leverage(returns, lookback=60):
    """动态杠杆：根据近期表现调整

    好环境（Sharpe>0.5）：1.2x
    中环境（0<Sharpe<0.5）：1.0x
    差环境（Sharpe<0）：0.8x
    """
    leverage = pd.Series(1.0, index=returns.index)
    for i in range(lookback, len(returns)):
        hist = returns.iloc[i-lookback:i]
        if len(hist) < 20:
            continue
        vol = hist.std() * np.sqrt(ANN)
        sharpe = hist.mean() * ANN / (vol + 1e-12)
        if sharpe > 0.5:
            leverage.iloc[i] = 1.2
        elif sharpe < 0:
            leverage.iloc[i] = 0.8
        else:
            leverage.iloc[i] = 1.0
    return leverage


def rolling_sharpes(returns, train_idx):
    out = {}
    for name, series in returns.items():
        hist = series.reindex(train_idx).dropna()
        vol = hist.std() * np.sqrt(ANN)
        out[name] = float(hist.mean()*ANN/(vol+1e-12)) if len(hist) >= 200 else -999.0
    return out


def main():
    C, V, names = wf.load()
    F, r1, trend = wf.factor_panel(C, V)
    dates = C.index

    # 策略1：原始"趋势强度"，但优化参数
    score_trend = wf.zs(F["slope"]) * .5 + wf.zs(F["prox60"]) * .3 + wf.zs(F["mom20"]) * .2

    # 策略2：参数扫描最优"防过拟合"
    score_opt = wf.build_score(F, wf.WEIGHTS["防过拟合"])

    # 策略3：纯动量激进版
    score_momentum = wf.zs(F["mom20"]) * .4 + wf.zs(F["mom60"]) * .4 + wf.zs(F["mom120"]) * .2

    # 策略4：低波+动量混合
    score_hybrid = wf.zs(F["mom20"]) * .3 + wf.zs(F["lowvol"]) * .3 + wf.zs(F["prox60"]) * .2 + wf.zs(F["slope"]) * .2

    candidates = {
        "趋势强度优化": (score_trend, trend, 3, 5, "equal"),
        "参数最优": (score_opt, trend, 3, 5, "invvol"),  # top3降低集中度
        "纯动量激进": (score_momentum, trend, 2, 3, "equal"),  # top2+快调仓
        "低波动量混合": (score_hybrid, trend, 3, 5, "invvol"),
    }

    returns, weights = {}, {}
    for name, (score, ok, k, rb, wg) in candidates.items():
        result = scaled_run(score, ok, r1, dates, k, rb, wg)
        if result is not None:
            returns[name], weights[name] = result

    # 每日动态选择（降低迟滞阈值）
    daily_ret = pd.Series(0.0, index=dates)
    daily_decisions = []
    incumbent = None
    previous_actual = None

    for i in range(TRAIN, len(dates)):
        train_idx = dates[i-TRAIN:i]
        today = dates[i]
        scores = rolling_sharpes(returns, train_idx)
        challenger = max(scores, key=scores.get)
        switched = incumbent is None or scores[challenger] >= scores[incumbent] + HYSTERESIS
        if switched:
            incumbent = challenger
        current_w = weights[incumbent].loc[today]
        candidate_turn = weights[incumbent].diff().abs().sum(axis=1).loc[today]
        gross_return = returns[incumbent].loc[today] + candidate_turn * COST
        actual_turn = current_w.abs().sum() if previous_actual is None else (current_w - previous_actual).abs().sum()
        daily_ret.loc[today] = gross_return - actual_turn * COST
        previous_actual = current_w.copy()
        daily_decisions.append({"asof": str(train_idx[-1].date()), "next_day": str(today.date()),
                                "chosen": incumbent, "challenger": challenger,
                                "switched": bool(switched), "trailing_sharpes": scores})

    # 动态杠杆版本
    leveraged_ret = daily_ret.copy()
    leverage = dynamic_leverage(daily_ret, lookback=60)
    for i in range(TRAIN, len(dates)):
        today = dates[i]
        leveraged_ret.loc[today] = daily_ret.loc[today] * leverage.loc[today]

    # 固定等权组合
    equal_mix = sum(v for v in returns.values()) / len(returns)

    start = dates[TRAIN]
    base = {k: metrics(v.loc[start:]) for k, v in returns.items()}
    daily_metrics = metrics(daily_ret.loc[start:])
    leveraged_metrics = metrics(leveraged_ret.loc[start:])
    mix_metrics = metrics(equal_mix.loc[start:])

    # 计算平均杠杆
    avg_leverage = leverage.loc[start:].mean()

    # 下一交易日信号
    latest_train = dates[-TRAIN:]
    latest_scores = rolling_sharpes(returns, latest_train)
    incumbent_now = daily_decisions[-1]["chosen"] if daily_decisions else max(latest_scores, key=latest_scores.get)
    challenger_now = max(latest_scores, key=latest_scores.get)
    next_choice = challenger_now if latest_scores[challenger_now] >= latest_scores[incumbent_now] + HYSTERESIS else incumbent_now
    next_leverage = leverage.iloc[-1]

    report = {
        "data_range": [str(dates[0].date()), str(dates[-1].date()), len(dates)],
        "test_range": [str(start.date()), str(dates[-1].date())],
        "optimization": {
            "exposure_cap": f"{EXPOSURE_BASE*100}%",
            "cost_bps": COST * 10000,
            "rebalance_days": "3-5天",
            "dynamic_leverage": "60日Sharpe动态调整",
            "leverage_range": "0.8x - 1.2x"
        },
        "candidate_metrics": base,
        "daily_switch": daily_metrics,
        "daily_switch_leveraged": leveraged_metrics,
        "equal_weight_blend": mix_metrics,
        "avg_leverage": float(avg_leverage),
        "next_session_signal": {
            "asof": str(dates[-1].date()),
            "strategy": next_choice,
            "leverage": float(next_leverage),
            "effective_exposure": float(EXPOSURE_BASE * next_leverage),
            "trailing_sharpes": latest_scores
        }
    }

    with open(os.path.join(OUT, "aggressive_report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    pd.DataFrame({
        "daily_switch": daily_ret,
        "daily_leveraged": leveraged_ret,
        "leverage": leverage,
        **returns
    }).to_csv(os.path.join(OUT, "aggressive_returns.csv"), encoding="utf-8-sig")

    print("=" * 60)
    print("激进优化版回测结果")
    print("=" * 60)
    print(f"\n优化设置：")
    print(f"- 仓位上限: {EXPOSURE_BASE*100}%")
    print(f"- 交易成本: {COST*10000:.2f}bp")
    print(f"- 调仓周期: 3-5天")
    print(f"- 动态杠杆: 0.8x - 1.2x\n")

    print("候选策略表现：")
    for k, m in base.items():
        print(f"{k:15s}: 年化{m['annualized']*100:6.2f}% Sharpe{m['sharpe']:5.2f} 回撤{m['max_drawdown']*100:6.2f}%")

    print(f"\n每日切换（无杠杆）:")
    print(f"  年化: {daily_metrics['annualized']*100:.2f}%")
    print(f"  Sharpe: {daily_metrics['sharpe']:.2f}")
    print(f"  最大回撤: {daily_metrics['max_drawdown']*100:.2f}%")
    print(f"  累计收益: {daily_metrics['total_return']*100:.2f}%")
    print(f"  日均收益: {daily_metrics['daily_mean']*100:.4f}%")

    print(f"\n每日切换（动态杠杆）:")
    print(f"  年化: {leveraged_metrics['annualized']*100:.2f}%")
    print(f"  Sharpe: {leveraged_metrics['sharpe']:.2f}")
    print(f"  最大回撤: {leveraged_metrics['max_drawdown']*100:.2f}%")
    print(f"  累计收益: {leveraged_metrics['total_return']*100:.2f}%")
    print(f"  日均收益: {leveraged_metrics['daily_mean']*100:.4f}%")
    print(f"  平均杠杆: {avg_leverage:.2f}x")

    print(f"\n固定等权组合:")
    print(f"  年化: {mix_metrics['annualized']*100:.2f}%")
    print(f"  Sharpe: {mix_metrics['sharpe']:.2f}")
    print(f"  日均收益: {mix_metrics['daily_mean']*100:.4f}%")

    print(f"\n下一交易日信号:")
    print(f"  策略: {next_choice}")
    print(f"  杠杆: {next_leverage:.2f}x")
    print(f"  有效仓位: {EXPOSURE_BASE * next_leverage * 100:.1f}%")

    print("\n" + "=" * 60)
    print(f"已保存: {os.path.join(OUT, 'aggressive_report.json')}")
    print(f"已保存: {os.path.join(OUT, 'aggressive_returns.csv')}")


if __name__ == "__main__":
    main()
