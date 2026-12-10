#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""外盘因子日内策略 完整回测 (100-130天 5分钟数据)

明确规则：
  标的: 日经ETF(sh513520) + 纳指ETF(sh513100)
  信号: 外盘昨收益 × 相关系数 > 阈值
  买入: 信号触发日 09:40 (开盘第2根5m K线收盘)
  止损: 买入价 × (1 - SL)  → 触低即出，百分百执行
  止盈: 买入价 × (1 + TP)  → 触高即出，百分百执行
  时间止: 14:00 还未触发止损/止盈则平仓 (收盘价)
  收盘止: 14:55 强制平仓

指标输出：日化收益/胜率/盈亏比/Sharpe/最大回撤
"""
import os, glob
import numpy as np
import pandas as pd

BASE       = os.path.dirname(os.path.abspath(__file__))
DATA_MIN   = os.path.join(BASE, "data_minute_full")
DATA_OVS   = os.path.join(BASE, "data_overseas")
COST       = 0.00005

ETF_MAP = {
    'sh513520': {'name':'日经ETF',  'idx':'100_N225.csv', 'corr':0.88, 'is_hk':False},
    'sh513100': {'name':'纳指ETF',  'idx':'100_NDX.csv',  'corr':0.92, 'is_hk':False},
}


def load():
    minute = {}
    for code in ETF_MAP:
        path = os.path.join(DATA_MIN, f"{code}_5m_full.csv")
        if not os.path.exists(path):
            continue
        df = pd.read_csv(path, parse_dates=['time']).set_index('time').sort_index()
        minute[code] = df
    overseas = {}
    for f in ['100_N225.csv','100_NDX.csv']:
        df = pd.read_csv(os.path.join(DATA_OVS, f), index_col='date', parse_dates=True).sort_index()
        df['ret'] = df['close'].pct_change()
        overseas[f] = df
    return minute, overseas


def signal_on_date(td, code, overseas):
    info = ETF_MAP[code]
    idx  = overseas[info['idx']]
    prev = idx[idx.index <= pd.Timestamp(td)]
    if len(prev) == 0: return None
    r = prev.iloc[-1]['ret']
    return None if pd.isna(r) else r * info['corr']


def simulate(day_min, sl, tp, time_stop_h=14):
    if len(day_min) < 3:
        return None
    entry_bar = day_min.iloc[1]          # 第2根 K线 (09:40)
    entry_px  = entry_bar['close']
    stop_px   = entry_px * (1 - sl)
    tgt_px    = entry_px * (1 + tp)
    t_stop    = entry_bar.name.replace(hour=time_stop_h, minute=0, second=0)
    t_close   = entry_bar.name.replace(hour=14, minute=55, second=0)

    for i in range(2, len(day_min)):
        bar = day_min.iloc[i]
        t   = bar.name
        if bar['low'] <= stop_px:
            return {'pnl': stop_px/entry_px - 1 - 2*COST, 'reason':'stop_loss'}
        if bar['high'] >= tgt_px:
            return {'pnl': tgt_px/entry_px  - 1 - 2*COST, 'reason':'take_profit'}
        if t >= t_stop:
            return {'pnl': bar['close']/entry_px - 1 - 2*COST, 'reason':'time_stop'}
        if t >= t_close:
            return {'pnl': bar['close']/entry_px - 1 - 2*COST, 'reason':'force_close'}

    last = day_min.iloc[-1]
    return {'pnl': last['close']/entry_px - 1 - 2*COST, 'reason':'end_of_day'}


def backtest(minute, overseas, threshold, sl, tp, ts_h=14):
    all_dates = sorted({d.date() for df in minute.values() for d in df.index})
    daily, trades = [], []

    for td in all_dates:
        # 两只ETF里选信号最强的
        cands = []
        for code in ETF_MAP:
            if code not in minute: continue
            sig = signal_on_date(td, code, overseas)
            if sig is not None and sig > threshold:
                cands.append((sig, code))
        if not cands:
            daily.append(0.0)
            continue
        _, best = max(cands)
        day_min = minute[best][minute[best].index.date == td]
        t = simulate(day_min, sl, tp, time_stop_h=ts_h)
        if t is None:
            daily.append(0.0)
            continue
        daily.append(t['pnl'])
        trades.append({'date': td, 'code': best, 'pnl': t['pnl'],
                       'reason': t['reason'],
                       'name': ETF_MAP[best]['name']})

    ret    = pd.Series(daily, index=all_dates)
    tr_df  = pd.DataFrame(trades)
    return ret, tr_df


def stats(ret, tr_df, label):
    n   = len(ret)
    nav = (1+ret).cumprod()
    ann = nav.iloc[-1]**(250/n) - 1
    vol = ret.std() * 250**0.5
    sh  = ann/vol if vol>0 else 0
    dd  = (nav/nav.cummax()-1).min()

    if len(tr_df) == 0:
        print(f"{label}: 无交易")
        return {}

    pnl = tr_df['pnl']
    wr  = (pnl>0).mean()
    w   = pnl[pnl>0];  l = pnl[pnl<=0]
    pf  = abs(w.sum()/l.sum()) if len(l)>0 and l.sum()!=0 else float('inf')

    exits = tr_df['reason'].value_counts().to_dict()
    exit_str = '  '.join(f"{k}:{v}" for k,v in exits.items())

    print(f"\n{label}")
    print(f"  交易{len(tr_df)}/{n}天  日化(全){ret.mean()*100:+.4f}%  日化(交易){pnl.mean()*100:+.4f}%")
    print(f"  年化{ann*100:+.2f}%  Sharpe{sh:.2f}  回撤{dd*100:.2f}%")
    print(f"  胜率{wr*100:.1f}%  盈亏比{pf:.2f}  均盈{w.mean()*100:.4f}%  均亏{l.mean()*100:.4f}%")
    print(f"  退出: {exit_str}")
    return {'daily_all': ret.mean(), 'daily_tr': pnl.mean(),
            'ann': ann, 'sharpe': sh, 'dd': dd,
            'wr': wr, 'pf': pf, 'n': n, 'n_trade': len(tr_df)}


def main():
    minute, overseas = load()
    print("=" * 70)
    print("外盘因子日内策略 完整回测 (止损止盈版)")
    print("=" * 70)
    for c, df in minute.items():
        days = df.index.normalize().nunique()
        print(f"  {c}: {days}交易日 ({df.index[0].date()}~{df.index[-1].date()})")

    # 参数网格: (阈值, 止损, 止盈, 时间止损小时)
    configs = [
        (0.005, 0.015, 0.025, 14),   # 基准最优
        (0.005, 0.015, 0.025, 15),   # 不时间止损, 持到收盘
        (0.005, 0.015, 0.025, 13),   # 更早
        (0.005, 0.020, 0.030, 15),   # 持到收盘+宽区间
        (0.003, 0.015, 0.025, 15),
        (0.008, 0.015, 0.025, 15),
    ]

    best = None
    print(f"\n{'参数':<40} {'日化(全)':>9} {'日化(交易)':>11} {'胜率':>7} {'盈亏比':>7} {'Sharpe':>7}")
    print("-" * 85)

    for th, sl, tp, ts in configs:
        ret, tr = backtest(minute, overseas, th, sl, tp, ts_h=ts)
        r = stats(ret, tr, f"阈值{th*100:.1f}% SL{sl*100:.1f}% TP{tp*100:.1f}% TS{ts}时")
        label = f"阈值{th*100:.1f}% SL{sl*100:.1f}% TP{tp*100:.1f}% TS{ts}时"
        d = r.get('daily_all',0)
        dt = r.get('daily_tr',0)
        wr = r.get('wr',0)
        pf = r.get('pf',0)
        sh = r.get('sharpe',0)
        print(f"  {label:<37} {d*100:>8.4f}% {dt*100:>10.4f}% {wr*100:>6.1f}% {pf:>7.2f} {sh:>7.2f}")
        if best is None or r.get('sharpe',0) > best.get('sharpe',0):
            best = r; best['label'] = label; best['th'] = th; best['sl'] = sl; best['tp'] = tp; best['ts'] = ts

    # 最优参数下的详细分析
    print(f"\n{'='*70}")
    print(f"最优参数: {best['label']}")
    th, sl, tp = best['th'], best['sl'], best['tp']
    ret, tr = backtest(minute, overseas, th, sl, tp, ts_h=best.get('ts',14))

    # 前后半段
    mid = len(ret)//2
    h1_tr = tr[tr['date'] <= ret.index[mid]]
    h2_tr = tr[tr['date'] >  ret.index[mid]]
    pnl1 = h1_tr['pnl']; pnl2 = h2_tr['pnl']
    print(f"  前半段: {len(h1_tr)}笔  日化{pnl1.mean()*100:+.4f}%  胜率{(pnl1>0).mean()*100:.0f}%")
    print(f"  后半段: {len(h2_tr)}笔  日化{pnl2.mean()*100:+.4f}%  胜率{(pnl2>0).mean()*100:.0f}%")

    # 分月
    tr['month'] = pd.to_datetime(tr['date']).dt.to_period('M')
    print(f"\n  分月收益:")
    for mo, g in tr.groupby('month'):
        p = g['pnl']
        print(f"    {mo}: {len(g)}笔  日化{p.mean()*100:+.4f}%  胜率{(p>0).mean()*100:.0f}%")

    # 分标的
    print(f"\n  分标的:")
    for name, g in tr.groupby('name'):
        p = g['pnl']
        print(f"    {name}: {len(g)}笔  日化{p.mean()*100:+.4f}%  胜率{(p>0).mean()*100:.0f}%")

    # 与日线叠加
    daily_all = ret.mean()
    daily_rot = 0.001119
    comb = daily_all + daily_rot
    print(f"\n{'='*70}")
    print(f"策略叠加 (仓位分离):")
    print(f"  日线ETF轮动:   {daily_rot*100:.4f}%/天 (年化{(1+daily_rot)**250-1:.1%})")
    print(f"  日内外盘T+0:   {daily_all*100:.4f}%/天 (年化{(1+daily_all)**250-1:.1%})")
    print(f"  理论合计:      {comb*100:.4f}%/天 (年化{(1+comb)**250-1:.1%})")
    print(f"  距1%:          {0.01/comb:.1f}倍")
    print()
    print(f"注: 分钟数据样本={len(set(tr['date']))}笔/"
          f"{ret.index.normalize().nunique() if hasattr(ret.index,'normalize') else len(set(tr['date']))}交易日")


if __name__ == "__main__":
    main()
