import json
from datetime import datetime, timezone
from pathlib import Path


def normalize_row(r: dict, market: str) -> dict | None:
    sym = str(r.get("sym") or r.get("symbol") or r.get("الرمز") or "").strip().upper()
    if not sym:
        return None

    price_raw = r.get("price") or r.get("السعر") or r.get("close") or 0
    try:
        price = float(price_raw)
    except (TypeError, ValueError):
        price = 0.0

    chg_raw = r.get("chg") or r.get("change") or r.get("التغير %") or r.get("التغير") or 0
    try:
        chg = float(chg_raw)
    except (TypeError, ValueError):
        chg = 0.0

    rvol_raw = r.get("rvol") or r.get("RVOL") or 1.0
    try:
        rvol = float(rvol_raw)
    except (TypeError, ValueError):
        rvol = 1.0

    atr_raw = r.get("atr") or r.get("ATR") or round(max(price * 0.02, 0.05), 3)
    try:
        atr = float(atr_raw)
    except (TypeError, ValueError):
        atr = 0.10

    is_crypto = sym.endswith("USDT") or market == "crypto"
    if r.get("tv"):
        tv = str(r["tv"])
    elif is_crypto:
        tv = f"BINANCE:{sym}"
    elif market == "sa" or sym.isdigit():
        tv = f"TADAWUL:{sym}"
    else:
        tv = f"NASDAQ:{sym}"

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

    if src_path.exists():
        raw = json.loads(src_path.read_text(encoding="utf-8"))
        # قراءة الأقسام المتاحة بالترتيب المفضل (أمريكي -> كريبتو -> سعودي)
        for market in ("us", "crypto", "sa"):
            section = raw.get(market)
            if isinstance(section, dict) and isinstance(section.get("rows"), list):
                for row in section["rows"]:
                    item = normalize_row(row, market)
                    if item:
                        symbols.append(item)

        # في حال كان الملف يحتوي مباشرة على قائمة symbols
        if not symbols and isinstance(raw.get("symbols"), list):
            for row in raw["symbols"]:
                item = normalize_row(row, "us")
                if item:
                    symbols.append(item)

    # إبقاء أول 25 سهماً كحد أقصى حتى لا يزدحم جدول التداول
    symbols = symbols[:25]

    payload = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "source": "market-screener",
        "symbols": symbols,
    }
    out_path = Path("out/data.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
