import json
from datetime import datetime, timezone
from pathlib import Path


def build_payload(rows: list[dict]) -> dict:
    symbols = []
    for r in rows:
        sym = str(r["sym"]).strip().upper()
        is_crypto = sym.endswith("USDT")
        symbols.append({
            "sym": sym,
            "tv": r.get("tv") or (f"BINANCE:{sym}" if is_crypto else f"NASDAQ:{sym}"),
            "price": float(r["price"]),
            "chg": float(r.get("chg", 0.0)),
            "rvol": float(r.get("rvol", 1.0)),
            "vwap": bool(r.get("vwap", False)),
            "ema": bool(r.get("ema", False)),
            "atr": float(r.get("atr", 0.10)),
        })
    return {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "source": "market-screener",
        "symbols": symbols,
    }


def main() -> None:
    # مخرجات مبدئية متوافقة مع flip-desk؛ لاحقاً نربطها بملف CSV/JSON أو دالة الماسح لديك
    sample_rows = [
        {"sym": "CMRC", "tv": "NASDAQ:CMRC", "price": 4.16, "chg": 28.0, "rvol": 41.3, "vwap": True, "ema": True, "atr": 0.14},
        {"sym": "NUCL", "tv": "NASDAQ:NUCL", "price": 3.54, "chg": 48.12, "rvol": 12.1, "vwap": True, "ema": True, "atr": 0.12},
        {"sym": "BTCUSDT", "tv": "BINANCE:BTCUSDT", "price": 49382, "chg": 1.2, "rvol": 1.4, "vwap": False, "ema": False, "atr": 180},
    ]
    out_path = Path("out/data.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(build_payload(sample_rows), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
