import csv
import json
import math
import os
import time
from datetime import datetime, timedelta
from http.client import HTTPException
from pathlib import Path
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
SIGNAL_FILE = DATA / "515450_signal.json"
DAILY_FILE = DATA / "515450_daily.csv"
API = (
    "https://push2his.eastmoney.com/api/qt/stock/kline/get?"
    "secid=1.515450&fields1=f1,f2,f3,f4,f5,f6&"
    "fields2=f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61&"
    "klt=101&fqt=1&beg=20200101&end=20500101"
)
TZ = ZoneInfo("Asia/Shanghai")
WEIGHTS = [0.20, 0.15, 0.15, 0.15, 0.10, 0.10, 0.10, 0.05]


def get_json(url):
    req = Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urlopen(req, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def expected_close(now):
    day = now.date()
    if now.hour < 15:
        day -= timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return day.isoformat()


def cached_rows(expected):
    with DAILY_FILE.open(encoding="utf-8-sig", newline="") as stream:
        cached = [
            {k: v if k == "date" else float(v) for k, v in row.items()}
            for row in csv.DictReader(stream) if row["date"] <= expected
        ]
    if len(cached) < 800 or cached[-1]["date"] != expected:
        raise RuntimeError(f"未取得 {expected} 的完整收盘行情，保留原记录并暂停提醒")
    if any(a["date"] >= b["date"] for a, b in zip(cached, cached[1:])) or any(
        not all(math.isfinite(r[k]) and r[k] > 0 for k in ("open", "high", "low", "close"))
        for r in cached
    ):
        raise ValueError("历史行情校验失败")
    return cached


def fetch_rows():
    # Retry only the read. Sending a notification must never be retried here.
    for attempt in range(3):
        try:
            payload = get_json(API)
            if not (payload.get("data") or {}).get("klines"):
                raise ValueError("Missing 515450 market data")
            break
        except (OSError, HTTPException, ValueError) as error:
            print(f"Market data attempt {attempt + 1} failed ({type(error).__name__})")
            if attempt == 2:
                raise
            time.sleep(5 * (attempt + 1))
    rows = []
    for line in payload["data"]["klines"]:
        a = line.split(",")
        rows.append(
            {
                "date": a[0],
                "open": float(a[1]),
                "close": float(a[2]),
                "high": float(a[3]),
                "low": float(a[4]),
                "volume": float(a[5]),
                "amount": float(a[6]),
                "change_pct": float(a[8]),
            }
        )
    now = datetime.now(TZ)
    today = now.strftime("%Y-%m-%d")
    if now.hour < 15:
        completed = [r for r in rows if r["date"] < today]
    else:
        completed = [r for r in rows if r["date"] <= today]
    if len(completed) < 800:
        raise ValueError("历史收盘数据不足")
    return completed


def rolling_pct(values, window=500, min_periods=None):
    min_periods = window if min_periods is None else min_periods
    out = [None] * len(values)
    for i in range(len(values)):
        if i + 1 < min_periods:
            continue
        start = max(0, i - window + 1)
        sample = [x for x in values[start : i + 1] if x is not None]
        value = values[i]
        if value is None or len(sample) < min_periods:
            continue
        le = sum(x <= value for x in sample)
        eq = sum(x == value for x in sample)
        out[i] = (le - 0.5 * eq) / len(sample) * 100
    return out


def rolling_mean(values, window):
    out = [None] * len(values)
    for i in range(window - 1, len(values)):
        sample = values[i - window + 1 : i + 1]
        out[i] = sum(sample) / window if all(x is not None for x in sample) else None
    return out


def rolling_min(values, window):
    out = [None] * len(values)
    for i in range(window - 1, len(values)):
        sample = values[i - window + 1 : i + 1]
        out[i] = min(sample) if all(x is not None for x in sample) else None
    return out


def rolling_max(values, window):
    out = [None] * len(values)
    for i in range(window - 1, len(values)):
        sample = values[i - window + 1 : i + 1]
        out[i] = max(sample) if all(x is not None for x in sample) else None
    return out


def ewma(values, alpha, min_periods):
    out = [None] * len(values)
    previous = None
    count = 0
    for i, value in enumerate(values):
        if value is None:
            continue
        previous = value if previous is None else alpha * value + (1 - alpha) * previous
        count += 1
        if count >= min_periods:
            out[i] = previous
    return out


def calculate_score(rows):
    close = [r["close"] for r in rows]
    high = [r["high"] for r in rows]
    low = [r["low"] for r in rows]
    p3 = rolling_pct(close, 750, 500)
    p1 = rolling_pct(close, 250, 250)
    lo = rolling_min(low, 250)
    hi = rolling_max(high, 250)
    pos52 = [None if lo[i] is None or hi[i] == lo[i] else (close[i] - lo[i]) / (hi[i] - lo[i]) * 100 for i in range(len(rows))]
    ma250 = rolling_mean(close, 250)
    ma120 = rolling_mean(close, 120)
    bias250 = [None if ma250[i] is None else (close[i] / ma250[i] - 1) * 100 for i in range(len(rows))]
    bias120 = [None if ma120[i] is None else (close[i] / ma120[i] - 1) * 100 for i in range(len(rows))]
    delta = [None] + [close[i] - close[i - 1] for i in range(1, len(rows))]
    up = [None if x is None else max(x, 0) for x in delta]
    down = [None if x is None else max(-x, 0) for x in delta]
    avg_up = ewma(up, 1 / 14, 14)
    avg_down = ewma(down, 1 / 14, 14)
    rsi = [None if avg_up[i] is None or avg_down[i] in (None, 0) else 100 - 100 / (1 + avg_up[i] / avg_down[i]) for i in range(len(rows))]
    mid = rolling_mean(close, 20)
    std = [None] * len(rows)
    for i in range(19, len(rows)):
        sample = close[i - 19 : i + 1]
        if all(x is not None for x in sample):
            mean = mid[i]
            std[i] = math.sqrt(sum((x - mean) ** 2 for x in sample) / 20)
    boll = [None if mid[i] is None or std[i] in (None, 0) else (close[i] - (mid[i] - 2 * std[i])) / (4 * std[i]) * 100 for i in range(len(rows))]
    ll = rolling_min(low, 9)
    hh = rolling_max(high, 9)
    rsv = [None if ll[i] is None or hh[i] == ll[i] else (close[i] - ll[i]) / (hh[i] - ll[i]) * 100 for i in range(len(rows))]
    k = ewma(rsv, 1 / 3, 3)
    dline = ewma(k, 1 / 3, 3)
    j_value = [None if k[i] is None or dline[i] is None else 3 * k[i] - 2 * dline[i] for i in range(len(rows))]
    percentiles = [
        p3,
        p1,
        pos52,
        rolling_pct(bias250),
        rolling_pct(bias120),
        rolling_pct(rsi),
        rolling_pct(boll),
        rolling_pct(j_value),
    ]
    latest = [series[-1] for series in percentiles]
    if any(x is None for x in latest):
        raise RuntimeError("历史数据不足，暂时无法计算评分")
    score = sum((100 - value) * weight for value, weight in zip(latest, WEIGHTS))
    return score


def band(score):
    if score >= 95:
        return 1.0
    if score >= 85:
        return 0.75
    if score >= 75:
        return 0.50
    if score >= 65:
        return 0.25
    return 0.0


def load_portfolio():
    path = DATA / "portfolio.json"
    if not path.exists():
        return {"cash": 3000, "cost": 0, "shares": 0, "holdProfit": 0, "monthly": 1000, "lastDeposit": "2026-12-10"}
    return json.loads(path.read_text(encoding="utf-8-sig"))


def period_return(rows, trading_days):
    if len(rows) <= trading_days:
        return None
    return (rows[-1]["close"] / rows[-1 - trading_days]["close"] - 1) * 100


def write_daily(rows):
    fieldnames = ["date", "open", "close", "high", "low", "volume", "amount", "change_pct"]
    existing = {}
    if DAILY_FILE.exists():
        with DAILY_FILE.open("r", newline="", encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                existing[row["date"]] = row
    for row in rows:
        existing[row["date"]] = row
    DATA.mkdir(parents=True, exist_ok=True)
    with DAILY_FILE.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for date in sorted(existing):
            writer.writerow(existing[date])


def send_pushplus(token, signal):
    amount = signal["suggested_amount"]
    content = (
        f"515450 红利低波买入提醒\n"
        f"依据收盘日：{signal['decision_date']}\n"
        f"评分：{signal['score']:.2f}\n"
        f"建议：{signal['decision']}\n"
        f"建议金额：¥{amount:,.2f}\n"
        f"建议份额：{signal['suggested_shares']} 份\n"
        f"收盘价：{signal['price']:.3f}"
    )
    post_message(token, "515450 买入信号", content)


def post_message(token, title, content):
    if not token:
        raise RuntimeError("请在仓库 Actions Secrets 配置 PUSHPLUS_TOKEN")
    body = json.dumps({"token": token, "title": title, "content": content, "template": "txt"}).encode("utf-8")
    req = Request("https://www.pushplus.plus/send", data=body, headers={"Content-Type": "application/json", "User-Agent": "GitHubActions"})
    with urlopen(req, timeout=30) as response:
        result = json.loads(response.read().decode("utf-8"))
    if result.get("code") != 200:
        raise RuntimeError("PushPlus 拒绝了请求，请检查密钥和渠道配置")


def report(message):
    print(message)
    summary = os.getenv("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as out:
            print(message + "\n", file=out)


def notify():
    signal = json.loads(SIGNAL_FILE.read_bytes())
    now = datetime.now(TZ)
    if signal["suggested_shares"] <= 0:
        report("未达到买入条件或余额不足一手，跳过推送。")
        return
    if now.hour < 15 or now.weekday() >= 5 or signal["decision_date"] != now.date().isoformat():
        report("当前没有当日收盘信号，跳过推送。")
        return
    if signal.get("notification_sent"):
        report("该信号已由 PushPlus 受理，跳过重复推送。")
        return
    send_pushplus(os.getenv("PUSHPLUS_TOKEN", "").strip(), signal)
    signal["notification_sent"] = True
    SIGNAL_FILE.write_text(json.dumps(signal, ensure_ascii=False, indent=2), encoding="utf-8")
    report("PushPlus 已受理买入提醒。")


def main():
    now = datetime.now(TZ)
    expected = expected_close(now)
    source = "eastmoney"
    try:
        rows = fetch_rows()
        if rows[-1]["date"] < expected and now.hour >= 15 and now.weekday() < 5:
            raise ValueError("行情尚未更新")
    except (OSError, HTTPException, ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
        report(f"行情读取失败（{type(exc).__name__}），核对仓库中 {expected} 的收盘记录。")
        rows = cached_rows(expected)
        source = "cache"
    latest = rows[-1]
    score = calculate_score(rows)
    portfolio = load_portfolio()
    ratio = band(score)
    cash = float(portfolio.get("cash", 0))
    lot_value = latest["close"] * 100
    shares = math.floor(cash * ratio / lot_value) * 100 if ratio else 0
    amount = shares * latest["close"]
    decision = "买入" if shares > 0 else "不买"
    signal = {
        "source": source,
        "code": "515450",
        "name": "南方红利低波50ETF",
        "decision_date": latest["date"],
        "collected_at": datetime.now(TZ).isoformat(timespec="seconds"),
        "score": round(score, 6),
        "decision": decision,
        "ratio": ratio,
        "price": latest["close"],
        "available_cash": cash,
        "suggested_amount": round(amount, 2),
        "suggested_shares": shares,
        "daily_change_pct": latest["change_pct"],
        "period_returns": {
            "1y": period_return(rows, 252),
            "6m": period_return(rows, 126),
            "3m": period_return(rows, 63),
            "1m": period_return(rows, 21),
        },
        "portfolio": portfolio,
    }
    previous = {}
    if SIGNAL_FILE.exists():
        try:
            previous = json.loads(SIGNAL_FILE.read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError:
            previous = {}
    notification_key = f"{latest['date']}|{score:.6f}|{amount:.2f}"
    signal["notification_sent"] = bool(
        shares > 0 and previous.get("notification_sent") and previous.get("notification_key") == notification_key
    )
    signal["notification_key"] = notification_key
    if source != "cache":
        write_daily(rows)
    SIGNAL_FILE.write_text(json.dumps(signal, ensure_ascii=False, indent=2), encoding="utf-8")
    label = "已核对的仓库日线" if source == "cache" else "东方财富"
    report(f"515450 · {latest['date']} 收盘 · {label} · {score:.2f} 分 · {decision}")


if __name__ == "__main__":
    import sys

    if sys.argv[1:] == ["--test-push"]:
        post_message(os.getenv("PUSHPLUS_TOKEN", "").strip(), "515450 通道测试", "仅测试消息送达，无交易指令。")
        report("PushPlus 已受理测试，请在接收端确认。")
    elif sys.argv[1:] == ["--notify"]:
        notify()
    else:
        main()
