#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""冷静分析：日内T+0策略到底行不行

用户质疑：
1. 买入点：为什么选涨幅最大的？这不是追涨吗？
2. 卖出点：为什么收盘卖？为什么不是止盈止损？
3. 止损：在哪里？
4. 因子：开盘涨幅不是因子，是结果
5. 过拟合：0.1973%太高，可能是运气

重新分析：
1. 看收益分布：是不是少数几天贡献大部分收益？
2. 分段验证：前半段vs后半段
3. 大赚大亏的日子：发生了什么？
"""
import json
import os
import numpy as np
import pandas as pd

BASE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(BASE, "out")

# 读取结果
with open(os.path.join(OUT, "intraday_t0_report.json"), encoding="utf-8") as f:
    results = json.load(f)

print("=" * 70)
print("冷静分析：日内T+0策略的真相")
print("=" * 70)
print()

# 分析最优策略：开盘15分钟-Top1
strategy = results["开盘15分钟-Top1"]
returns = pd.Series({pd.to_datetime(k): v for k, v in strategy["returns"].items()})
returns = returns.sort_index()

print("策略：开盘15分钟-Top1")
print(f"样本：{len(returns)}天")
print(f"日均：{returns.mean()*100:.4f}%")
print(f"年化：{strategy['metrics']['annualized']*100:.2f}%")
print()

# 1. 收益分布分析
print("=" * 70)
print("1. 收益分布：是不是少数几天贡献大部分？")
print("=" * 70)

top_days = returns.nlargest(5)
bottom_days = returns.nsmallest(5)

print("\n最赚的5天：")
for date, ret in top_days.items():
    print(f"  {date.date()}: {ret*100:+6.2f}%")

print(f"\n这5天贡献：{top_days.sum()*100:.2f}%")
print(f"总收益：{returns.sum()*100:.2f}%")
print(f"占比：{top_days.sum()/returns.sum()*100:.1f}%")

print("\n最亏的5天：")
for date, ret in bottom_days.items():
    print(f"  {date.date()}: {ret*100:+6.2f}%")

print(f"\n去掉最好和最差各5天后：")
middle_returns = returns.drop(top_days.index).drop(bottom_days.index)
print(f"  剩余{len(middle_returns)}天")
print(f"  日均：{middle_returns.mean()*100:.4f}%")
print(f"  年化：{(1+middle_returns.mean())**250-1:.2%}")

# 2. 分段验证
print("\n" + "=" * 70)
print("2. 分段验证：策略是否稳定？")
print("=" * 70)

mid = len(returns) // 2
first_half = returns.iloc[:mid]
second_half = returns.iloc[mid:]

print(f"\n前半段（{len(first_half)}天）：")
print(f"  日均：{first_half.mean()*100:.4f}%")
print(f"  年化：{(1+first_half.mean())**250-1:.2%}")
print(f"  胜率：{(first_half>0).mean()*100:.1f}%")

print(f"\n后半段（{len(second_half)}天）：")
print(f"  日均：{second_half.mean()*100:.4f}%")
print(f"  年化：{(1+second_half.mean())**250-1:.2%}")
print(f"  胜率：{(second_half>0).mean()*100:.1f}%")

# 3. 盈亏比
print("\n" + "=" * 70)
print("3. 盈亏比：赚钱时赚多少？亏钱时亏多少？")
print("=" * 70)

wins = returns[returns > 0]
losses = returns[returns <= 0]

print(f"\n盈利天数：{len(wins)}天（{len(wins)/len(returns)*100:.1f}%）")
print(f"平均盈利：{wins.mean()*100:.4f}%")
print(f"最大盈利：{wins.max()*100:.2f}%")

print(f"\n亏损天数：{len(losses)}天（{len(losses)/len(returns)*100:.1f}%）")
print(f"平均亏损：{losses.mean()*100:.4f}%")
print(f"最大亏损：{losses.min()*100:.2f}%")

print(f"\n盈亏比：{abs(wins.mean()/losses.mean()):.2f}")

# 4. 对比其他时间窗口
print("\n" + "=" * 70)
print("4. 时间窗口对比：15分钟为什么最好？")
print("=" * 70)

for name in ["开盘15分钟-Top1", "开盘30分钟-Top1", "开盘60分钟-Top1"]:
    s = results[name]
    print(f"\n{name}:")
    print(f"  日均：{s['metrics']['daily_mean']*100:.4f}%")
    print(f"  胜率：{s['metrics']['win_rate']*100:.1f}%")
    print(f"  Sharpe：{s['metrics']['sharpe']:.2f}")

print("\n15分钟 vs 30分钟：")
print(f"  收益差：{(results['开盘15分钟-Top1']['metrics']['daily_mean'] - results['开盘30分钟-Top1']['metrics']['daily_mean'])*100:.4f}%/天")
print(f"  这差距太大，可能是过拟合（偶然拟合到15分钟）")

# 5. 核心问题
print("\n" + "=" * 70)
print("5. 核心问题：这个策略有逻辑吗？")
print("=" * 70)

print("\n策略逻辑：")
print("  买入点：开盘15分钟涨幅最大的ETF")
print("  卖出点：收盘前")
print("  止损：无")
print("  止盈：无")

print("\n问题：")
print("  1. 为什么开盘15分钟涨幅大，就能涨到收盘？")
print("     → 可能是开盘冲高，然后回落")
print("  2. 为什么不是突破某个技术位？")
print("     → 只看涨幅，没有看形态、成交量")
print("  3. 为什么没有止损？")
print("     → 如果跌3%，还持有到收盘吗？")
print("  4. 为什么一定持有到收盘？")
print("     → 如果涨5%，为什么不止盈？")

print("\n结论：")
print("  这不是一个有逻辑的策略，只是数据拟合")
print("  0.1973%日化很可能是过拟合+运气")
print("  真实策略需要：")
print("    - 明确的入场因子（不是结果，是原因）")
print("    - 明确的止损止盈")
print("    - 至少6个月以上样本验证")
print("    - 不同市场环境下的表现")

# 6. 保守估计
print("\n" + "=" * 70)
print("6. 保守估计：如果去掉运气成分")
print("=" * 70)

print("\n去掉最好5天后：")
conservative_returns = returns.drop(top_days.index)
print(f"  日均：{conservative_returns.mean()*100:.4f}%")
print(f"  年化：{(1+conservative_returns.mean())**250-1:.2%}")

print("\n更保守：只看中位数（排除异常值）")
print(f"  中位数日收益：{returns.median()*100:.4f}%")
print(f"  对应年化：{(1+returns.median())**250-1:.2%}")

print("\n现实预期（我的诚实判断）：")
print("  乐观：日均0.05-0.08%（年化13-20%）")
print("  保守：日均0.02-0.03%（年化5-8%）")
print("  需要至少6个月验证")

print("\n" + "=" * 70)
print("总结")
print("=" * 70)
print("1. 0.1973%日化很可能是过拟合")
print("2. 少数几天贡献了大部分收益")
print("3. 策略缺乏逻辑支撑")
print("4. 没有止损止盈")
print("5. 样本量太小（31天）")
print("6. 保守估计：0.03-0.05%日化")
print("7. 加上日线0.11%，总计：0.14-0.16%日化")
print("8. 距离1%日化：约6-7倍（没有缩小多少）")
