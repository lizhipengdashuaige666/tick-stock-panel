#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""挖掘真正有逻辑的日内因子

不是追涨，而是：
1. 外盘隔夜涨跌（跨境ETF的核心驱动）
2. 开盘跳空幅度（反映隔夜信息）
3. 开盘成交量（反映市场热度）
4. 技术形态（突破/支撑）
"""
import requests
import json
import pandas as pd
from datetime import datetime, timedelta

# 获取美股、港股昨夜行情的免费接口

def fetch_us_market_overnight():
    """获取美股三大指数昨夜表现

    纳指、标普500、道琼斯
    """
    # 新浪财经 - 美股指数
    indices = {
        'IXIC': '纳斯达克',  # 纳指
        'INX': '标普500',
        'DJI': '道琼斯'
    }

    results = {}
    for code, name in indices.items():
        try:
            url = f"https://hq.sinajs.cn/list=gb_{code.lower()}"
            resp = requests.get(url, timeout=5)
            resp.encoding = 'gbk'

            # 解析：var hq_str_gb_ixic="纳斯达克综合指数,19480.91,19480.08,-0.83,-0.00%,..."
            if 'hq_str' in resp.text:
                data = resp.text.split('"')[1].split(',')
                current = float(data[1])
                prev_close = float(data[2])
                change = (current - prev_close) / prev_close

                results[name] = {
                    'current': current,
                    'prev_close': prev_close,
                    'change_pct': change
                }
                print(f"{name}: {change*100:+.2f}%")
        except Exception as e:
            print(f"获取{name}失败: {e}")

    return results


def fetch_hk_market_overnight():
    """获取港股恒生指数昨夜表现"""
    try:
        # 新浪财经 - 恒生指数
        url = "https://hq.sinajs.cn/list=hf_HSI"
        resp = requests.get(url, timeout=5)
        resp.encoding = 'gbk'

        if 'hq_str' in resp.text:
            data = resp.text.split('"')[1].split(',')
            current = float(data[2])
            prev_close = float(data[3])
            change = (current - prev_close) / prev_close

            print(f"恒生指数: {change*100:+.2f}%")
            return {
                '恒生指数': {
                    'current': current,
                    'prev_close': prev_close,
                    'change_pct': change
                }
            }
    except Exception as e:
        print(f"获取恒生指数失败: {e}")

    return {}


def map_etf_to_overseas_index():
    """映射ETF到外盘指数

    这是关键：每个跨境ETF跟踪哪个外盘指数
    """
    mapping = {
        'sh513100': {'name': '纳指ETF', 'index': '纳斯达克', 'correlation': 0.95},
        'sh513500': {'name': '标普500ETF', 'index': '标普500', 'correlation': 0.95},
        'sh513050': {'name': '中概互联', 'index': '纳斯达克', 'correlation': 0.80},
        'sh513180': {'name': '恒生科技', 'index': '恒生指数', 'correlation': 0.85},
        'sh513130': {'name': '恒生科技', 'index': '恒生指数', 'correlation': 0.85},
        'sh513520': {'name': '日经ETF', 'index': '日经225', 'correlation': 0.90},
        'sh513030': {'name': '德国ETF', 'index': 'DAX', 'correlation': 0.90},
    }
    return mapping


def calculate_expected_open_direction():
    """计算今日开盘预期方向

    基于外盘隔夜表现，预测ETF开盘方向
    """
    us_market = fetch_us_market_overnight()
    hk_market = fetch_hk_market_overnight()
    all_indices = {**us_market, **hk_market}

    etf_mapping = map_etf_to_overseas_index()

    print("\n" + "=" * 60)
    print("ETF开盘预期（基于外盘隔夜）")
    print("=" * 60)

    predictions = []
    for etf_code, info in etf_mapping.items():
        index_name = info['index']
        if index_name in all_indices:
            index_change = all_indices[index_name]['change_pct']
            expected_change = index_change * info['correlation']

            predictions.append({
                'etf_code': etf_code,
                'etf_name': info['name'],
                'index': index_name,
                'index_change': index_change,
                'expected_etf_change': expected_change,
                'correlation': info['correlation']
            })

            print(f"{info['name']:12s} → {index_name} {index_change*100:+6.2f}% "
                  f"→ 预期 {expected_change*100:+6.2f}%")

    # 排序：预期涨幅最大的
    predictions.sort(key=lambda x: x['expected_etf_change'], reverse=True)

    print("\n推荐买入（预期涨幅最大）：")
    if predictions:
        top = predictions[0]
        print(f"  {top['etf_name']} ({top['etf_code']})")
        print(f"  理由：{top['index']} 昨夜 {top['index_change']*100:+.2f}%")
        print(f"  预期开盘：{top['expected_etf_change']*100:+.2f}%")

    return predictions


def design_intraday_strategy_v2():
    """设计基于外盘的日内策略V2

    逻辑：
    1. 买入点：外盘昨夜涨幅最大对应的ETF
    2. 买入时机：开盘后5-10分钟（确认方向）
    3. 止损：开盘价-1.5%
    4. 止盈：+2.5%或收盘前
    5. 时间止损：持有2小时不涨，平仓
    """
    print("\n" + "=" * 60)
    print("日内策略V2设计（基于外盘因子）")
    print("=" * 60)

    strategy = {
        "name": "外盘驱动日内策略",
        "entry": {
            "factor": "外盘隔夜涨跌幅",
            "selection": "选择外盘涨幅最大对应的ETF",
            "timing": "开盘后5-10分钟，确认跳空方向",
            "size": "95%仓位"
        },
        "exit": {
            "stop_loss": "开盘价-1.5%",
            "take_profit": "+2.5%或收盘前14:55",
            "time_stop": "持有2小时不涨则平仓"
        },
        "risk_control": {
            "max_loss_per_day": "-3%",
            "consecutive_loss_limit": "连续3次止损后停止当日交易"
        },
        "logic": [
            "跨境ETF开盘方向强烈依赖外盘昨夜走势",
            "外盘大涨 → ETF开盘跳空高开 → 日内延续趋势",
            "不是追涨，而是跟随外盘趋势",
            "有明确的止损止盈，控制风险"
        ]
    }

    for key, value in strategy.items():
        print(f"\n{key}:")
        if isinstance(value, dict):
            for k, v in value.items():
                print(f"  {k}: {v}")
        elif isinstance(value, list):
            for item in value:
                print(f"  - {item}")
        else:
            print(f"  {value}")

    return strategy


if __name__ == "__main__":
    print("=" * 60)
    print("日内因子挖掘：外盘隔夜数据")
    print("=" * 60)
    print()

    # 获取实时外盘数据
    predictions = calculate_expected_open_direction()

    # 设计策略
    strategy = design_intraday_strategy_v2()

    # 保存结果
    result = {
        'timestamp': datetime.now().isoformat(),
        'predictions': predictions,
        'strategy': strategy
    }

    with open('intraday_factor_overseas.json', 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    print("\n" + "=" * 60)
    print("下一步：")
    print("1. 获取历史外盘数据，回测这个逻辑")
    print("2. 验证外盘涨幅 → ETF日内表现的相关性")
    print("3. 优化参数（止损止盈点位）")
    print("4. 实盘验证1周")
