import json
import os
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

DEFAULT_SYMBOLS = [
    "NVDA", "TSLA", "AAPL", "MSFT", "AMD", "META", "AMZN", "PLTR", "COIN", "SMCI"
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "application/json,text/plain,*/*",
}


def _to_float(val):
    if val is None or isinstance(val, bool):
        return None
    try:
        num = float(val)
        return num if num == num else None
    except (TypeError, ValueError):
        return None


def fetch_json(url: str, timeout: int = 12):
    req = Request(url, headers=HEADERS)
    with urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def build_runner_row(sym: str, last_price, prev_close, pm_price, pm_vol, avg_vol, is_pm: bool):
    last_f = _to_float(last_price)
    prev_f = _to_float(prev_close)
    pm_vol_f = _to_float(pm_vol)
    avg_vol_f = _to_float(avg_vol)

    gap_pct = None
    if prev_f and last_f is not None:
        gap_pct = ((last_f - prev_f) / prev_f) * 100.0

    rvol = (pm_vol_f / avg_vol_f) if (pm_vol_f and avg_vol_f and avg_vol_f > 0) else None

    state = "PM_GAP" if is_pm else "REGULAR"
    if pm_vol_f is not None and pm_vol_f < 100000:
        status = "LOW_VOL"
    elif gap_pct is not None and gap_pct >= 5:
        status = "PM_RUNNER"
    elif gap_pct is not None and gap_pct > 0:
        status = state
    else:
        status = "FLAT_OR_RED"

    return {
        "symbol": sym,
        "price": round(last_f, 2) if last_f is not None else None,
        "gap_pct": round(gap_pct, 2) if gap_pct is not None else None,
        "premarket_volume": int(pm_vol_f) if pm_vol_f is not None else None,
        "rvol": round(rvol, 2) if rvol is not None else None,
        "status": status,
    }


def fetch_yahoo_v7_quote(symbols: list[str]) -> list[dict]:
    joined = quote(",".join(symbols))
    url = f"https://query1.finance.yahoo.com/v7/finance/quote?symbols={joined}"
    data = fetch_json(url)
    quotes = data.get("quoteResponse", {}).get("result", [])
    if not quotes:
        raise RuntimeError("Empty v7 quote response")

    runners = []
    for q in quotes:
        sym = q.get("symbol")
        if not sym:
            continue
        prev_close = q.get("regularMarketPreviousClose") or q.get("chartPreviousClose")
        pm_price = q.get("preMarketPrice")
        last_price = pm_price if pm_price is not None else q.get("regularMarketPrice")
        gap_pct = _to_float(q.get("preMarketChangePercent"))
        pm_vol = q.get("preMarketVolume") if q.get("preMarketVolume") is not None else q.get("regularMarketVolume")
        avg_vol = q.get("averageDailyVolume3Month") or q.get("averageDailyVolume10Day")

        row = build_runner_row(
            sym=sym,
            last_price=last_price,
            prev_close=prev_close,
            pm_price=pm_price,
            pm_vol=pm_vol,
            avg_vol=avg_vol,
            is_pm=pm_price is not None,
        )
        if gap_pct is not None:
            row["gap_pct"] = round(gap_pct, 2)
        runners.append(row)

    runners.sort(key=lambda x: x["gap_pct"] if x["gap_pct"] is not None else -999, reverse=True)
    return runners


def fetch_yahoo_v8_chart(symbols: list[str]) -> list[dict]:
    runners = []
    for sym in symbols:
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{quote(sym)}?range=1d&interval=5m&includePrePost=true"
        try:
            data = fetch_json(url, timeout=10)
            result = (data.get("chart", {}).get("result") or [None])[0]
            if not result:
                continue
            meta = result.get("meta", {})
            prev_close = meta.get("chartPreviousClose") or meta.get("previousClose")
            last_price = meta.get("regularMarketPrice")
            quote_block = (result.get("indicators", {}).get("quote") or [{}])[0]
            closes = quote_block.get("close") or []
            vols = quote_block.get("volume") or []

            valid_closes = [c for c in closes if isinstance(c, (int, float))]
            if valid_closes:
                last_price = valid_closes[-1]

            vol_sum = sum(v for v in vols if isinstance(v, (int, float)))
            pm_vol = meta.get("regularMarketVolume") or (vol_sum if vol_sum > 0 else None)

            runners.append(build_runner_row(
                sym=sym,
                last_price=last_price,
                prev_close=prev_close,
                pm_price=None,
                pm_vol=pm_vol,
                avg_vol=None,
                is_pm=False,
            ))
        except Exception as exc:
            print(f"[WARN] v8 chart failed for {sym}: {exc}")

    runners.sort(key=lambda x: x["gap_pct"] if x["gap_pct"] is not None else -999, reverse=True)
    return runners


