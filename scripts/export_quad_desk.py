def strict_quad_row(row: dict) -> dict | None:
    # 1) رفض أي صف قادم من fallback أو بدون إغلاق مؤكد
    source = str(row.get("source", "")).lower()
    if "fallback" in source or "yahoo" in source:
        return None
    if row.get("is_closed") is False or row.get("bar_closed") is False:
        return None

    market = str(row.get("market", "")).upper().strip()
    side = str(row.get("side", "")).lower().strip()

    if market == "SA" and side != "buy":
        return None
    if market == "US" and side not in ("buy", "sell"):
        return None
    if market not in ("SA", "US"):
        return None

    # 2) قراءة الستوكاستيك (9 / 14 / 40 / 60)
    try:
        s9 = float(row["stoch_9"])
        s14 = float(row["stoch_14"])
        s40 = float(row["stoch_40"])
        s60 = float(row["stoch_60"])
    except (KeyError, TypeError, ValueError):
        return None

    # 3) فحص الشروط الصارمة عند الإغلاق
    pattern = str(row.get("pattern", "")).upper().strip()
    if side == "buy":
        if not (s14 < 20 and s40 < 20 and s60 < 20 and s9 >= 20):
            return None
        if pattern not in ("HL", "DIV"):
            return None
    else:  # sell (US only)
        if not (s14 > 80 and s40 > 80 and s60 > 80 and s9 <= 80):
            return None
        if pattern not in ("LH", "DIV"):
            return None

    # 4) VVM الصارم (12 - 30) وتطابق الاتجاه
    try:
        vvm_val = float(row["vvm_val"])
    except (KeyError, TypeError, ValueError):
        return None
    if not (12.0 <= vvm_val <= 30.0):
        return None

    vvm_color = str(row.get("vvm_color", "")).lower().strip()
    if side == "buy" and vvm_color != "green":
        return None
    if side == "sell" and vvm_color != "red":
        return None

    row["quad_ok"] = True
    return row
