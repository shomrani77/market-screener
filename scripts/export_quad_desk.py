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

    quad_ok = bool(row.get("quad_ok", False))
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
        "sym": sym_str,
        "tv": tv,
        "tf": tf,
        "price": price,
        "quad_ok": quad_ok,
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

    # 1) الأولوية لإشارات TradingView / Webhook الفعلية
    signals_data = (
        load_json_safe(root / "out" / "quad_signals.json", {})
        or load_json_safe(root / "quad_signals.json", {})
    )
    raw_signals = extract_rows(signals_data)

    rows = []
    seen = set()

    if raw_signals:
        for r in raw_signals:
            if isinstance(r, dict):
                norm = normalize_row(r)
                if norm:
                    key = (norm["market"], norm["sym"])
                    if key not in seen:
                        seen.add(key)
                        rows.append(norm)
    else:
        # 2) تغذية احتياطية من sa-data.json و data.json بدون صفوف NONE
        sa_data = (
            load_json_safe(root / "out" / "sa-data.json", {})
            or load_json_safe(root / "sa-data.json", {})
        )
        us_data = (
            load_json_safe(root / "out" / "data.json", {})
            or load_json_safe(root / "data.json", {})
        )

        sa_rows = extract_rows(sa_data)
        if not sa_rows and isinstance(us_data, dict) and isinstance(us_data.get("sa"), list):
            sa_rows = us_data["sa"]

        for item in sa_rows:
            if not isinstance(item, dict):
                continue
            norm = normalize_row(
                {
                    "market": "sa",
                    "sym": first_present(item, ["sym", "symbol", "code", "ticker"]),
                    "tf": "1D",
                    "price": first_present(item, ["price", "last", "close"]),
                    "quad_ok": False,
                    "vvm_color": "neutral",
                    "vvm_val": None,
                },
                default_market="sa",
            )
            if norm:
                key = (norm["market"], norm["sym"])
                if key not in seen:
                    seen.add(key)
                    rows.append(norm)
                if len([x for x in rows if x["market"] == "sa"]) >= 5:
                    break

        us_rows = extract_rows(us_data)
        for item in us_rows:
            if not isinstance(item, dict):
                continue
            norm = normalize_row(
                {
                    "market": "us",
                    "sym": first_present(item, ["sym", "symbol", "ticker", "code"]),
                    "tv": first_present(item, ["tv", "tv_symbol"]),
                    "tf": "5m",
                    "price": first_present(item, ["price", "last", "close"]),
                    "quad_ok": False,
                    "vvm_color": "neutral",
                    "vvm_val": None,
                },
                default_market="us",
            )
            if norm:
                key = (norm["market"], norm["sym"])
                if key not in seen:
                    seen.add(key)
                    rows.append(norm)
                if len([x for x in rows if x["market"] == "us"]) >= 5:
                    break

    payload = {
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": "quad_signals.json" if raw_signals else "fallback_screener",
        "rows": rows,
    }

    out_dir = root / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / "quad-data.json"
    out_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote {len(rows)} rows to {out_file}")


if __name__ == "__main__":
    main()