def fallback_from_queues(paths: list[Path]) -> list[dict]:
    pool = []
    for p in paths:
        if not p.exists():
            continue
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        for key in ("us_premarket", "cci_queue", "open_breakout_queue", "runners"):
            items = data.get(key)
            if isinstance(items, list):
                pool.extend(items)

    seen = set()
    out = []
    for row in pool:
        if not isinstance(row, dict):
            continue
        market = str(row.get("market") or row.get("exchange") or "US").upper()
        if market in ("SA", "TADAWUL", "KSA"):
            continue
        sym = str(row.get("symbol") or row.get("sym") or "").strip().upper()
        if not sym or sym in seen:
            continue
        seen.add(sym)
        raw_vol = row.get("premarket_volume") if row.get("premarket_volume") is not None else row.get("volume")
        vol_f = _to_float(raw_vol)
        gap_f = _to_float(row.get("gap_pct") if row.get("gap_pct") is not None else row.get("change_pct"))
        price_f = _to_float(row.get("price") if row.get("price") is not None else row.get("close"))
        rvol_f = _to_float(row.get("rvol"))
        out.append({
            "symbol": sym,
            "price": round(price_f, 2) if price_f is not None else None,
            "gap_pct": round(gap_f, 2) if gap_f is not None else None,
            "premarket_volume": int(vol_f) if vol_f is not None else None,
            "rvol": round(rvol_f, 2) if rvol_f is not None else None,
            "status": "QUEUE_FALLBACK",
        })
    return out


def send_telegram_summary(payload: dict) -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        print("[WARN] Telegram skipped: missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID")
        return

    top = [r for r in payload.get("runners", []) if (_to_float(r.get("gap_pct")) or 0) > 0][:5]
    if not top:
        print("[INFO] Telegram skipped: no positive gap runners")
        return

    lines = ["<b>US Pre-Market Runners</b>"]
    for r in top:
        gap = _to_float(r.get("gap_pct"))
        gap_str = f"{gap:+.2f}%" if gap is not None else "—"
        lines.append(f"• <b>{r['symbol']}</b>: ${r.get('price') or '—'} ({gap_str})")

    body = json.dumps({
        "chat_id": chat_id,
        "text": "\n".join(lines),
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }).encode("utf-8")

    req = Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(req, timeout=10) as resp:
            print(f"[INFO] Telegram sent: HTTP {resp.status}")
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        print(f"[ERROR] Telegram HTTP {exc.code}: {detail}")
    except Exception as exc:
        print(f"[ERROR] Telegram failed: {exc}")


def main() -> None:
    env_syms = os.getenv("US_PM_SYMBOLS", "").strip()
    symbols = [s.strip().upper() for s in env_syms.split(",") if s.strip()] or DEFAULT_SYMBOLS

    runners = []
    source = "yahoo_quote_premarket"

    try:
        runners = fetch_yahoo_v7_quote(symbols)
    except (HTTPError, URLError, Exception) as exc:
        print(f"[INFO] v7 quote unavailable: {exc}")
        runners = fetch_yahoo_v8_chart(symbols)
        source = "yahoo_v8_chart_prepost"

    if not runners:
        runners = fallback_from_queues([
            Path("out/scanner-queues.json"),
            Path("scanner-queues.json"),
            Path("out/data.json"),
        ])
        source = "fallback:scanner-queues.json"

    payload = {
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": source,
        "count": len(runners),
        "runners": runners,
    }

    out_path = Path(os.getenv("US_PM_OUT", "us-premarket.json"))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[INFO] Wrote {out_path} with source={source}, count={len(runners)}")

    if os.getenv("SEND_TELEGRAM", "0") == "1":
        send_telegram_summary(payload)


if __name__ == "__main__":
    main()
