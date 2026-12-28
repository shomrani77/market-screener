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


def normalize_row(row: dict) -> dict | None:
    market = str(row.get("market", "")).strip().lower()
    sym = str(row.get("sym", row.get("symbol", ""))).strip().upper()
    if market not in ("sa", "us") or not sym:
        return None

    tv = row.get("tv") or (f"TADAWUL:{sym}" if market == "sa" else sym)
    tf = str(row.get("tf") or ("1D" if market == "sa" else "5m"))
    price = row.get("price")

    quad_ok = bool(row.get("quad_ok", False))
    vvm_color = str(row.get("vvm_color", "neutral")).strip().lower()
    if vvm_color not in ("green", "red", "neutral"):
        vvm_color = "neutral"

    vvm_val_raw = row.get("vvm_val")
    try:
        vvm_val = round(float(vvm_val_raw), 2) if vvm_val_raw is not None else None
    except (TypeError, ValueError):
        vvm_val = None

    return {
        "market": market,
        "sym": sym,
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
        for key in ("rows", "items", "stocks", "data"):
            val = payload.get(key)
            if isinstance(val, list):
                return val
    return []


def main():
    root = Path(os.getenv("GITHUB_WORKSPACE", ".")).resolve()

    # 1) قراءة إشارات TradingView/Webhook إن وُجدت
    signals_data = load_json_safe(root / "out" / "quad_signals.json", {})
    if not signals_data:
        signals_data = load_json_safe(root / "quad_signals.json", {})
    raw_rows = extract_rows(signals_data)

    rows = []
    if raw_rows:
        for r in raw_rows:
            if isinstance(r, dict):
                norm = normalize_row(r)
                if norm:
                    rows.append(norm)
    else:
        # 2) تغذية احتياطية من sa-data.json و data.json
        sa_data = load_json_safe(root / "out" / "sa-data.json", {}) or load_json_safe(root / "sa-data.json", {})
        us_data = load_json_safe(root / "out" / "data.json", {}) or load_json_safe(root / "data.json", {})

        # إذا كان data.json يحتوي على قسم "sa"
        sa_rows = extract_rows(sa_data)
        if not sa_rows and isinstance(us_data, dict) and isinstance(us_data.get("sa"), list):
            sa_rows = us_data["sa"]

        for item in sa_rows[:5]:
            if not isinstance(item, dict):
                continue
            sym = item.get("sym") or item.get("symbol") or item.get("code")
            norm = normalize_row({
                "market": "sa",
                "sym": sym,
                "tv": f"TADAWUL:{sym}" if sym else None,
                "tf": "1D",
                "price": item.get("price"),
                "quad_ok": False,
                "vvm_color": "neutral",
                "vvm_val": None,
            })
            if norm:
                rows.append(norm)

        us_rows = extract_rows(us_data)
        for item in us_rows[:5]:
            if not isinstance(item, dict):
                continue
            sym = item.get("sym") or item.get("symbol")
            norm = normalize_row({
                "market": "us",
                "sym": sym,
                "tv": item.get("tv") or sym,
                "tf": "5m",
                "price": item.get("price"),
                "quad_ok": False,
                "vvm_color": "neutral",
                "vvm_val": None,
            })
            if norm:
                rows.append(norm)

    payload = {
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": "quad_signals.json" if raw_rows else "fallback_screener",
        "rows": rows,
    }

    out_dir = root / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / "quad-data.json"
    out_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote {len(rows)} rows to {out_file}")


if __name__ == "__main__":
    main()
