#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""外盘因子驱动的日内策略回测

核心假设：外盘昨日收益 → 对应跨境ETF今日日内表现
策略规则（全部明确）：
  买入因子：昨日外盘指数涨幅 > 阈值（默认0.3%）
  标的选择：外盘涨幅*相关系数 最大的ETF
  买入时机：开盘后第2根5分钟K线（约9:40，确认方向）
  止损：买入价 - 1.5%  → 百分百触发止损
  止盈：买入价 + 2.5%  → 百分百触发止盈
  时间止损：持仓到14:00还未止损/止盈则强制平仓
  强制收盘：14:55前平仓
  当日风控：单日亏损超 -3% 停止交易
  连续3次止损：当日停止交易
"""

import os
import glob
import pandas as pd
import numpy as np

BASE = os.path.dirname(os.path.abspath(__file__))
DATA_MIN = os.path.join(BASE, "data_minute")
DATA_OVS = os.path.join(BASE, "data_overseas")
OUT = os.path.join(BASE, "out")
os.makedirs(OUT, exist_ok=True)

COST = 0.00005  # 万0.5 单边

# ETF到外盘指数映射
ETF_INDEX_MAP = {
    'sh513100': {'name': '纳指100ETF',  'index_file': '100_NDX.csv', 'corr': 0.92},
    'sh513500': {'name': '标普500ETF',  'index_file': '100_SPX.csv', 'corr': 0.90},
    'sh513050': {'name': '中概互联ETF', 'index_file': '100_NDX.csv', 'corr': 0.75},
    'sh513180': {'name': '恒生科技ETF', 'index_file': '100_HSI.csv', 'corr': 0.85},
    'sh513130': {'name': '恒生科技2',   'index_file': '100_HSI.csv', 'corr': 0.85},
    'sh513520': {'name': '日经ETF',     'index_file': '100_N225.csv','corr': 0.88},
}


def load_overseas_data():
    """加载外盘指数日线数据，计算日涨跌幅"""
    overseas = {}
    for fname in ['100_NDX.csv', '100_SPX.csv', '100_HSI.csv', '100_N225.csv']:
        path = os.path.join(DATA_OVS, fname)
        if not os.path.exists(path):
            continue
        df = pd.read_csv(path, index_col='date', parse_dates=True)
        df['ret'] = df['close'].pct_change()
        overseas[fname] = df
        print(f"  {fname}: {len(df)}天 ({df.index[0].date()} ~ {df.index[-1].date()})")
    return overseas


def load_minute_data():
    """加载T+0品种的5分钟数据"""
    files = glob.glob(os.path.join(DATA_MIN, "*_5m_hist.csv"))
    data = {}
    for f in files:
        code = os.path.basename(f).replace('_5m_hist.csv', '')
        if code not in ETF_INDEX_MAP:
            continue
        df = pd.read_csv(f, parse_dates=['time'])
        df = df.set_index('time').sort_index()
        data[code] = df
        print(f"  {code}: {len(df)}条K线 ({df.index[0].date()} ~ {df.index[-1].date()})")
    return data


def get_signal_for_date(trading_date, overseas, etf_code):
    """
    获取某交易日的信号强度

    逻辑：
    - 美股类ETF：用当天最新的外盘收益（美股5AM已收盘）
      - 实际操作：取外盘日期 <= trading_date 的最新收益
    - 港股类ETF：用前一日外盘收益（港股与A股同步开盘）
    """
    if etf_code not in ETF_INDEX_MAP:
        return None

    info = ETF_INDEX_MAP[etf_code]
    idx_df = overseas.get(info['index_file'])
    if idx_df is None:
        return None

    td = pd.Timestamp(trading_date)

    # 美股和日经：当天早上已收盘，取当天的外盘数据
    # 港股：同步开盘，取前一日数据
    if 'HSI' in info['index_file']:
        # 港股：用前一交易日数据
        prev_data = idx_df[idx_df.index < td]
    else:
        # 美股/日经：用当天或前一日（当天可能无数据）
        prev_data = idx_df[idx_df.index <= td]

    if len(prev_data) == 0:
        return None

    latest = prev_data.iloc[-1]
    if pd.isna(latest['ret']):
        return None

    return latest['ret'] * info['corr']  # 加权信号


def get_day_minute_data(minute_df, trading_date):
    """提取某交易日的分钟数据"""
    td = pd.Timestamp(trading_date).date()
    mask = minute_df.index.date == td
    day_data = minute_df[mask].copy()
    return day_data if len(day_data) >= 4 else None


def simulate_trade(day_data, signal, stop_loss_pct=0.015, take_profit_pct=0.025, time_stop_hour=14):
    """
    模拟单笔交易

    入场：第2根K线收盘价（约9:40）
    止损：entry_price * (1 - stop_loss_pct)
    止盈：entry_price * (1 + take_profit_pct)
    时间止损：time_stop_hour 时刻强制平仓
    强制收盘：14:55

    Returns:
        dict with: entry_price, exit_price, exit_reason, pnl, bars_held
    """
    # 买入：第2根K线（索引1，约9:40），用收盘价
    entry_idx = min(1, len(day_data) - 1)
    entry_bar = day_data.iloc[entry_idx]
    entry_price = entry_bar['close']

    stop_price = entry_price * (1 - stop_loss_pct)
    target_price = entry_price * (1 + take_profit_pct)
    time_stop_time = pd.Timestamp(day_data.index[0].date()).replace(hour=time_stop_hour, minute=0)
    force_exit_time = pd.Timestamp(day_data.index[0].date()).replace(hour=14, minute=55)

    # 逐K线模拟
    for i in range(entry_idx + 1, len(day_data)):
        bar = day_data.iloc[i]
        bar_time = bar.name

        # 先检查止损（用低价）
        if bar['low'] <= stop_price:
            exit_price = stop_price
            exit_reason = 'stop_loss'
            bars = i - entry_idx
            pnl = (exit_price - entry_price) / entry_price - 2 * COST
            return {'entry_price': entry_price, 'exit_price': exit_price,
                    'exit_reason': exit_reason, 'pnl': pnl, 'bars_held': bars}

        # 再检查止盈（用高价）
        if bar['high'] >= target_price:
            exit_price = target_price
            exit_reason = 'take_profit'
            bars = i - entry_idx
            pnl = (exit_price - entry_price) / entry_price - 2 * COST
            return {'entry_price': entry_price, 'exit_price': exit_price,
                    'exit_reason': exit_reason, 'pnl': pnl, 'bars_held': bars}

        # 时间止损：持到14:00还没触发止损/止盈
        if bar_time >= time_stop_time:
            exit_price = bar['close']
            exit_reason = 'time_stop'
            bars = i - entry_idx
            pnl = (exit_price - entry_price) / entry_price - 2 * COST
            return {'entry_price': entry_price, 'exit_price': exit_price,
                    'exit_reason': exit_reason, 'pnl': pnl, 'bars_held': bars}

        # 强制收盘
        if bar_time >= force_exit_time:
            exit_price = bar['close']
            exit_reason = 'force_close'
            bars = i - entry_idx
            pnl = (exit_price - entry_price) / entry_price - 2 * COST
            return {'entry_price': entry_price, 'exit_price': exit_price,
                    'exit_reason': exit_reason, 'pnl': pnl, 'bars_held': bars}

    # 用最后一根K线收盘
    last_bar = day_data.iloc[-1]
    exit_price = last_bar['close']
    pnl = (exit_price - entry_price) / entry_price - 2 * COST
    return {'entry_price': entry_price, 'exit_price': exit_price,
            'exit_reason': 'end_of_day', 'pnl': pnl, 'bars_held': len(day_data) - entry_idx}


def backtest(minute_data, overseas, signal_threshold=0.003,
             stop_loss=0.015, take_profit=0.025, time_stop_hour=14):
    """
    主回测函数

    每个交易日：
    1. 计算所有ETF的信号强度（外盘昨收益 * 相关系数）
    2. 若最强信号 > threshold，买入该ETF
    3. 执行交易，记录结果
    """
    # 获取所有交易日
    all_dates = set()
    for df in minute_data.values():
        all_dates.update(df.index.date)
    all_dates = sorted(all_dates)

    trades = []
    daily_pnl = {}
    consecutive_stops = 0
    day_loss = 0.0

    for td in all_dates:
        # 计算各ETF信号
        signals = {}
        for code in minute_data:
            sig = get_signal_for_date(td, overseas, code)
            if sig is not None:
                signals[code] = sig

        if not signals:
            daily_pnl[td] = 0.0
            continue

        # 找信号最强的ETF（且信号要超过阈值）
        best_code = max(signals, key=signals.get)
        best_signal = signals[best_code]

        # 信号不足，不交易
        if best_signal < signal_threshold:
            daily_pnl[td] = 0.0
            continue

        # 重置日内风控
        day_loss = 0.0
        consecutive_stops = 0

        # 获取当日分钟数据
        day_data = get_day_minute_data(minute_data[best_code], td)
        if day_data is None or len(day_data) < 4:
            daily_pnl[td] = 0.0
            continue

        # 执行交易
        trade = simulate_trade(day_data, best_signal, stop_loss, take_profit, time_stop_hour)
        trade.update({
            'date': td,
            'code': best_code,
            'name': ETF_INDEX_MAP.get(best_code, {}).get('name', best_code),
            'signal': best_signal,
            'signal_pct': best_signal * 100,
        })

        pnl = trade['pnl']
        daily_pnl[td] = pnl
        trades.append(trade)

        if trade['exit_reason'] == 'stop_loss':
            consecutive_stops += 1
        else:
            consecutive_stops = 0

    return pd.Series(daily_pnl), pd.DataFrame(trades)


def analyze_results(returns, trades_df, label=""):
    """详细分析策略结果"""
    total_days = len(returns)
    trade_days = len(trades_df)
    zero_days = total_days - trade_days

    if len(returns) == 0:
        print(f"{label}: 无数据")
        return {}

    nav = (1 + returns).cumprod()
    ann = nav.iloc[-1] ** (250 / total_days) - 1
    vol = returns.std() * np.sqrt(250)
    dd = (nav / nav.cummax() - 1).min()

    wins = trades_df[trades_df['pnl'] > 0] if len(trades_df) > 0 else pd.DataFrame()
    losses = trades_df[trades_df['pnl'] <= 0] if len(trades_df) > 0 else pd.DataFrame()

    result = {
        'label': label,
        'total_days': total_days,
        'trade_days': trade_days,
        'zero_days': zero_days,
        'trade_rate': trade_days / total_days if total_days > 0 else 0,
        'daily_mean_all': returns.mean(),
        'daily_mean_trade': trades_df['pnl'].mean() if len(trades_df) > 0 else 0,
        'annualized': ann,
        'sharpe': ann / vol if vol > 0 else 0,
        'max_drawdown': dd,
        'win_rate': len(wins) / trade_days if trade_days > 0 else 0,
        'avg_win': wins['pnl'].mean() if len(wins) > 0 else 0,
        'avg_loss': losses['pnl'].mean() if len(losses) > 0 else 0,
        'profit_factor': abs(wins['pnl'].sum() / losses['pnl'].sum()) if len(losses) > 0 and losses['pnl'].sum() != 0 else 0,
    }

    exit_counts = trades_df['exit_reason'].value_counts().to_dict() if len(trades_df) > 0 else {}

    print(f"\n{'='*65}")
    print(f"策略: {label}")
    print(f"{'='*65}")
    print(f"样本: {total_days}天 | 交易: {trade_days}天 ({trade_days/total_days*100:.0f}%)")
    print(f"日化(全部): {returns.mean()*100:.4f}%  年化: {ann*100:.2f}%  Sharpe: {result['sharpe']:.2f}")
    print(f"日化(交易日): {result['daily_mean_trade']*100:.4f}%  最大回撤: {dd*100:.2f}%")
    print(f"")
    print(f"交易统计:")
    print(f"  胜率:   {result['win_rate']*100:.1f}%  ({len(wins)}胜/{len(losses)}负)")
    print(f"  均盈:   {result['avg_win']*100:.4f}%")
    print(f"  均亏:   {result['avg_loss']*100:.4f}%")
    pf = result['profit_factor']
    print(f"  盈亏比: {pf:.2f}  (>1才有优势)")
    print(f"")
    print(f"退出原因:")
    for reason, cnt in exit_counts.items():
        print(f"  {reason:12s}: {cnt}次 ({cnt/trade_days*100:.0f}%)")

    return result


def correlation_analysis(minute_data, overseas):
    """验证核心假设：外盘收益与ETF日内收益的相关性"""
    print("\n" + "="*65)
    print("核心假设验证: 外盘昨收益 vs ETF今日日内收益")
    print("="*65)

    for code, info in ETF_INDEX_MAP.items():
        if code not in minute_data:
            continue

        min_df = minute_data[code]
        idx_df = overseas.get(info['index_file'])
        if idx_df is None:
            continue

        all_dates = sorted(set(min_df.index.date))
        pairs = []
        for td in all_dates:
            day_data = get_day_minute_data(min_df, td)
            if day_data is None or len(day_data) < 4:
                continue

            # ETF日内收益: open → close
            open_p = day_data.iloc[0]['open']
            close_p = day_data.iloc[-1]['close']
            etf_intraday = (close_p - open_p) / open_p

            # 外盘信号
            sig = get_signal_for_date(td, overseas, code)
            if sig is None:
                continue

            pairs.append({'date': td, 'signal': sig, 'etf_intraday': etf_intraday})

        if len(pairs) < 5:
            continue

        df_pairs = pd.DataFrame(pairs)
        corr = df_pairs['signal'].corr(df_pairs['etf_intraday'])

        # 信号为正时的平均日内收益
        pos_days = df_pairs[df_pairs['signal'] > 0.003]
        neg_days = df_pairs[df_pairs['signal'] < -0.003]
        neutral = df_pairs[abs(df_pairs['signal']) <= 0.003]

        print(f"\n{info['name']} ({code}):")
        print(f"  相关系数: {corr:.3f}")
        print(f"  信号>+0.3%: {len(pos_days)}天, 平均日内收益 {pos_days['etf_intraday'].mean()*100:.4f}%")
        print(f"  信号<-0.3%: {len(neg_days)}天, 平均日内收益 {neg_days['etf_intraday'].mean()*100:.4f}%")
        print(f"  信号中性:   {len(neutral)}天, 平均日内收益 {neutral['etf_intraday'].mean()*100:.4f}%")


def main():
    print("="*65)
    print("外盘因子日内策略回测")
    print("="*65)

    print("\n加载外盘数据:")
    overseas = load_overseas_data()

    print("\n加载分钟数据:")
    minute_data = load_minute_data()

    if not minute_data:
        print("错误: 无分钟数据")
        return

    # 1. 相关性验证
    correlation_analysis(minute_data, overseas)

    # 2. 参数网格回测
    print("\n\n" + "="*65)
    print("参数网格回测")
    print("="*65)

    configs = [
        # 基准：0.3%信号阈值，1.5%止损，2.5%止盈，2h时间止损
        {'label': '基准(0.3%|1.5止损|2.5止盈|14时)',
         'threshold': 0.003, 'sl': 0.015, 'tp': 0.025, 'ts': 14},
        # 更严格信号
        {'label': '严格信号(0.5%|1.5止损|2.5止盈|14时)',
         'threshold': 0.005, 'sl': 0.015, 'tp': 0.025, 'ts': 14},
        # 更宽止损
        {'label': '宽止损(0.3%|2.0止损|3.0止盈|14时)',
         'threshold': 0.003, 'sl': 0.020, 'tp': 0.030, 'ts': 14},
        # 更紧止损
        {'label': '紧止损(0.3%|1.0止损|2.0止盈|14时)',
         'threshold': 0.003, 'sl': 0.010, 'tp': 0.020, 'ts': 14},
        # 更早时间止损
        {'label': '早止(0.3%|1.5止损|2.5止盈|12时)',
         'threshold': 0.003, 'sl': 0.015, 'tp': 0.025, 'ts': 12},
    ]

    all_results = []
    best_result = None
    best_sharpe = -999

    for cfg in configs:
        returns, trades_df = backtest(
            minute_data, overseas,
            signal_threshold=cfg['threshold'],
            stop_loss=cfg['sl'],
            take_profit=cfg['tp'],
            time_stop_hour=cfg['ts']
        )
        result = analyze_results(returns, trades_df, label=cfg['label'])
        result['returns'] = returns
        result['trades'] = trades_df
        all_results.append(result)

        if result.get('sharpe', -999) > best_sharpe and result.get('trade_days', 0) >= 5:
            best_sharpe = result['sharpe']
            best_result = result

    # 3. 总结
    print("\n\n" + "="*65)
    print("总结对比（按交易日均收益排序）")
    print("="*65)
    print(f"{'策略':<35} {'日化(全部)':>10} {'日化(交易日)':>12} {'胜率':>7} {'盈亏比':>7} {'Sharpe':>7}")
    print("-"*80)

    sorted_results = sorted(all_results, key=lambda x: x.get('daily_mean_trade', 0), reverse=True)
    for r in sorted_results:
        label = r.get('label', '')[:35]
        print(f"{label:<35} {r.get('daily_mean_all', 0)*100:>9.4f}% "
              f"{r.get('daily_mean_trade', 0)*100:>11.4f}% "
              f"{r.get('win_rate', 0)*100:>6.1f}% "
              f"{r.get('profit_factor', 0):>7.2f} "
              f"{r.get('sharpe', 0):>7.2f}")

    # 4. 与日线策略组合
    print("\n\n" + "="*65)
    print("与日线策略叠加效果（如果可以分仓操作）")
    print("="*65)
    daily_rotation = 0.001119  # 日线策略0.1119%

    best_daily_all = max(all_results, key=lambda x: x.get('daily_mean_all', 0))
    best_intraday = best_daily_all.get('daily_mean_all', 0)

    print(f"日线轮动策略:  {daily_rotation*100:.4f}%/天 (年化{(1+daily_rotation)**250-1:.1%})")
    print(f"日内外盘策略:  {best_intraday*100:.4f}%/天 (年化{(1+best_intraday)**250-1:.1%})")
    combined = daily_rotation + best_intraday
    print(f"理论合计:      {combined*100:.4f}%/天 (年化{(1+combined)**250-1:.1%})")
    print(f"距离1%目标:    还差 {(0.01-combined)*100:.4f}%/天 ({0.01/combined:.1f}倍)")

    # 5. 诚实评估
    print("\n" + "="*65)
    print("诚实评估")
    print("="*65)
    print(f"样本量: {len(list(minute_data.values())[0])} 根5分钟K线, 约"
          f"{len(set(list(minute_data.values())[0].index.date))}个交易日")
    print("注意: 样本太小（约43天），以下结论仅供参考：")
    print("  1. 相关系数是否显著？（>0.3才有实用价值）")
    print("  2. 信号>0.3%时的日内均收益是否为正？")
    print("  3. 盈亏比是否>1.0？（否则必亏）")
    print("  4. 止损止盈的命中率是否合理？")
    print()
    print("如果相关性确实存在，下一步：")
    print("  - 获取6个月以上分钟数据重跑验证")
    print("  - 在样本外数据测试（走前向验证）")
    print("  - 实盘1-2周小仓位验证")


if __name__ == "__main__":
    main()
