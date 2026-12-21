 import json
import os
import urllib.request
import numpy as np
import yfinance as yf

WEBHOOK_URL = os.environ.get("ALGOMATICS_WEBHOOK_URL", "").strip()
TG_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
TG_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()

ASSETS = [
    # السوق الأمريكي
    {"symbol": "AAPL", "market": "US"},
    {"symbol": "NVDA", "market": "US"},
    {"symbol": "MSFT", "market": "US"},
    {"symbol": "SPY", "market": "US_ETF"},
    {"symbol": "QQQ", "market": "US_ETF"},
    # السوق السعودي (تداول)
    {"symbol": "2222.SR", "market": "TADAWUL"},
    {"symbol": "1120.SR", "market": "TADAWUL"},
    {"symbol": "2010.SR", "market": "TADAWUL"},
    {"symbol": "4292.SR", "market": "TADAWUL"},
    # الكريبتو
    {"symbol": "BTC-USD", "market": "CRYPTO"},
    {"symbol": "ETH-USD", "market": "CRYPTO"},
    {"symbol": "SOL-USD", "market": "CRYPTO"},
    # الذهب
    {"symbol": "GC=F", "market": "GOLD"},
    {"symbol": "GLD", "market": "GOLD_ETF"},
    # البترول
    {"symbol": "CL=F", "market": "OIL_WTI"},
    {"symbol": "BZ=F", "market": "OIL_BRENT"},
    # المشتقات / العقود الآجلة
    {"symbol": "ES=F", "market": "DERIVATIVES_SP500"},
    {"symbol": "NQ=F", "market": "DERIVATIVES_NASDAQ"},
    {"symbol": "SI=F", "market": "DERIVATIVES_SILVER"},
    {"symbol": "NG=F", "market": "DERIVATIVES_NATGAS"},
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
    tr = np.vstack([high_low.values, high_close.values, low_close.values]).T
    tr_series = np.nanmax(tr, axis=1)
    return float(np.nanmean(tr_series[-period:]))


def compute_obv(close, volume):
    direction = np.sign(close.diff().fillna(0))
    return (direction * volume.fillna(0)).cumsum()


def post_json(url, payload):
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.status


def send_webhook(payload):
    if not WEBHOOK_URL:
        print("SKIP WEBHOOK (no ALGOMATICS_WEBHOOK_URL):", json.dumps(payload))
        return
    status = post_json(WEBHOOK_URL, payload)
    print("WEBHOOK STATUS:", status, payload["symbol"], payload["signal"])


def send_telegram(text):
    if not (TG_TOKEN and TG_CHAT_ID):
        return
    url = f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage"
    payload = {"chat_id": TG_CHAT_ID, "text": text}
    status = post_json(url, payload)
    print("TELEGRAM STATUS:", status)


def main():
    print(f"Scanning {len(ASSETS)} assets across US, TADAWUL, CRYPTO, GOLD, OIL, DERIVATIVES...")
    signals_found = 0

    for asset in ASSETS:
        symbol = asset["symbol"]
        market = asset["market"]
        try:
            df = yf.download(symbol, period="3mo", interval="1h", progress=False, auto_adjust=True)
            if df is None or len(df) < 40:
                print(f"[NO_DATA] {market} | {symbol}")
                continue

            close = df["Close"].squeeze()
            high = df["High"].squeeze()
            low = df["Low"].squeeze()
            volume = df["Volume"].squeeze() if "Volume" in df else close * 0

            rsi = compute_rsi(close, 14)
            obv = compute_obv(close, volume)
            obv_ema = obv.ewm(span=20, adjust=False).mean()
            atr = compute_atr(df, 14)

            prev_high = float(high.iloc[-21:-1].max())
            prev_low = float(low.iloc[-21:-1].min())
            last_close = float(close.iloc[-1])
            prev_close = float(close.iloc[-2])
            rsi_val = float(rsi.iloc[-1])
            obv_above = float(obv.iloc[-1]) > float(obv_ema.iloc[-1])

            # حالة القرب من كسر SMC (20 شمعة)
            if last_close > prev_high:
                smc_state = "BRK_HIGH"
            elif last_close < prev_low:
                smc_state = "BRK_LOW"
            elif (prev_high - last_close) / max(atr, 1e-9) <= 0.5:
                smc_state = "NEAR_HIGH"
            elif (last_close - prev_low) / max(atr, 1e-9) <= 0.5:
                smc_state = "NEAR_LOW"
            else:
                smc_state = "RANGE"

            obv_state = "OBV>EMA" if obv_above else "OBV<EMA"
            print(
                f"[SCAN] {market:18s} | {symbol:10s} | Px={last_close:.4f} | "
                f"RSI={rsi_val:.1f} | {obv_state} | SMC={smc_state}"
            )

            bullish = (
                last_close > prev_high
                and prev_close <= prev_high
                and rsi_val > 50
                and obv_above
            )
            bearish = (
                last_close < prev_low
                and prev_close >= prev_low
                and rsi_val < 50
                and (not obv_above)
            )

            if not (bullish or bearish):
                continue

            signals_found += 1
            side = "BUY" if bullish else "SELL"
            sl = last_close - (1.5 * atr) if bullish else last_close + (1.5 * atr)
            tp1 = last_close + (2.0 * atr) if bullish else last_close - (2.0 * atr)
            tp2 = last_close + (3.5 * atr) if bullish else last_close - (3.5 * atr)
            tp3 = last_close + (5.0 * atr) if bullish else last_close - (5.0 * atr)

            payload = {
                "symbol": symbol,
                "market": market,
                "signal": side,
                "entry": round(last_close, 4),
                "sl": round(sl, 4),
                "tp1": round(tp1, 4),
                "tp2": round(tp2, 4),
                "tp3": round(tp3, 4),
                "atr": round(atr, 4),
                "rsi": round(rsi_val, 2),
                "smc": smc_state,
            }
            send_webhook(payload)
            send_telegram(
                f"{side} {symbol} ({market})\n"
                f"Entry: {payload['entry']} | SL: {payload['sl']}\n"
                f"TP1: {payload['tp1']} | TP2: {payload['tp2']} | TP3: {payload['tp3']}\n"
                f"RSI: {payload['rsi']} | SMC: {smc_state}"
            )
        except Exception as exc:
            print(f"[ERR] {market} | {symbol}: {exc}")

    print(f"Done. Signals triggered: {signals_found}")


if __name__ == "__main__":
    main()
