import json
from datetime import datetime, timezone
from pathlib import Path

NYSE_SYMBOLS = {
    "PBF",
    "FIS",
    "KSS",
    "MRP",
    "BHF",
    "KEP",
    "TAP",
    "PBR",
    "ZIM",
    "M",
    "AA",
    "DIS",
    "BAC",
    "JPM",
}


def normalize_row(r: dict, market: str) -> dict | None:
    sym = str(r.get("sym") or r.get("symbol") or r.get("الرمز") or "").strip().upper()
    if not sym or sym.isdigit():
        return None

    try:
        price = float(r.get("price") or r.get("السعر") or r.get("close") or 0)
    except (TypeError, ValueError):
        price = 0.0

    try:
        chg = float(
            r.get("chg")
            or r.get("change")
            or r.get("التغير %")
            or r.get("التغير")
            or 0
        )
    except (TypeError, ValueError):
        chg = 0.0

    try:
        rvol = float(r.get("rvol") or r.get("RVOL") or 1.0)
    except (TypeError, ValueError):
        rvol = 1.0

    try:
        atr = float(
            r.get("atr") or r.get("ATR") or round(max(price * 0.02, 0.05), 3)
        )
    except (TypeError, ValueError):
        atr = 0.10

    is_crypto = sym.endswith("USDT") or market == "crypto"
    if r.get("tv"):
        tv = str(r["tv"])
    elif is_crypto:
        tv = f"BINANCE:{sym}"
    elif sym in NYSE_SYMBOLS:
        tv = f"NYSE:{sym}"
    else:
        tv = sym

    return {
        "sym": sym,
        "tv": tv,
        "price": price,
        "chg": chg,
        "rvol": rvol,
        "vwap": bool(r.get("vwap", False)),
        "ema": bool(r.get("ema", False)),
        "atr": atr,
    }


def main() -> None:
    src_path = Path("data.json")
    symbols: list[dict] = []
    sa_rows: list[dict] = []

    if src_path.exists():
        raw = json.loads(src_path.read_text(encoding="utf-8"))

        # 1) الأمريكي والكريبتو فقط لصفحة flip-desk
        for market in ("us", "crypto"):
            section = raw.get(market)
            if isinstance(section, dict) and isinstance(section.get("rows"), list):
                for row in section["rows"]:
                    item = normalize_row(row, market)
                    if item:
                        symbols.append(item)

        if not symbols and isinstance(raw.get("symbols"), list):
            for row in raw["symbols"]:
                item = normalize_row(row, "us")
                if item:
                    symbols.append(item)

        # 2) السوق السعودي (تاسي) لصفحة sa.html المستقلة
        sa_section = raw.get("sa")
        if isinstance(sa_section, dict) and isinstance(sa_section.get("rows"), list):
            sa_rows = sa_section["rows"]

    symbols = symbols[:25]
    now_iso = datetime.now(timezone.utc).isoformat()

    out_dir = Path("out")
    out_dir.mkdir(parents=True, exist_ok=True)

    payload = {
        "updated_at": now_iso,
        "source": "market-screener",
        "symbols": symbols,
    }
    (out_dir / "data.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    sa_payload = {
        "updated_at": now_iso,
        "source": "market-screener",
        "rows": sa_rows,
    }
    (out_dir / "sa-data.json").write_text(
        json.dumps(sa_payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
