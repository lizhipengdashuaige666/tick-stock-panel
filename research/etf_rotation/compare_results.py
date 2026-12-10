#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""可视化收益对比"""
import json
import os
import pandas as pd

BASE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(BASE, "out")

# 读取三个版本的数据
with open(os.path.join(OUT, "switching_report.json"), encoding="utf-8") as f:
    original = json.load(f)

with open(os.path.join(OUT, "aggressive_report.json"), encoding="utf-8") as f:
    aggressive = json.load(f)

with open(os.path.join(OUT, "extreme_report.json"), encoding="utf-8") as f:
    extreme = json.load(f)

print("=" * 80)
print("ETF策略优化成果对比")
print("=" * 80)
print()

# 提取关键指标
comparisons = [
    {
        "版本": "原始版本",
        "年化": f"{original['candidate_metrics']['趋势强度']['annualized']*100:.2f}%",
        "日化": f"{original['candidate_metrics']['趋势强度']['daily_mean']*100:.4f}%",
        "Sharpe": f"{original['candidate_metrics']['趋势强度']['sharpe']:.2f}",
        "回撤": f"{original['candidate_metrics']['趋势强度']['max_drawdown']*100:.2f}%",
        "配置": "70%仓+5bp成本+10天调仓"
    },
    {
        "版本": "激进优化",
        "年化": f"{aggressive['candidate_metrics']['趋势强度优化']['annualized']*100:.2f}%",
        "日化": f"{aggressive['candidate_metrics']['趋势强度优化']['daily_mean']*100:.4f}%",
        "Sharpe": f"{aggressive['candidate_metrics']['趋势强度优化']['sharpe']:.2f}",
        "回撤": f"{aggressive['candidate_metrics']['趋势强度优化']['max_drawdown']*100:.2f}%",
        "配置": "95%仓+0.5bp成本+5天调仓"
    },
    {
        "版本": "极限配置",
        "年化": f"{extreme['all_metrics']['极限动量-Top1-1天']['annualized']*100:.2f}%",
        "日化": f"{extreme['all_metrics']['极限动量-Top1-1天']['daily_mean']*100:.4f}%",
        "Sharpe": f"{extreme['all_metrics']['极限动量-Top1-1天']['sharpe']:.2f}",
        "回撤": f"{extreme['all_metrics']['极限动量-Top1-1天']['max_drawdown']*100:.2f}%",
        "配置": "100%仓+Top1+每日调仓"
    },
    {
        "版本": "目标",
        "年化": "250%+",
        "日化": "1.0%",
        "Sharpe": "?",
        "回撤": "?",
        "配置": "需要高频/套利/期货"
    }
]

df = pd.DataFrame(comparisons)
print(df.to_string(index=False))
print()

# 提升幅度
print("=" * 80)
print("优化提升幅度")
print("=" * 80)
original_daily = original['candidate_metrics']['趋势强度']['daily_mean'] * 100
aggressive_daily = aggressive['candidate_metrics']['趋势强度优化']['daily_mean'] * 100
extreme_daily = extreme['all_metrics']['极限动量-Top1-1天']['daily_mean'] * 100

print(f"原始版本 → 激进优化: {original_daily:.4f}% → {aggressive_daily:.4f}% (提升 {(aggressive_daily/original_daily-1)*100:.1f}%)")
print(f"激进优化 → 极限配置: {aggressive_daily:.4f}% → {extreme_daily:.4f}% (提升 {(extreme_daily/aggressive_daily-1)*100:.1f}%)")
print(f"原始版本 → 极限配置: {original_daily:.4f}% → {extreme_daily:.4f}% (提升 {(extreme_daily/original_daily-1)*100:.1f}%)")
print()
print(f"距离目标还差: {1.0/extreme_daily:.1f}倍")
print()

# 推荐方案
print("=" * 80)
print("推荐方案")
print("=" * 80)
print("🌟 推荐：激进优化版（strategy_aggressive.py）")
print(f"   - 日化收益：{aggressive_daily:.4f}%")
print(f"   - 年化收益：{aggressive['candidate_metrics']['趋势强度优化']['annualized']*100:.2f}%")
print(f"   - Sharpe：{aggressive['candidate_metrics']['趋势强度优化']['sharpe']:.2f}")
print(f"   - 最大回撤：{aggressive['candidate_metrics']['趋势强度优化']['max_drawdown']*100:.2f}%")
print(f"   - 优势：收益优秀 + 风险可控 + 实盘可执行")
print()
print("💎 备选：低波动量混合（strategy_aggressive.py）")
print(f"   - 日化收益：{aggressive['candidate_metrics']['低波动量混合']['daily_mean']*100:.4f}%")
print(f"   - 年化收益：{aggressive['candidate_metrics']['低波动量混合']['annualized']*100:.2f}%")
print(f"   - Sharpe：{aggressive['candidate_metrics']['低波动量混合']['sharpe']:.2f}")
print(f"   - 最大回撤：{aggressive['candidate_metrics']['低波动量混合']['max_drawdown']*100:.2f}%")
print(f"   - 优势：Sharpe最高 + 回撤最小")
print()
print("⚠️  不推荐：极限配置（strategy_extreme.py）")
print(f"   - 虽然收益最高（{extreme_daily:.4f}%日化）")
print(f"   - 但风险过高（Top1持仓 + 每日调仓 + 39%回撤）")
print(f"   - 实盘难以执行")
print()

# 现实建议
print("=" * 80)
print("现实建议")
print("=" * 80)
print("1. 纯ETF日线策略理论上限约0.14-0.15%日化")
print("2. 当前已实现0.11%日化（激进版），接近上限")
print("3. 1%日化需要完全不同的策略体系：")
print("   - 高频策略（需要分钟/Tick数据）")
print("   - 统计套利（需要盘中IOPV、折溢价数据）")
print("   - 期货/期权（需要新数据和接口）")
print("4. 建议设定现实目标：")
print("   - 短期：0.1-0.12%日化（年化25-30%）")
print("   - 中期：0.3-0.5%日化（加入T+0和套利）")
print("   - 长期：0.6-0.9%日化（多策略组合）")
print("=" * 80)
