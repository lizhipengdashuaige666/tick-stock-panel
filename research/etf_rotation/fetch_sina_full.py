#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""新浪5分钟K线 — 拉满5001根（约145交易日）"""
import requests, pandas as pd, os, time

BASE = os.path.dirname(os.path.abspath(__file__))
OUT  = os.path.join(BASE, "data_minute_full")
os.makedirs(OUT, exist_ok=True)

CODES = ['sh513100', 'sh513500', 'sh513050', 'sh513180', 'sh513130', 'sh513520', 'sh513030']
HEADERS = {'Referer': 'https://finance.sina.com.cn', 'User-Agent': 'Mozilla/5.0'}

def fetch(code):
    url = (f"http://money.finance.sina.com.cn/quotes_service/api/json_v2.php"
           f"/CN_MarketData.getKLineData?symbol={code}&scale=5&datalen=5001")
    r = requests.get(url, timeout=20, headers=HEADERS)
    d = r.json()
    if not d:
        return None
    df = pd.DataFrame(d)
    df['time'] = pd.to_datetime(df['day'])
    df = df[['time','open','high','low','close','volume']].copy()
    for c in ['open','high','low','close','volume']:
        df[c] = pd.to_numeric(df[c])
    return df.set_index('time').sort_index()

for code in CODES:
    try:
        df = fetch(code)
        if df is not None:
            path = os.path.join(OUT, f"{code}_5m_full.csv")
            df.to_csv(path, encoding='utf-8-sig')
            days = df.index.normalize().nunique()
            print(f"{code}: {len(df)}条  {days}交易日  "
                  f"{df.index[0].date()} ~ {df.index[-1].date()}")
        else:
            print(f"{code}: 无数据")
    except Exception as e:
        print(f"{code}: 失败 {e}")
    time.sleep(0.3)
print(f"\n保存到: {OUT}")
