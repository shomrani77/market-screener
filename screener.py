import json
import os
import urllib.request
import numpy as np
import yfinance as yf

WEBHOOK_URL = os.environ.get("ALGOMATICS_WEBHOOK_URL", "").strip()

ASSETS = [
    {"symbol": "AAPL", "market": "US"},
    {"symbol": "NVDA", "market": "US"},
    {"symbol": "2222.SR", "market": "TADAWUL"},
    {"symbol": "1120.SR", "market": "TADAWUL"},
    {"symbol": "BTC-USD", "market": "CRYPTO"},
    {"symbol": "GC=F", "market": "GOLD"},
    {"symbol": "CL=F", "market": "OIL"},
    {"symbol": "ES=F", "market": "DERIVATIVES"},
]


def compute_rsi(series, period=14):
    delta = series.diff()
    gain = delta.clip(lower=0).rolling(period).mean()
    loss = (-delta.clip(upper=0)).rolling(period).mean()
    rs = gain / loss.replace(0, np.nan)
    return 100 - (100 / (1 + rs))


def compute_atr(df, period=14):
    high_low = df["High"] - df["Low"]
    high_close = (df["High"] - df["Close"].shift()).abs()
    low_close = (df["Low"] - df["Close"].shift()).abs()
    tr = np.concat([high_low.values[:, None], high_close.values[:, None], low_close.values[:, None]], axis=1)
    tr_series = np.nanmax(tr, axis=1)
    return float(np.nanmean(tr_series[-period:]))


def compute_obv(close, volume):
    direction = np.sign(close.diff().fillna(0))
    return (direction * volume.fillna(0)).cumsum()


def send_webhook(payload):
    if not WEBHOOK_URL:
        print("SKIP WEBHOOK (no ALGOMATICS_WEBHOOK_URL):", json.dumps(payload))
        return
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        WEBHOOK_URL,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        print("WEBHOOK STATUS:", resp.status, payload["symbol"], payload["signal"])


def main():
    for asset in ASSETS:
        symbol = asset["symbol"]
        df = yf.download(symbol, period="3mo", interval="1h", progress=False, auto_adjust=True)
        if df is None or len(df) < 40:
            continue

        close = df["Close"].squeeze()
        high = df["High"].squeeze()
        low = df["Low"].squeeze()
        volume = df["Volume"].squeeze() if "Volume" in df else close * 0

        rsi = compute_rsi(close, 14)
        obv = compute_obv(close, volume)
        obv_ema = obv.ewm(span=20, adjust=False).mean()
        atr = compute_atr(df, 14)

        # SMC مبسّط: كسر قمة/قاع آخر 20 شمعة مع فجوة/هيكل
        prev_high = float(high.iloc[-21:-1].max())
        prev_low = float(low.iloc[-21:-1].min())
        last_close = float(close.iloc[-1])
        prev_close = float(close.iloc[-2])

        bullish = (
            last_close > prev_high
            and prev_close <= prev_high
            and float(rsi.iloc[-1]) > 50
            and float(obv.iloc[-1]) > float(obv_ema.iloc[-1])
        )
        bearish = (
            last_close < prev_low
            and prev_close >= prev_low
            and float(rsi.iloc[-1]) < 50
            and float(obv.iloc[-1]) < float(obv_ema.iloc[-1])
        )

        if not (bullish or bearish):
            continue

        side = "BUY" if bullish else "SELL"
        sl = last_close - (1.5 * atr) if bullish else last_close + (1.5 * atr)
        tp1 = last_close + (2.0 * atr) if bullish else last_close - (2.0 * atr)
        tp2 = last_close + (3.5 * atr) if bullish else last_close - (3.5 * atr)
        tp3 = last_close + (5.0 * atr) if bullish else last_close - (5.0 * atr)

        payload = {
            "symbol": symbol,
            "market": asset["market"],
            "signal": side,
            "entry": round(last_close, 4),
            "sl": round(sl, 4),
            "tp1": round(tp1, 4),
            "tp2": round(tp2, 4),
            "tp3": round(tp3, 4),
            "atr": round(atr, 4),
            "rsi": round(float(rsi.iloc[-1]), 2),
        }
        send_webhook(payload)


if __name__ == "__main__":
    main()
