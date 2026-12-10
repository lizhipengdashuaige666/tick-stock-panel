#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""开盘跳空方向过滤测试: T+0买入前要求ETF跳空方向与信号一致"""
import os
import pandas as pd

BASE = os.path.dirname(os.path.abspath(__file__))
DATA_MIN = os.path.join(BASE, "data_minute_full")
DATA_OVS = os.path.join(BASE, "data_overseas")
COST = 0.00005

T0 = {
    'sh513520': {'name': '日经ETF', 'idx': '100_N225.csv', 'corr': 0.88},
    'sh513100': {'name': '纳指ETF', 'idx': '100_NDX.csv',  'corr': 0.92},
}


def load():
    minute = {}
    for code in T0:
        df = pd.read_csv(os.path.join(DATA_MIN, f"{code}_5m_full.csv"),
                         parse_dates=['time']).set_index('time').sort_index()
        minute[code] = df
    overseas = {}
    for f in ['100_N225.csv', '100_NDX.csv']:
        df = pd.read_csv(os.path.join(DATA_OVS, f), index_col='date', parse_dates=True).sort_index()
        df['ret'] = df['close'].pct_change()
        overseas[f] = df
    return minute, overseas


def signal(td, code, overseas):
    idx = overseas[T0[code]['idx']]
    prev = idx[idx.index <= pd.Timestamp(td)]
    if len(prev) == 0: return None
    r = prev.iloc[-1]['ret']
    return None if pd.isna(r) else r * T0[code]['corr']


def prev_close_map(minute, code):
    """每个交易日的昨收 (用前一日最后一根K线close)"""
    df = minute[code]
    day_close = df.groupby(df.index.date)['close'].last()
    dates = list(day_close.index)
    pc = {}
    for i, d in enumerate(dates):
        if i == 0: continue
        pc[d] = day_close.iloc[i-1]
    return pc


def simulate(day_min, sl, tp):
    if len(day_min) < 3: return None
    entry = day_min.iloc[1]
    px_e = entry['close']
    px_sl = px_e * (1 - sl)
    px_tp = px_e * (1 + tp)
    t_force = entry.name.replace(hour=14, minute=55)
    for i in range(2, len(day_min)):
        bar = day_min.iloc[i]
        if bar['low'] <= px_sl:
            return px_sl/px_e - 1 - 2*COST
        if bar['high'] >= px_tp:
            return px_tp/px_e - 1 - 2*COST
        if bar.name >= t_force:
            return bar['close']/px_e - 1 - 2*COST
    return day_min.iloc[-1]['close']/px_e - 1 - 2*COST


def run(minute, overseas, th, sl, tp, gap_mode):
    """gap_mode: 'none' 不过滤 | 'up' 跳空高开才买 | 'gap_sig' 跳空方向与信号同向"""
    pcs = {c: prev_close_map(minute, c) for c in minute}
    all_dates = sorted({d.date() for df in minute.values() for d in df.index})
    daily, trades = [], []
    for td in all_dates:
        cands = []
        for code in minute:
            s = signal(td, code, overseas)
            if s is not None and s > th:
                cands.append((s, code))
        if not cands:
            daily.append(0.0); continue
        _, best = max(cands)
        dm = minute[best][minute[best].index.date == td]
        if len(dm) < 3:
            daily.append(0.0); continue
        if gap_mode != 'none':
            pc = pcs[best].get(td)
            if pc is None:
                daily.append(0.0); continue
            gap = dm.iloc[0]['open'] / pc - 1
            if gap_mode == 'up' and gap <= 0:
                daily.append(0.0); continue
            if gap_mode == 'gap_sig':
                # 高开>0.2% 才买 (确认外盘利好已被市场定价方向)
                if gap <= 0.002:
                    daily.append(0.0); continue
        p = simulate(dm, sl, tp)
        if p is None:
            daily.append(0.0); continue
        daily.append(p)
        trades.append({'date': td, 'code': best, 'pnl': p,
                       'name': T0[best]['name']})
    return pd.Series(daily, index=all_dates), pd.DataFrame(trades)


def main():
    minute, overseas = load()
    print(f"{'过滤方式':<22} {'日化(全)':>9} {'日化(交易)':>10} {'交易数':>6} {'胜率':>6} {'盈亏比':>6}")
    print("-" * 70)
    for label, mode in [('无过滤', 'none'), ('只买高开', 'up'),
                        ('高开>0.2%', 'gap_sig')]:
        for th in [0.005]:
            ret, tr = run(minute, overseas, th, 0.015, 0.025, mode)
            if len(tr) == 0:
                print(f"{label:<22} 无交易"); continue
            p = tr['pnl']
            w = p[p > 0]; l = p[p <= 0]
            pf = abs(w.sum()/l.sum()) if len(l) > 0 and l.sum() != 0 else float('inf')
            print(f"{label:<22} {ret.mean()*100:>+8.4f}% {p.mean()*100:>+9.4f}% "
                  f"{len(tr):>6} {(p>0).mean()*100:>5.1f}% {pf:>6.2f}")

    # 最优组合下分标的
    ret, tr = run(minute, overseas, 0.005, 0.015, 0.025, 'gap_sig')
    print("\n高开>0.2%过滤 分标的:")
    for nm, g in tr.groupby('name'):
        p = g['pnl']
        print(f"  {nm}: {len(g)}笔  日化{p.mean()*100:+.4f}%  胜率{(p>0).mean()*100:.0f}%")


if __name__ == "__main__":
    main()
