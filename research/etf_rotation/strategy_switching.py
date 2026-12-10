# -*- coding: utf-8 -*-
"""Fixed-rule strategy switching test (daily ETF close data only).

Three predeclared ETF sleeves; no parameter grid search. Nightly selector
uses only the preceding 250 trading days and hysteresis to limit churn.
Convertible-bond/grid and arbitrage modules need separate raw datasets and are
explicitly excluded rather than assigned invented returns.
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
COST = wf.COST
EXPOSURE_CAP = 0.70
TRAIN = 250
SWITCH_EVERY = 20
HYSTERESIS = 0.15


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
    # Fixed, interpretable candidates, defined before inspecting test results.
    score_mom = wf.build_score(F, wf.WEIGHTS["防过拟合"])
    score_trend = wf.zs(F["slope"]) * .5 + wf.zs(F["prox60"]) * .3 + wf.zs(F["mom20"]) * .2
    score_def = wf.zs(F["lowvol"]) * .6 + wf.zs(F["prox60"]) * .2 + wf.zs(F["trend_a"]) * .2
    candidates = {
        "多因子动量": (score_mom, trend, 3, 10, "invvol"),
        "趋势强度": (score_trend, trend, 3, 10, "equal"),
        "低波防守": (score_def, trend, 3, 10, "invvol"),
    }
    returns, weights = {}, {}
    for name, (score, ok, k, rb, wg) in candidates.items():
        returns[name], weights[name] = scaled_run(score, ok, r1, dates, k, rb, wg)

    # Nightly review: compute after close from prior data, apply next session.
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

    # Monthly switching benchmark, same past-only selection but no hysteresis.
    monthly_ret = pd.Series(0.0, index=dates)
    monthly_decisions = []
    monthly_previous_actual = None
    for i in range(TRAIN, len(dates), SWITCH_EVERY):
        train_idx = dates[i-TRAIN:i]
        test_idx = dates[i:min(i+SWITCH_EVERY, len(dates))]
        scores = rolling_sharpes(returns, train_idx)
        chosen = max(scores, key=scores.get)
        for day in test_idx:
            current_w = weights[chosen].loc[day]
            candidate_turn = weights[chosen].diff().abs().sum(axis=1).loc[day]
            gross_return = returns[chosen].loc[day] + candidate_turn * COST
            actual_turn = current_w.abs().sum() if monthly_previous_actual is None else (current_w-monthly_previous_actual).abs().sum()
            monthly_ret.loc[day] = gross_return - actual_turn * COST
            monthly_previous_actual = current_w.copy()
        monthly_decisions.append({"asof": str(train_idx[-1].date()),
                                 "next_period": [str(test_idx[0].date()), str(test_idx[-1].date())],
                                 "chosen": chosen, "trailing_sharpes": scores})

    # Live-use signal: evaluate with the latest available close, for the next
    # trading session (not included in the historical test yet).
    latest_train = dates[-TRAIN:]
    latest_scores = rolling_sharpes(returns, latest_train)
    incumbent_now = daily_decisions[-1]["chosen"] if daily_decisions else max(latest_scores, key=latest_scores.get)
    challenger_now = max(latest_scores, key=latest_scores.get)
    next_choice = challenger_now if latest_scores[challenger_now] >= latest_scores[incumbent_now] + HYSTERESIS else incumbent_now
    next_signal = {"asof": str(dates[-1].date()), "for": "下一个交易日",
                   "chosen": next_choice, "challenger": challenger_now,
                   "switch": next_choice != incumbent_now, "trailing_sharpes": latest_scores}

    start = dates[TRAIN]
    base = {k: metrics(v.loc[start:]) for k, v in returns.items()}
    daily_metrics = metrics(daily_ret.loc[start:])
    monthly_metrics = metrics(monthly_ret.loc[start:])
    equal_mix = sum(v for v in returns.values()) / len(returns)
    mix_metrics = metrics(equal_mix.loc[start:])
    report = {
        "data_range": [str(dates[0].date()), str(dates[-1].date()), len(dates)],
        "test_range": [str(start.date()), str(dates[-1].date())],
        "rules": {"selection": "highest trailing 250-trading-day Sharpe",
                  "nightly_review": True, "switch_hysteresis_sharpe_gap": HYSTERESIS,
                  "monthly_benchmark_days": SWITCH_EVERY,
                  "risk_asset_exposure_cap": EXPOSURE_CAP, "one_way_cost": COST,
                  "candidates_predeclared_no_grid_search": True},
        "candidate_metrics": base, "nightly_switch": daily_metrics,
        "monthly_switch_benchmark": monthly_metrics, "equal_weight_blend": mix_metrics,
        "switch_decisions": daily_decisions, "monthly_decisions": monthly_decisions,
        "latest_signal": daily_decisions[-1] if daily_decisions else None,
        "next_session_signal": next_signal,
        "excluded_unvalidated": {
            "convertible_bond_subscription_grid": "No convertible-bond prices, terms, or IPO allocation history in this dataset.",
            "ETF_premium_arbitrage_pairs": "No intraday NAV/premium/order-book data; daily closes cannot validate arbitrage.",
            "risk_rules": "Daily closes cannot faithfully simulate intraday 2% stops or stop-price fills."},
        "caveat": "Walk-forward-style historical simulation, about three years only. Candidate design was informed by prior analysis of this same dataset, so this is not an independent out-of-sample validation and does not prove absence of overfit. No live order instruction."
    }
    with open(os.path.join(OUT, "switching_report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    pd.DataFrame({"nightly_switch": daily_ret, "monthly_switch": monthly_ret, **returns}).to_csv(
        os.path.join(OUT, "switching_returns.csv"), encoding="utf-8-sig")
    print("Data", report["data_range"], "test", report["test_range"])
    for k, m in base.items(): print(k, json.dumps(m, ensure_ascii=False))
    print("Nightly switch:", json.dumps(daily_metrics, ensure_ascii=False))
    print("Monthly switch:", json.dumps(monthly_metrics, ensure_ascii=False))
    print("Equal blend:", json.dumps(mix_metrics, ensure_ascii=False))
    print("Latest nightly selection:", json.dumps(report["latest_signal"], ensure_ascii=False))
    print("Next-session signal:", json.dumps(next_signal, ensure_ascii=False))
    print("Wrote", os.path.join(OUT, "switching_report.json"))


if __name__ == "__main__":
    main()
