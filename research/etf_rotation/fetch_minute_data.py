#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""获取ETF分钟线数据

免费数据源：
1. 腾讯财经 - 分钟线
2. 新浪财经 - 分钟线
3. 东方财富 - 分钟线
"""
import json
import os
import time
import requests
import pandas as pd
from datetime import datetime, timedelta

BASE = os.path.dirname(os.path.abspath(__file__))
DATA_MIN = os.path.join(BASE, "data_minute")
os.makedirs(DATA_MIN, exist_ok=True)

# 读取universe
uni_path = os.path.join(BASE, "universe.json")
universe = json.load(open(uni_path, encoding="utf-8"))

# 腾讯分钟线接口（1分钟K线）
# http://ifzq.gtimg.cn/appstock/app/kline/mkline?param=CODE,m1,DATE,240
# CODE: sh000001, sz159915等
# m1: 1分钟, m5: 5分钟, m15: 15分钟, m30: 30分钟
# DATE: 2024-12-10
# 240: 获取240根（一天4小时=240分钟）

def fetch_tencent_minute(code, date_str, period='m1'):
    """获取腾讯分钟线

    Args:
        code: sh510300, sz159915等
        date_str: '2024-12-10'
        period: m1, m5, m15, m30

    Returns:
        DataFrame with columns: time, open, close, high, low, volume
    """
    url = f"http://ifzq.gtimg.cn/appstock/app/kline/mkline?param={code},{period},{date_str},240"

    try:
        resp = requests.get(url, timeout=10)
        resp.encoding = 'utf-8'
        data = resp.json()

        if 'data' not in data or code not in data['data']:
            return None

        bars = data['data'][code].get(period, [])
        if not bars:
            return None

        # bars格式: [时间, 开, 收, 高, 低, 成交量, ...]
        df = pd.DataFrame(bars, columns=['time', 'open', 'close', 'high', 'low', 'volume'] + ['_'] * (len(bars[0]) - 6))
        df = df[['time', 'open', 'close', 'high', 'low', 'volume']]

        # 转换数据类型
        df['open'] = df['open'].astype(float)
        df['close'] = df['close'].astype(float)
        df['high'] = df['high'].astype(float)
        df['low'] = df['low'].astype(float)
        df['volume'] = df['volume'].astype(float)

        return df

    except Exception as e:
        print(f"  获取{code} {date_str}失败: {e}")
        return None


def fetch_sina_minute(code):
    """新浪实时分时数据（今日）

    http://money.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketData.getKLineData?symbol=CODE&scale=5&datalen=240
    scale: 5=5分钟, 15=15分钟, 30=30分钟, 60=60分钟
    datalen: 获取数量
    """
    # 转换代码格式：sh510300 -> sh510300
    sina_code = code
    if code.startswith('sh') or code.startswith('sz'):
        sina_code = code

    url = f"http://money.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketData.getKLineData?symbol={sina_code}&scale=5&datalen=240"

    try:
        resp = requests.get(url, timeout=10)
        data = resp.json()

        if not data:
            return None

        df = pd.DataFrame(data)
        df = df.rename(columns={
            'day': 'time',
            'open': 'open',
            'high': 'high',
            'low': 'low',
            'close': 'close',
            'volume': 'volume'
        })

        df['open'] = df['open'].astype(float)
        df['close'] = df['close'].astype(float)
        df['high'] = df['high'].astype(float)
        df['low'] = df['low'].astype(float)
        df['volume'] = df['volume'].astype(float)

        return df[['time', 'open', 'close', 'high', 'low', 'volume']]

    except Exception as e:
        print(f"  新浪获取{code}失败: {e}")
        return None


def fetch_eastmoney_minute(code):
    """东方财富分钟线

    http://push2his.eastmoney.com/api/qt/stock/kline/get?
    secid=1.000001&fields1=f1,f2,f3,f4,f5,f6&fields2=f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61
    &klt=1&fqt=1&end=20500101&lmt=240

    secid: 1.000001 (1=沪市, 0=深市)
    klt: 1=1分钟, 5=5分钟, 15=15分钟, 30=30分钟, 60=60分钟
    fqt: 1=前复权
    lmt: 数量限制
    """
    # 转换代码
    market = '1' if code.startswith('sh') else '0'
    code_num = code[2:]
    secid = f"{market}.{code_num}"

    url = "http://push2his.eastmoney.com/api/qt/stock/kline/get"
    params = {
        'secid': secid,
        'fields1': 'f1,f2,f3,f4,f5,f6',
        'fields2': 'f51,f52,f53,f54,f55,f56,f57,f58',
        'klt': '5',  # 5分钟
        'fqt': '1',  # 前复权
        'end': '20500101',
        'lmt': '240'  # 获取240根（一天48根5分钟K线）
    }

    try:
        resp = requests.get(url, params=params, timeout=10)
        data = resp.json()

        if data['data'] is None or 'klines' not in data['data']:
            return None

        klines = data['data']['klines']
        rows = []
        for line in klines:
            parts = line.split(',')
            if len(parts) >= 6:
                rows.append({
                    'time': parts[0],
                    'open': float(parts[1]),
                    'close': float(parts[2]),
                    'high': float(parts[3]),
                    'low': float(parts[4]),
                    'volume': float(parts[5])
                })

        if not rows:
            return None

        df = pd.DataFrame(rows)
        return df[['time', 'open', 'close', 'high', 'low', 'volume']]

    except Exception as e:
        print(f"  东财获取{code}失败: {e}")
        return None


def main():
    print("=" * 70)
    print("获取ETF分钟线数据")
    print("=" * 70)

    # 测试最近5个交易日
    end_date = datetime.now()
    dates = []
    for i in range(30):  # 往前推30天，筛选出5个交易日
        d = end_date - timedelta(days=i)
        if d.weekday() < 5:  # 周一到周五
            dates.append(d.strftime('%Y-%m-%d'))
        if len(dates) >= 5:
            break

    print(f"测试日期：{dates}")
    print()

    # 测试几个代表性ETF
    test_codes = [
        'sh510300',  # 沪深300ETF
        'sz159915',  # 创业板ETF
        'sh513050',  # 中概互联（T+0）
        'sh513100',  # 纳指ETF（T+0）
    ]

    success_count = 0

    for code in test_codes:
        name = next((u['name'] for u in universe if u['code'] == code), code)
        print(f"测试 {code} ({name}):")

        # 尝试三种数据源
        df = None

        # 1. 腾讯（最近一天）
        print(f"  尝试腾讯接口...")
        df_tencent = fetch_tencent_minute(code, dates[0], 'm5')
        if df_tencent is not None and len(df_tencent) > 0:
            print(f"    [OK] 成功获取 {len(df_tencent)} 根5分钟K线")
            df = df_tencent

        # 2. 新浪
        if df is None:
            print(f"  尝试新浪接口...")
            df_sina = fetch_sina_minute(code)
            if df_sina is not None and len(df_sina) > 0:
                print(f"    [OK] 成功获取 {len(df_sina)} 根5分钟K线")
                df = df_sina

        # 3. 东方财富
        if df is None:
            print(f"  尝试东方财富接口...")
            df_em = fetch_eastmoney_minute(code)
            if df_em is not None and len(df_em) > 0:
                print(f"    [OK] 成功获取 {len(df_em)} 根5分钟K线")
                df = df_em

        if df is not None:
            # 保存
            output_path = os.path.join(DATA_MIN, f"{code}_5m.csv")
            df.to_csv(output_path, index=False, encoding='utf-8-sig')
            print(f"    已保存: {output_path}")
            print(f"    样例数据:")
            print(df.head(3).to_string(index=False))
            success_count += 1
        else:
            print(f"    [FAIL] 所有接口均失败")

        print()
        time.sleep(0.5)  # 避免请求过快

    print("=" * 70)
    print(f"测试完成: {success_count}/{len(test_codes)} 成功")
    if success_count > 0:
        print(f"数据已保存到: {DATA_MIN}")
        print("\n下一步: 开发日内T+0轮动策略")
    else:
        print("所有接口均失败，可能需要：")
        print("1. 检查网络连接")
        print("2. 尝试其他时间段")
        print("3. 更换数据源")


if __name__ == "__main__":
    main()
