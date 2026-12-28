import json
import os
from datetime import datetime, timezone
from pathlib import Path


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
    """
    تقييم شرط Quad Rotation من قيم الستوكاستيك (إن وُجدت):
    شراء (SA & US): stoch_14 < 20 and stoch_40 < 20 and stoch_60 < 20 and stoch_9 >= 20 + (div/hl)
    بيع (US فقط):   stoch_14 > 80 and stoch_40 > 80 and stoch_60 > 80 and stoch_9 <= 80 + (div/lh)
    """
    side = str(row.get("side") or "buy").strip().lower()
    if market == "sa":
        side = "buy"  # السوق السعودي شراء فقط

    s9 = row.get("stoch_9")
    s14 = row.get("stoch_14")
    s40 = row.get("stoch_40")
    s60 = row.get("stoch_60")
    pattern = str(row.get("pattern") or "").strip().upper()  # DIV / HL / LH

    if all(v is not None for v in (s9, s14, s40, s60)):
        try:
            s9, s14, s40, s60 = float(s9), float(s14), float(s40), float(s60)
            if side == "buy":
                stoch_ok = (s14 < 20 and s40 < 20 and s60 < 20 and s9 >= 20)
                pat_ok = pattern in ("DIV", "BULL_DIV", "HL", "HIGHER_LOW", "BOTH")
                return (stoch_ok and pat_ok), "buy"
            elif side == "sell" and market == "us":
                stoch_ok = (s14 > 80 and s40 > 80 and s60 > 80 and s9 <= 80)
                pat_ok = pattern in ("DIV", "BEAR_DIV", "LH", "LOWER_HIGH", "BOTH")
                return (stoch_ok and pat_ok), "sell"
        except (TypeError, ValueError):
            pass

    # في حال أرسل TradingView النتيجة الجاهزة quad_ok مباشرة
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
    tf = str(row.get("tf") or ("1D" if market == "sa" else "5m"))
    price = first_present(row, ["price", "last", "close", "c"])

    quad_ok, side = eval_quad_rule(row, market)
    pattern = str(row.get("pattern") or "—").strip().upper()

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


def main():
    root = Path(os.getenv("GITHUB_WORKSPACE", ".")).resolve()
    signals_data = (
        load_json_safe(root / "out" / "quad_signals.json", {})
        or load_json_safe(root / "quad_signals.json", {})
    )
    raw_signals = extract_rows(signals_data)

    rows = []
    seen = set()
    for r in raw_signals:
        if isinstance(r, dict):
            norm = normalize_row(r)
            if norm:
                key = (norm["market"], norm["sym"], norm["side"])
                if key not in seen:
                    seen.add(key)
                    rows.append(norm)

    payload = {
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": "quad_signals.json" if raw_signals else "empty",
        "rows": rows,
    }

    out_dir = root / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / "quad-data.json"
    out_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote {len(rows)} rows to {out_file}")


if __name__ == "__main__":
    main()
