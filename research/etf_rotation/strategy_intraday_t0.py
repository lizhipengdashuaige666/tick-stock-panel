#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""日内T+0动量策略

核心逻辑：
1. 开盘后30分钟，计算T+0品种的涨跌幅
2. 买入涨幅最大的1-2只
3. 持有到收盘前平仓
4. 每天重复

预期：捕捉日内动量，提升日化收益
"""
import glob
import json
import os
import numpy as np
import pandas as pd

BASE = os.path.dirname(os.path.abspath(__file__))
DATA_MIN = os.path.join(BASE, "data_minute")
OUT = os.path.join(BASE, "out")

COST = 0.00005  # 万0.5


def load_minute_data():
    """加载所有T+0品种的分钟数据"""
    files = glob.glob(os.path.join(DATA_MIN, "*_5m_hist.csv"))

    data = {}
    for f in files:
        code = os.path.basename(f).replace('_5m_hist.csv', '')
        df = pd.read_csv(f, parse_dates=['time'])
        df = df.set_index('time').sort_index()
        data[code] = df

    return data


def identify_trading_sessions(df):
    """识别每个交易日的开盘、收盘时间"""
    df['date'] = df.index.date
    sessions = []

    for date in df['date'].unique():
        day_data = df[df['date'] == date]
        if len(day_data) < 20:  # 至少需要20根K线（5分钟*20=100分钟）
            continue

        # 开盘时间（通常9:30-9:35之间）
        open_time = day_data.index[0]

        # 收盘时间（通常14:55-15:00之间）
        close_time = day_data.index[-1]

        sessions.append({
            'date': date,
            'open': open_time,
            'close': close_time,
            'bars': len(day_data)
        })

    return pd.DataFrame(sessions)


def calculate_intraday_momentum(data, session, lookback_minutes=30):
    """计算开盘后N分钟的涨跌幅"""
    lookback_bars = lookback_minutes // 5  # 5分钟K线

    momentum = {}
    for code, df in data.items():
        # 获取当天数据
        day_data = df[df.index.date == session['date']]
        if len(day_data) < lookback_bars:
            continue

        # 开盘价（第一根K线的开盘价）
        open_price = day_data.iloc[0]['open']

        # N分钟后的价格（第N根K线的收盘价）
        current_price = day_data.iloc[min(lookback_bars-1, len(day_data)-1)]['close']

        # 涨跌幅
        momentum[code] = (current_price - open_price) / open_price

    return momentum


def intraday_momentum_strategy(data, sessions, top_k=1, entry_minutes=30, cost=COST):
    """日内动量策略

    Args:
        data: 分钟数据字典
        sessions: 交易时段信息
        top_k: 持仓数量
        entry_minutes: 开盘后多少分钟买入
        cost: 单边成本

    Returns:
        每日收益序列
    """
    daily_returns = []
    trades = []

    for _, session in sessions.iterrows():
        date = session['date']

        # 计算开盘后动量
        momentum = calculate_intraday_momentum(data, session, entry_minutes)

        if len(momentum) < top_k:
            daily_returns.append(0.0)
            continue

        # 选择涨幅最大的top_k只
        top_codes = sorted(momentum.items(), key=lambda x: x[1], reverse=True)[:top_k]

        # 计算收益（从买入到收盘）
        day_return = 0.0
        for code, entry_momentum in top_codes:
            df = data[code]
            day_data = df[df.index.date == date]

            if len(day_data) < entry_minutes // 5 + 1:
                continue

            # 买入价（开盘后N分钟的价格）
            entry_idx = min(entry_minutes // 5 - 1, len(day_data) - 1)
            entry_price = day_data.iloc[entry_idx]['close']

            # 卖出价（收盘前5分钟，避免尾盘波动）
            exit_idx = max(len(day_data) - 2, entry_idx + 1)
            exit_price = day_data.iloc[exit_idx]['close']

            # 单只收益
            ret = (exit_price - entry_price) / entry_price - 2 * cost  # 买入+卖出
            day_return += ret / top_k  # 等权

            trades.append({
                'date': date,
                'code': code,
                'entry_price': entry_price,
                'exit_price': exit_price,
                'return': ret,
                'entry_momentum': entry_momentum
            })

        daily_returns.append(day_return)

    return pd.Series(daily_returns, index=[s['date'] for _, s in sessions.iterrows()]), pd.DataFrame(trades)


def metrics(returns):
    """计算策略指标"""
    nav = (1 + returns).cumprod()
    days = len(returns)
    ann = nav.iloc[-1] ** (250 / days) - 1 if days > 0 else 0
    vol = returns.std() * np.sqrt(250)
    dd = (nav / nav.cummax() - 1).min()

    return {
        'days': days,
        'annualized': ann,
        'sharpe': ann / vol if vol > 0 else 0,
        'max_drawdown': dd,
        'total_return': nav.iloc[-1] - 1,
        'daily_mean': returns.mean(),
        'win_rate': (returns > 0).mean()
    }


def main():
    print("=" * 70)
    print("日内T+0动量策略回测")
    print("=" * 70)

    # 加载数据
    print("加载分钟数据...")
    data = load_minute_data()
    print(f"已加载 {len(data)} 只T+0品种")

    # 识别交易时段
    all_sessions = []
    for code, df in data.items():
        sessions = identify_trading_sessions(df)
        all_sessions.append(sessions)

    # 合并所有交易日（去重）
    all_dates = pd.concat(all_sessions)['date'].unique()
    all_dates = sorted(all_dates)
    print(f"识别到 {len(all_dates)} 个交易日")
    print(f"时间范围: {all_dates[0]} 至 {all_dates[-1]}")
    print()

    # 重建sessions（以第一只ETF为准）
    reference_code = list(data.keys())[0]
    sessions = identify_trading_sessions(data[reference_code])

    # 测试多种配置
    configs = [
        {'name': '开盘30分钟-Top1', 'top_k': 1, 'entry_minutes': 30},
        {'name': '开盘15分钟-Top1', 'top_k': 1, 'entry_minutes': 15},
        {'name': '开盘30分钟-Top2', 'top_k': 2, 'entry_minutes': 30},
        {'name': '开盘60分钟-Top1', 'top_k': 1, 'entry_minutes': 60},
    ]

    results = {}

    for config in configs:
        print(f"测试: {config['name']}...")
        returns, trades = intraday_momentum_strategy(
            data, sessions,
            top_k=config['top_k'],
            entry_minutes=config['entry_minutes']
        )

        m = metrics(returns)

        # 转换date为字符串
        returns_dict = {str(k): v for k, v in returns.to_dict().items()}
        trades_records = trades.head(10).to_dict('records')
        for rec in trades_records:
            if 'date' in rec:
                rec['date'] = str(rec['date'])

        results[config['name']] = {
            'config': config,
            'metrics': m,
            'returns': returns_dict,
            'sample_trades': trades_records
        }

        print(f"  日均: {m['daily_mean']*100:.4f}%  年化: {m['annualized']*100:.2f}%  Sharpe: {m['sharpe']:.2f}")
        print(f"  胜率: {m['win_rate']*100:.1f}%  回撤: {m['max_drawdown']*100:.2f}%")
        print()

    # 保存结果
    with open(os.path.join(OUT, "intraday_t0_report.json"), "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

    # 输出总结
    print("=" * 70)
    print("策略对比（按日均收益排序）")
    print("=" * 70)

    sorted_results = sorted(results.items(), key=lambda x: x[1]['metrics']['daily_mean'], reverse=True)

    for name, result in sorted_results:
        m = result['metrics']
        print(f"{name:20s}: 日化{m['daily_mean']*100:.4f}%  年化{m['annualized']*100:6.2f}%  Sharpe{m['sharpe']:5.2f}")

    best_name, best = sorted_results[0]
    best_m = best['metrics']

    print()
    print("=" * 70)
    print("与日线策略组合")
    print("=" * 70)
    print(f"日线策略（隔夜持仓）: 0.1119%日化")
    print(f"日内T+0策略（最优）:  {best_m['daily_mean']*100:.4f}%日化")
    print(f"理论组合收益:         {(0.1119 + best_m['daily_mean']*100):.4f}%日化")
    print(f"相当于年化:           {((1 + 0.001119 + best_m['daily_mean'])**250 - 1)*100:.2f}%")
    print()
    print(f"距离1%日化目标:       {1.0 / (0.1119 + best_m['daily_mean']*100):.1f}倍")
    print()
    print(f"已保存: {os.path.join(OUT, 'intraday_t0_report.json')}")


if __name__ == "__main__":
    main()
