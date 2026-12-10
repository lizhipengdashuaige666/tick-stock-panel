#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""批量获取所有ETF的历史分钟线数据"""
import json
import os
import time
import requests
import pandas as pd
from datetime import datetime

BASE = os.path.dirname(os.path.abspath(__file__))
DATA_MIN = os.path.join(BASE, "data_minute")
os.makedirs(DATA_MIN, exist_ok=True)

uni_path = os.path.join(BASE, "universe.json")
universe = json.load(open(uni_path, encoding="utf-8"))


def fetch_eastmoney_minute_history(code, days=60):
    """东方财富获取历史5分钟线

    一天48根5分钟K线，60天约2880根
    """
    market = '1' if code.startswith('sh') else '0'
    code_num = code[2:]
    secid = f"{market}.{code_num}"

    # 计算需要的K线数量
    bars_needed = days * 48

    url = "http://push2his.eastmoney.com/api/qt/stock/kline/get"
    params = {
        'secid': secid,
        'fields1': 'f1,f2,f3,f4,f5,f6',
        'fields2': 'f51,f52,f53,f54,f55,f56,f57,f58',
        'klt': '5',  # 5分钟
        'fqt': '1',  # 前复权
        'end': '20500101',
        'lmt': str(bars_needed)
    }

    try:
        resp = requests.get(url, params=params, timeout=15)
        data = resp.json()

        if data.get('data') is None or 'klines' not in data['data']:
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
        df['time'] = pd.to_datetime(df['time'])
        df = df.sort_values('time').reset_index(drop=True)

        return df

    except Exception as e:
        return None


def main():
    print("=" * 70)
    print("批量获取ETF历史5分钟线数据")
    print("=" * 70)
    print(f"目标：近60天，每只约2880根K线")
    print()

    # 识别T+0品种（跨境ETF）
    t0_keywords = ['恒生', '纳指', '标普', '日经', '德国', '中概', '互联']
    t0_codes = []

    for item in universe:
        code = item['code']
        name = item.get('name', '')
        if any(kw in name for kw in t0_keywords):
            t0_codes.append(code)

    print(f"识别到 {len(t0_codes)} 只T+0品种（跨境ETF）")
    print(f"T+0品种: {', '.join(t0_codes[:10])}{'...' if len(t0_codes) > 10 else ''}")
    print()

    # 优先获取T+0品种
    priority_codes = t0_codes[:20]  # 取前20只T+0品种
    success = 0
    failed = []

    for i, code in enumerate(priority_codes, 1):
        name = next((u['name'] for u in universe if u['code'] == code), code)
        print(f"[{i}/{len(priority_codes)}] {code} ({name})...", end=' ')

        df = fetch_eastmoney_minute_history(code, days=60)

        if df is not None and len(df) > 100:
            output_path = os.path.join(DATA_MIN, f"{code}_5m_hist.csv")
            df.to_csv(output_path, index=False, encoding='utf-8-sig')
            days = (df['time'].max() - df['time'].min()).days
            print(f"[OK] {len(df)}根，跨度{days}天")
            success += 1
        else:
            print(f"[FAIL]")
            failed.append(code)

        time.sleep(0.3)  # 避免请求过快

    print()
    print("=" * 70)
    print(f"完成: {success}/{len(priority_codes)} 成功")

    if failed:
        print(f"失败: {', '.join(failed)}")

    if success > 0:
        print(f"\n数据已保存到: {DATA_MIN}")
        print("下一步: 开发日内T+0轮动策略")


if __name__ == "__main__":
    main()
