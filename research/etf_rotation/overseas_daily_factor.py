#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""外盘因子完整验证 (760天日线数据)

验证链路:
  1. 外盘昨日收益率 → 今日ETF开盘跳空幅度 (相关性)
  2. 外盘昨日收益率 → 今日ETF日内收益(open→close) (相关性)
  3. 基于此因子的量化日内策略回测 (在日线层面模拟)

注意: 日内收益用 (close - open)/open 近似，不含止损止盈
     这是对"开盘买、收盘卖"策略的无条件版本，是下界估计
"""
import os, glob
import numpy as np
import pandas as pd

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "data")
OVS  = os.path.join(BASE, "data_overseas")
OUT  = os.path.join(BASE, "out")
os.makedirs(OUT, exist_ok=True)

COST = 0.00005  # 万0.5

ETF_MAP = {
    'sh513100': {'name':'纳指100ETF',  'idx':'100_NDX.csv', 'corr':0.92},
    'sh513500': {'name':'标普500ETF',  'idx':'100_SPX.csv', 'corr':0.90},
    'sh513050': {'name':'中概互联ETF', 'idx':'100_NDX.csv', 'corr':0.75},
    'sh513180': {'name':'恒生科技ETF', 'idx':'100_HSI.csv', 'corr':0.85},
    'sh513130': {'name':'恒生科技2ETF','idx':'100_HSI.csv', 'corr':0.85},
    'sh513520': {'name':'日经ETF',     'idx':'100_N225.csv','corr':0.88},
}


def load_data():
    """加载 ETF 日线 + 外盘日线"""
    etfs = {}
    for code, info in ETF_MAP.items():
        path = os.path.join(DATA, f"{code}.csv")
        if not os.path.exists(path):
            continue
        df = pd.read_csv(path, parse_dates=['date']).set_index('date').sort_index()
        df['intraday'] = (df['close'] - df['open']) / df['open']   # 日内收益
        df['gap_open'] = (df['open'] - df['close'].shift(1)) / df['close'].shift(1)  # 开盘跳空
        etfs[code] = df

    overseas = {}
    for fname in ['100_NDX.csv','100_SPX.csv','100_HSI.csv','100_N225.csv']:
        path = os.path.join(OVS, fname)
        if not os.path.exists(path):
            continue
        df = pd.read_csv(path, index_col='date', parse_dates=True).sort_index()
        df['ret'] = df['close'].pct_change()
        overseas[fname] = df

    return etfs, overseas


def get_signal_series(code, etfs, overseas):
    """构建信号时间序列:  signal[t] = 外盘昨收益 × 相关系数"""
    info = ETF_MAP[code]
    idx_df = overseas.get(info['idx'])
    if idx_df is None or code not in etfs:
        return None, None

    etf_df = etfs[code]

    # 对齐：对每个A股交易日，找外盘最近的收盘收益
    # 美股/日经：早于A股开盘已收盘，用当天或前一天最新外盘
    # 港股：同步开盘，用前一天外盘
    is_hk = 'HSI' in info['idx']

    rows = []
    for td in etf_df.index:
        if is_hk:
            prev_data = idx_df[idx_df.index < td]
        else:
            prev_data = idx_df[idx_df.index <= td]

        if len(prev_data) == 0:
            continue
        last = prev_data.iloc[-1]
        if pd.isna(last['ret']):
            continue

        rows.append({
            'date': td,
            'signal': last['ret'] * info['corr'],
            'intraday': etf_df.loc[td, 'intraday'],
            'gap_open': etf_df.loc[td, 'gap_open'],
        })

    if not rows:
        return None, None

    df = pd.DataFrame(rows).set_index('date').sort_index()
    return df, info


def correlation_analysis(etfs, overseas):
    """外盘信号 vs ETF日内收益 的相关性分析"""
    print("=" * 70)
    print("核心假设验证: 外盘昨收益 → ETF今日日内收益/跳空 (760天)")
    print("=" * 70)

    results = {}
    for code, info in ETF_MAP.items():
        df, _ = get_signal_series(code, etfs, overseas)
        if df is None:
            continue

        # 去掉极端值 (>5sigma)
        for col in ['signal','intraday','gap_open']:
            m, s = df[col].mean(), df[col].std()
            df = df[abs(df[col] - m) < 5 * s]

        corr_intraday = df['signal'].corr(df['intraday'])
        corr_gap      = df['signal'].corr(df['gap_open'])

        # 按信号分组
        buckets = pd.qcut(df['signal'], q=5, labels=['最弱','弱','中','强','最强'])
        gdf = df.groupby(buckets)['intraday'].agg(['mean','count'])

        results[code] = {
            'name': info['name'],
            'n': len(df),
            'corr_intraday': corr_intraday,
            'corr_gap': corr_gap,
            'buckets': gdf,
        }

        print(f"\n{info['name']} ({code}) n={len(df)}")
        print(f"  信号→日内收益 相关系数: {corr_intraday:.3f}")
        print(f"  信号→开盘跳空 相关系数: {corr_gap:.3f}")
        print(f"  按信号五分组，日内均收益:")
        for bucket_label, row in gdf.iterrows():
            print(f"    {bucket_label}: {row['mean']*100:+.4f}%  (n={int(row['count'])})")

    return results


def strategy_backtest(etfs, overseas, signal_threshold=0.003):
    """
    日内策略回测 (日线层面近似):
      条件: 外盘信号 > threshold
      操作: 开盘买入，收盘卖出（近似，不含精确止损止盈）
      目标: 验证因子方向性是否可靠
    """
    print(f"\n{'='*70}")
    print(f"日内策略回测 (信号阈值={signal_threshold*100:.1f}%，无止损版本)")
    print(f"{'='*70}")

    all_daily = {}

    for code, info in ETF_MAP.items():
        df, _ = get_signal_series(code, etfs, overseas)
        if df is None:
            continue

        # 只在信号超阈值时交易
        trade_days = df[df['signal'] > signal_threshold]
        no_trade = df[df['signal'] <= signal_threshold]

        pnl = trade_days['intraday'] - 2 * COST
        all_daily[code] = {
            'trade_days': len(trade_days),
            'total_days': len(df),
            'daily_mean': pnl.mean(),
            'win_rate': (pnl > 0).mean(),
            'avg_win': pnl[pnl>0].mean(),
            'avg_loss': pnl[pnl<=0].mean(),
            'pf': abs(pnl[pnl>0].sum()/pnl[pnl<=0].sum()) if (pnl<=0).any() else float('inf'),
            'sharpe': pnl.mean() / pnl.std() * (250**0.5) if pnl.std() > 0 else 0,
            'name': info['name'],
        }

        print(f"\n{info['name']:14s}: 交易{len(trade_days)}/{len(df)}天 "
              f"日化{pnl.mean()*100:+.4f}%  胜率{(pnl>0).mean()*100:.1f}%  "
              f"盈亏比{all_daily[code]['pf']:.2f}  Sharpe{all_daily[code]['sharpe']:.2f}")

    return all_daily


def best_etf_selection(etfs, overseas, threshold=0.003):
    """
    每天选信号最强的ETF买入 (开→收)

    这是完整的"每日选最优标的"策略
    """
    print(f"\n{'='*70}")
    print(f"动态选股策略: 每日选外盘信号最强ETF (阈值{threshold*100:.1f}%)")
    print(f"{'='*70}")

    # 构建所有ETF的信号矩阵
    all_signals = {}
    all_intraday = {}
    for code in ETF_MAP:
        df, _ = get_signal_series(code, etfs, overseas)
        if df is None:
            continue
        all_signals[code] = df['signal']
        all_intraday[code] = df['intraday']

    if not all_signals:
        return None

    sig_df = pd.DataFrame(all_signals).dropna(how='all')
    ret_df = pd.DataFrame(all_intraday).reindex(sig_df.index)

    daily_returns = []
    trade_log = []

    for td in sig_df.index:
        row = sig_df.loc[td]
        valid = row.dropna()

        # 找信号最强
        if valid.empty or valid.max() < threshold:
            daily_returns.append(0.0)
            continue

        best_code = valid.idxmax()
        signal_val = valid[best_code]
        intraday_ret = ret_df.loc[td, best_code] if best_code in ret_df.columns else 0.0
        pnl = intraday_ret - 2 * COST

        daily_returns.append(pnl)
        trade_log.append({
            'date': td, 'code': best_code,
            'name': ETF_MAP[best_code]['name'],
            'signal': signal_val,
            'intraday': intraday_ret,
            'pnl': pnl
        })

    ret_series = pd.Series(daily_returns, index=sig_df.index)
    trades_df = pd.DataFrame(trade_log)
    n_total = len(ret_series)
    n_trade = len(trades_df)

    if n_trade == 0:
        print("无交易信号")
        return None

    nav = (1 + ret_series).cumprod()
    ann = nav.iloc[-1]**(250/n_total) - 1
    vol = ret_series.std() * 250**0.5
    sharpe = ann/vol if vol > 0 else 0
    dd = (nav/nav.cummax()-1).min()

    pnl_series = trades_df['pnl']
    win_rate = (pnl_series > 0).mean()
    avg_win  = pnl_series[pnl_series>0].mean()
    avg_loss = pnl_series[pnl_series<=0].mean()
    pf = abs(pnl_series[pnl_series>0].sum() / pnl_series[pnl_series<=0].sum()) if (pnl_series<=0).any() else float('inf')

    print(f"样本: {n_total}天 | 交易: {n_trade}天 ({n_trade/n_total*100:.0f}%)")
    print(f"日化(全部): {ret_series.mean()*100:.4f}%  年化: {ann*100:.2f}%  Sharpe: {sharpe:.2f}")
    print(f"日化(交易日): {pnl_series.mean()*100:.4f}%  最大回撤: {dd*100:.2f}%")
    print(f"胜率: {win_rate*100:.1f}%  盈亏比: {pf:.2f}")
    print(f"均盈: {avg_win*100:.4f}%  均亏: {avg_loss*100:.4f}%")

    # 按标的统计
    print(f"\n各ETF被选次数:")
    code_counts = trades_df.groupby('name').agg(
        count=('pnl','count'),
        mean_pnl=('pnl','mean'),
        win_rate=('pnl', lambda x: (x>0).mean())
    ).sort_values('count', ascending=False)
    for _, row in code_counts.iterrows():
        print(f"  {row.name:14s}: {int(row['count'])}次  "
              f"日化{row['mean_pnl']*100:+.4f}%  胜率{row['win_rate']*100:.0f}%")

    # 与日线轮动叠加
    daily_rotation = 0.001119
    combined = ret_series.mean() + daily_rotation
    print(f"\n与日线轮动叠加 (仓位分离):")
    print(f"  日线策略:   {daily_rotation*100:.4f}%/天")
    print(f"  外盘日内:   {ret_series.mean()*100:.4f}%/天")
    print(f"  理论合计:   {combined*100:.4f}%/天  年化{(1+combined)**250-1:.1%}")
    print(f"  距1%目标:   {(0.01-combined)*100:.4f}%/天 ({0.01/combined:.1f}倍)")

    # 分年度表现
    print(f"\n分年度收益:")
    ret_series.index = pd.DatetimeIndex(ret_series.index)
    for yr, grp in ret_series.groupby(ret_series.index.year):
        trade_grp = grp[grp != 0]
        if len(trade_grp) == 0:
            continue
        nav_yr = (1 + grp).cumprod()
        ann_yr = nav_yr.iloc[-1]**(250/len(grp)) - 1
        print(f"  {yr}: 年化{ann_yr*100:+.1f}%  "
              f"交易{len(trade_grp)}天  日化{trade_grp.mean()*100:+.4f}%  "
              f"胜率{(trade_grp>0).mean()*100:.0f}%")

    return ret_series, trades_df, {
        'daily_mean_all': ret_series.mean(),
        'daily_mean_trade': pnl_series.mean(),
        'annualized': ann,
        'sharpe': sharpe,
        'max_drawdown': dd,
        'win_rate': win_rate,
        'profit_factor': pf,
        'n_trade': n_trade,
        'n_total': n_total,
    }


def main():
    etfs, overseas = load_data()
    print(f"已加载 {len(etfs)} 只ETF, {len(overseas)} 个外盘指数")
    print(f"ETF样本: {list(etfs.values())[0].index[0].date()} ~ "
          f"{list(etfs.values())[0].index[-1].date()}")
    print(f"外盘样本: {list(overseas.values())[0].index[0].date()} ~ "
          f"{list(overseas.values())[0].index[-1].date()}")

    # 1. 相关性验证
    corr_results = correlation_analysis(etfs, overseas)

    # 2. 单ETF分开测
    single_results = strategy_backtest(etfs, overseas, signal_threshold=0.003)

    # 3. 动态选最优ETF
    result = best_etf_selection(etfs, overseas, threshold=0.003)

    # 4. 诚实结论
    print(f"\n{'='*70}")
    print("诚实结论")
    print(f"{'='*70}")
    if result:
        _, _, stats = result
        daily_all = stats['daily_mean_all']
        pf = stats['profit_factor']
        wr = stats['win_rate']

        if pf > 1.5 and wr > 0.55:
            print(f"[+] 因子有效: 盈亏比{pf:.2f}>1.5, 胜率{wr*100:.0f}%>55%")
            print(f"[+] 日化: {daily_all*100:.4f}%/天 (全部交易日)")
        else:
            print(f"[-] 因子偏弱: 盈亏比{pf:.2f}, 胜率{wr*100:.0f}%")

        combined = daily_all + 0.001119
        print(f"\n加上日线轮动, 总计 {combined*100:.4f}%/天 "
              f"(年化{(1+combined)**250-1:.1%})")
        gap = 0.01 - combined
        print(f"距1%目标还差 {gap*100:.4f}%/天 ({0.01/combined:.1f}倍)")
        print()
        print("要达到1%日化，以下路径可选：")
        print(f"  A. 加杠杆: 现有策略×{0.01/combined:.1f}倍 (不符合约束)")
        print(f"  B. 增加信号精度: 结合成交量/开盘跳空方向过滤")
        print(f"  C. 多策略并行: ETF轮动+T+0+期权保护 (期权需权限)")
        print(f"  D. 诚实接受: {combined*100:.2f}%/天是当前条件下的合理上界")


if __name__ == "__main__":
    main()
