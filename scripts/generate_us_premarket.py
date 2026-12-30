import json
import os
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen

DEFAULT_SYMBOLS = [
    "NVDA", "TSLA", "AAPL", "MSFT", "AMD", "META", "AMZN", "PLTR", "COIN", "SMCI"
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) FlipDesk/1.0"
}


def fetch_json(url: str, timeout: int = 12):
    req = Request(url, headers=HEADERS)
    with urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_yahoo_premarket(symbols: list[str]) -> list[dict]:
    joined = quote(",".join(symbols))
    url = f"https://query1.finance.yahoo.com/v7/finance/quote?symbols={joined}"
    data = fetch_json(url)
    quotes = data.get("quoteResponse", {}).get("result", [])

    runners = []
    for q in quotes:
        sym = q.get("symbol")
        if not sym:
            continue

        prev_close = q.get("regularMarketPreviousClose") or q.get("chartPreviousClose")
        pm_price = q.get("preMarketPrice")
        last_price = pm_price if pm_price is not None else q.get("regularMarketPrice")

        gap_pct = q.get("preMarketChangePercent")
        if gap_pct is None and prev_close and last_price:
            gap_pct = ((last_price - prev_close) / prev_close) * 100.0

        pm_vol = q.get("preMarketVolume")
        avg_vol = q.get("averageDailyVolume3Month") or q.get("averageDailyVolume10Day")
        rvol = (pm_vol / avg_vol) if (pm_vol and avg_vol) else None

        state = "PM_GAP" if pm_price is not None else "REGULAR"
        if gap_pct is not None and gap_pct >= 5:
            status = "PM_RUNNER"
        elif gap_pct is not None and gap_pct > 0:
            status = state
        else:
            status = "FLAT_OR_RED"

        runners.append({
            "symbol": sym,
            "price": round(float(last_price), 2) if last_price is not None else None,
            "gap_pct": round(float(gap_pct), 2) if gap_pct is not None else None,
            "premarket_volume": int(pm_vol) if pm_vol is not None else None,
            "rvol": round(float(rvol), 2) if rvol is not None else None,
            "status": status,
        })

    runners.sort(key=lambda x: x["gap_pct"] if x["gap_pct"] is not None else -999, reverse=True)
    return runners


def fallback_from_queues(queues_path: Path) -> list[dict]:
    if not queues_path.exists():
        return []
    data = json.loads(queues_path.read_text(encoding="utf-8"))
    pool = []
    for key in ("us_premarket", "cci_queue", "open_breakout_queue"):
        items = data.get(key)
        if isinstance(items, list):
            pool.extend(items)

    seen = set()
    out = []
    for row in pool:
        market = str(row.get("market") or row.get("exchange") or "US").upper()
        if market in ("SA", "TADAWUL", "KSA"):
            continue
        sym = str(row.get("symbol") or row.get("sym") or "").strip()
        if not sym or sym in seen:
            continue
        seen.add(sym)
        out.append({
            "symbol": sym,
            "price": row.get("price") or row.get("close"),
            "gap_pct": row.get("gap_pct") or row.get("change_pct"),
            "premarket_volume": row.get("premarket_volume") or row.get("volume"),
            "rvol": row.get("rvol"),
            "status": "QUEUE_FALLBACK",
        })
    return out


def send_telegram_summary(payload: dict) -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        return

    top = [r for r in payload["runners"] if (r.get("gap_pct") or 0) > 0][:5]
    if not top:
        return

    lines = ["<b>US Pre-Market Runners</b>"]
    for r in top:
        gap = r.get("gap_pct")
        gap_str = f"{gap:+.2f}%" if isinstance(gap, (int, float)) else "—"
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
    with urlopen(req, timeout=10):
        pass


def main() -> None:
    env_syms = os.getenv("US_PM_SYMBOLS", "").strip()
    symbols = [s.strip().upper() for s in env_syms.split(",") if s.strip()] or DEFAULT_SYMBOLS

    source = "yahoo_quote_premarket"
    try:
        runners = fetch_yahoo_premarket(symbols)
    except Exception:
        runners = fallback_from_queues(Path("scanner-queues.json"))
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

    if os.getenv("SEND_TELEGRAM", "0") == "1":
        send_telegram_summary(payload)


if __name__ == "__main__":
    main()
