#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""获取外盘指数历史数据，验证核心假设

核心假设：外盘昨夜涨幅 → 对应跨境ETF今日日内收益（开盘买入到收盘）

用东方财富接口获取：
- 纳斯达克综合指数 (100.NDX 是纳指100; 100.NDX? 用 .IXIC)
- 恒生指数 (100.HSI)
- 标普500
- 日经225

东财secid:
- 美股指数: 100.NDX (纳斯达克100), 100.DJIA, 100.SPX
- 恒生指数: 100.HSI
- 日经225: 100.N225
"""
import requests
import pandas as pd
import os
import time

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "data_overseas")
os.makedirs(DATA, exist_ok=True)


def fetch_index_history(secid, name, days=400):
    """东财获取指数历史日线"""
    url = "http://push2his.eastmoney.com/api/qt/stock/kline/get"
    params = {
        'secid': secid,
        'fields1': 'f1,f2,f3,f4,f5,f6',
        'fields2': 'f51,f52,f53,f54,f55,f56,f57',
        'klt': '101',   # 日线
        'fqt': '1',
        'end': '20500101',
        'lmt': str(days)
    }

    try:
        resp = requests.get(url, params=params, timeout=15)
        data = resp.json()
        if data.get('data') is None:
            print(f"{name}: 无数据")
            return None

        klines = data['data']['klines']
        rows = []
        for line in klines:
            p = line.split(',')
            rows.append({
                'date': p[0],
                'open': float(p[1]),
                'close': float(p[2]),
                'high': float(p[3]),
                'low': float(p[4]),
                'volume': float(p[5])
            })

        df = pd.DataFrame(rows)
        df['date'] = pd.to_datetime(df['date'])
        df = df.set_index('date').sort_index()
        print(f"{name}: {len(df)}天, {df.index[0].date()} ~ {df.index[-1].date()}")
        return df
    except Exception as e:
        print(f"{name}: 失败 {e}")
        return None


def main():
    indices = {
        '100.NDX': '纳斯达克100',
        '100.SPX': '标普500',
        '100.HSI': '恒生指数',
        '100.N225': '日经225',
    }

    for secid, name in indices.items():
        df = fetch_index_history(secid, name, days=760)
        if df is not None:
            df.to_csv(os.path.join(DATA, f"{secid.replace('.', '_')}.csv"),
                      encoding='utf-8-sig')
        time.sleep(0.5)

    print("\n保存到:", DATA)


if __name__ == "__main__":
    main()
