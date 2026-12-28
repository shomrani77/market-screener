import json
import os
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path


DEFAULT_US_SYMS = [
    "NVDA", "AMD", "AAPL", "MSFT", "AMZN", "META", "TSLA", "GOOGL",
    "AVGO", "SMCI", "PLTR", "MU", "ARM", "COIN", "SPY", "QQQ",
]
DEFAULT_SA_SYMS = [
    "4031", "1060", "2222", "1120", "2010", "2350", "1180", "7010",
    "1211", "4200", "2050", "3010",
]
SCAN_TFS = [
    ("15m", "5d", "15m"),
    ("1h", "1mo", "1h"),
    ("4h", "3mo", "4h"),
    ("1d", "1y", "1D"),
]


def load_json_safe(path: Path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def first_present(d: dict, keys: list):
    for k in keys:
        if k in d and d[k] not in (None, "", "NONE", "none", "null"):
            return d[k]
    return None


def eval_quad_rule(row: dict, market: str) -> tuple[bool, str]:
    side = str(row.get("side") or "buy").strip().lower()
    if market == "sa":
        side = "buy"

    s9 = row.get("stoch_9")
    s14 = row.get("stoch_14")
    s40 = row.get("stoch_40")
    s60 = row.get("stoch_60")
    pattern = str(row.get("pattern") or "").strip().upper()

    if all(v is not None for v in (s9, s14, s40, s60)):
        try:
            s9, s14, s40, s60 = float(s9), float(s14), float(s40), float(s60)
            if side == "buy":
                stoch_ok = (s14 < 20 and s40 < 20 and s60 < 20 and s9 >= 20)
                pat_ok = pattern in ("DIV", "BULL_DIV", "HL", "HIGHER_LOW", "BOTH")
                return (stoch_ok and pat_ok), "buy"
            if side == "sell" and market == "us":
                stoch_ok = (s14 > 80 and s40 > 80 and s60 > 80 and s9 <= 80)
                pat_ok = pattern in ("DIV", "BEAR_DIV", "LH", "LOWER_HIGH", "BOTH")
                return (stoch_ok and pat_ok), "sell"
        except (TypeError, ValueError):
            pass

    return bool(row.get("quad_ok", False)), side


def normalize_row(row: dict, default_market: str | None = None) -> dict | None:
    raw_mkt = str(row.get("market") or row.get("exchange") or default_market or "").strip().lower()
    if "tadawul" in raw_mkt or raw_mkt in ("sa", "ksa", "tasi"):
        market = "sa"
    elif raw_mkt in ("us", "nasdaq", "nyse", "amex"):
        market = "us"
    else:
        market = None

    sym = first_present(row, ["sym", "symbol", "ticker", "code"])
    sym_str = str(sym or "").strip().upper()
    if not sym_str or sym_str in ("NONE", "NULL", "NAN"):
        return None

    if not market:
        market = "sa" if sym_str.isdigit() else "us"

    tv = first_present(row, ["tv", "tv_symbol"]) or (f"TADAWUL:{sym_str}" if market == "sa" else sym_str)
    tf = str(row.get("tf") or ("1D" if market == "sa" else "15m"))
    price = first_present(row, ["price", "last", "close", "c"])

    quad_ok, side = eval_quad_rule(row, market)
    pattern = str(row.get("pattern") or "—").strip().upper()

    stoch_vals = {}
    for k in ("stoch_9", "stoch_14", "stoch_40", "stoch_60"):
        v = row.get(k)
        try:
            stoch_vals[k] = round(float(v), 1) if v is not None else None
        except (TypeError, ValueError):
            stoch_vals[k] = None

    vvm_color = str(row.get("vvm_color", "neutral")).strip().lower()
    if vvm_color not in ("green", "red", "neutral"):
        vvm_color = "neutral"

    vvm_val_raw = first_present(row, ["vvm_val", "vvm"])
    try:
        vvm_val = round(float(vvm_val_raw), 2) if vvm_val_raw is not None else None
    except (TypeError, ValueError):
        vvm_val = None

    return {
        "market": market,
        "side": side,
        "sym": sym_str,
        "tv": tv,
        "tf": tf,
        "price": price,
        "quad_ok": quad_ok,
        "stoch_9": stoch_vals["stoch_9"],
        "stoch_14": stoch_vals["stoch_14"],
        "stoch_40": stoch_vals["stoch_40"],
        "stoch_60": stoch_vals["stoch_60"],
        "pattern": pattern,
        "vvm_color": vvm_color,
        "vvm_val": vvm_val,
    }


def extract_rows(payload) -> list:
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in ("rows", "items", "stocks", "data", "movers", "top_movers"):
            val = payload.get(key)
            if isinstance(val, list):
                return val
    return []


def stoch_kd(highs: list, lows: list, closes: list, period: int) -> float | None:
    if len(closes) < period + 3:
        return None
    k_vals = []
    for i in range(period - 1, len(closes)):
        hh = max(highs[i - period + 1 : i + 1])
        ll = min(lows[i - period + 1 : i + 1])
        if hh == ll:
            k_vals.append(50.0)
        else:
            k_vals.append((closes[i] - ll) / (hh - ll) * 100.0)
    if len(k_vals) < 3:
        return None
    return sum(k_vals[-3:]) / 3.0


def fetch_yahoo_ohlc(yahoo_sym: str, interval: str, range_str: str) -> tuple[list, list, list]:
    q = urllib.parse.urlencode({"interval": interval, "range": range_str})
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(yahoo_sym)}?{q}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=8) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    res = (((data or {}).get("chart") or {}).get("result") or [None])[0] or {}
    quote = (((res.get("indicators") or {}).get("quote")) or [None])[0] or {}
    highs, lows, closes = quote.get("high") or [], quote.get("low") or [], quote.get("close") or []
    h_out, l_out, c_out = [], [], []
    for h, l, c in zip(highs, lows, closes):
        if h is not None and l is not None and c is not None:
            h_out.append(float(h))
            l_out.append(float(l))
            c_out.append(float(c))
    return h_out, l_out, c_out


