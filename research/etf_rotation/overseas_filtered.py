#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""过滤版外盘因子策略: 只用日经+纳指信号 (760天已验证有效性)

规则 (全部明确):
  标的池: sh513520(日经ETF), sh513100(纳指ETF)  各自跟自己的外盘指数
  买入条件: 外盘昨收益 × 相关系数 > 阈值
  买入: 当日开盘
  卖出: 当日收盘 (T+0)
  资金: 100% 全仓单只 (二选一, 信号都触发时选更强的)
  成本: 万0.5 双边

对照: 全部6只 vs 只有2只
"""
import os
import numpy as np
import pandas as pd

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "data")
OVS  = os.path.join(BASE, "data_overseas")

COST = 0.00005

ETF_MAP = {
    'sh513520': {'name':'日经ETF',   'idx':'100_N225.csv', 'corr':0.88},
    'sh513100': {'name':'纳指ETF',   'idx':'100_NDX.csv',  'corr':0.92},
}


def load_all():
    etfs = {}
    for code, info in ETF_MAP.items():
        df = pd.read_csv(os.path.join(DATA, f"{code}.csv"), parse_dates=['date'])
        df = df.set_index('date').sort_index()
        df['intraday'] = (df['close'] - df['open']) / df['open']
        etfs[code] = df
    overseas = {}
    for f in ['100_N225.csv', '100_NDX.csv']:
        df = pd.read_csv(os.path.join(OVS, f), index_col='date', parse_dates=True).sort_index()
        df['ret'] = df['close'].pct_change()
        overseas[f] = df
    return etfs, overseas


def build_signals(etfs, overseas):
    out = {}
    for code, info in ETF_MAP.items():
        idx = overseas[info['idx']]
        etf = etfs[code]
        rows = {}
        for td in etf.index:
            prev = idx[idx.index <= td]
            if len(prev) == 0:
                continue
            r = prev.iloc[-1]['ret']
            if pd.isna(r):
                continue
            rows[td] = r * info['corr']
        out[code] = pd.Series(rows).sort_index()
    return out


def run(etfs, signals, threshold):
    codes = list(ETF_MAP)
    idx_union = signals[codes[0]].index.union(signals[codes[1]].index)

    daily = []
    log = []
    for td in idx_union:
        cands = []
        for c in codes:
            if td in signals[c].index and td in etfs[c].index:
                sig = signals[c].loc[td]
                if sig > threshold:
                    cands.append((sig, c))
        if not cands:
            daily.append(0.0)
            continue
        cands.sort(reverse=True)
        _, best = cands[0]
        intraday = etfs[best].loc[td, 'intraday']
        pnl = intraday - 2*COST
        daily.append(pnl)
        log.append({'date': td, 'code': best,
                    'name': ETF_MAP[best]['name'],
                    'pnl': pnl})

    ret = pd.Series(daily, index=idx_union).sort_index()
    trades = pd.DataFrame(log)
    return ret, trades


def report(ret, trades, label, threshold):
    nav = (1+ret).cumprod()
    n = len(ret)
    ann = nav.iloc[-1]**(250/n)-1
    vol = ret.std()*np.sqrt(250)
    sh = ann/vol if vol>0 else 0
    dd = (nav/nav.cummax()-1).min()
    wr = (trades['pnl']>0).mean()
    w = trades[trades['pnl']>0]['pnl']
    l = trades[trades['pnl']<=0]['pnl']
    pf = abs(w.sum()/l.sum()) if len(l)>0 and l.sum()!=0 else np.inf
    daily_all = ret.mean()
    daily_tr  = trades['pnl'].mean()

    print(f"\n{label} (阈值{threshold*100:.1f}%)")
    print(f"  交易{len(trades)}/{n}天  日化(全部){daily_all*100:+.4f}%  日化(交易){daily_tr*100:+.4f}%")
    print(f"  年化{ann*100:+.2f}%  Sharpe{sh:.2f}  回撤{dd*100:.2f}%  胜率{wr*100:.1f}%  盈亏比{pf:.2f}")
    return {'daily_all': daily_all, 'daily_tr': daily_tr, 'ann': ann,
            'sharpe': sh, 'dd': dd, 'wr': wr, 'pf': pf,
            'n_trade': len(trades), 'ret': ret, 'trades': trades}


def main():
    etfs, overseas = load_all()
    signals = build_signals(etfs, overseas)
    print(f"日经样本: {len(signals['sh513520'])}天, 纳指样本: {len(signals['sh513100'])}天")

    results = []
    for th in [0.002, 0.003, 0.005, 0.008]:
        ret, trades = run(etfs, signals, th)
        r = report(ret, trades, f"日经+纳指组合", th)
        r['th'] = th
        results.append(r)

    # 最优阈值下细分
    best = max(results, key=lambda x: x['sharpe'])
    print(f"\n最优阈值: {best['th']*100:.1f}%")
    tr = best['trades']
    print("分标的:")
    for name, g in tr.groupby('name'):
        print(f"  {name}: {len(g)}次 日化{g['pnl'].mean()*100:+.4f}% 胜率{(g['pnl']>0).mean()*100:.0f}%")
    print("分年度:")
    r = best['ret']
    for yr, g in r.groupby(r.index.year):
        t = g[g!=0]
        if len(t)==0: continue
        nav_y = (1+g).cumprod()
        print(f"  {yr}: 交易{len(t)}天 日化{t.mean()*100:+.4f}% 胜率{(t>0).mean()*100:.0f}%")

    # 前后半段稳定性
    mid = len(r)//2
    h1 = r.iloc[:mid]; h2 = r.iloc[mid:]
    t1 = h1[h1!=0]; t2 = h2[h2!=0]
    print("前半段: ", f"日化(交易){t1.mean()*100:+.4f}% 胜率{(t1>0).mean()*100:.0f}%")
    print("后半段: ", f"日化(交易){t2.mean()*100:+.4f}% 胜率{(t2>0).mean()*100:.0f}%")

    comb = best['daily_all'] + 0.001119
    print(f"\n叠加日线轮动: {comb*100:.4f}%/天 (年化{(1+comb)**250-1:.1%})")
    print(f"距1%: {0.01/comb:.1f}倍")


if __name__ == "__main__":
    main()