def scan_fallback_rows() -> list:
    rows = []
    targets = [("us", s, s) for s in DEFAULT_US_SYMS] + [("sa", s, f"{s}.SR") for s in DEFAULT_SA_SYMS]
    for market, sym, y_sym in targets:
        for interval, range_str, tf_label in SCAN_TFS:
            if market == "sa" and tf_label != "1D":
                continue
            try:
                highs, lows, closes = fetch_yahoo_ohlc(y_sym, interval, range_str)
            except Exception:
                continue
            if len(closes) < 70:
                continue

            s9 = stoch_kd(highs, lows, closes, 9)
            s14 = stoch_kd(highs, lows, closes, 14)
            s40 = stoch_kd(highs, lows, closes, 40)
            s60 = stoch_kd(highs, lows, closes, 60)
            if None in (s9, s14, s40, s60):
                continue

            recent_lows = lows[-12:]
            hl_ok = min(recent_lows[-4:]) > min(recent_lows[:-4])
            recent_highs = highs[-12:]
            lh_ok = max(recent_highs[-4:]) < max(recent_highs[:-4])

            mom_pct = abs((closes[-1] - closes[-6]) / max(closes[-6], 1e-9)) * 100.0
            vvm_val = round(min(30.0, max(12.0, 12.0 + mom_pct * 2.2)), 2)

            if s14 < 20 and s40 < 20 and s60 < 20 and s9 >= 20 and hl_ok:
                rows.append({
                    "market": market,
                    "side": "buy",
                    "sym": sym,
                    "tv": f"TADAWUL:{sym}" if market == "sa" else sym,
                    "tf": tf_label,
                    "price": round(closes[-1], 2),
                    "stoch_9": round(s9, 1),
                    "stoch_14": round(s14, 1),
                    "stoch_40": round(s40, 1),
                    "stoch_60": round(s60, 1),
                    "pattern": "HL",
                    "vvm_color": "green",
                    "vvm_val": vvm_val,
                })
            elif market == "us" and s14 > 80 and s40 > 80 and s60 > 80 and s9 <= 80 and lh_ok:
                rows.append({
                    "market": market,
                    "side": "sell",
                    "sym": sym,
                    "tv": sym,
                    "tf": tf_label,
                    "price": round(closes[-1], 2),
                    "stoch_9": round(s9, 1),
                    "stoch_14": round(s14, 1),
                    "stoch_40": round(s40, 1),
                    "stoch_60": round(s60, 1),
                    "pattern": "LH",
                    "vvm_color": "red",
                    "vvm_val": vvm_val,
                })
    return rows


def main():
    root = Path(os.getenv("GITHUB_WORKSPACE", ".")).resolve()
    signals_data = (
        load_json_safe(root / "out" / "quad_signals.json", {})
        or load_json_safe(root / "quad_signals.json", {})
    )
    raw_signals = extract_rows(signals_data)

    force_scan = os.getenv("QUAD_AUTO_SCAN", "").strip() in ("1", "true", "yes")
    if force_scan or len(raw_signals) <= 1:
        scanned = scan_fallback_rows()
        if scanned:
            raw_signals = raw_signals + scanned

    rows = []
    seen = set()
    for r in raw_signals:
        if isinstance(r, dict):
            norm = normalize_row(r)
            if norm:
                key = (norm["market"], norm["sym"], norm["side"], norm["tf"])
                if key not in seen:
                    seen.add(key)
                    rows.append(norm)

    payload = {
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": "quad_signals+yahoo_fallback" if (force_scan or len(extract_rows(signals_data)) <= 1) else "quad_signals.json",
        "rows": rows,
    }

    out_dir = root / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / "quad-data.json"
    out_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote {len(rows)} rows to {out_file}")


if __name__ == "__main__":
    main()
