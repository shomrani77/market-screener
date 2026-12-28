import json
import os
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _extract_market_rows(data: Any) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if isinstance(data, list):
        return [r for r in data if isinstance(r, dict)]
    if not isinstance(data, dict):
        return rows

    for key in ("rows", "candidates", "signals", "items", "data"):
        val = data.get(key)
        if isinstance(val, list):
            rows.extend(r for r in val if isinstance(r, dict))

    for mkt in ("sa", "us"):
        block = data.get(mkt)
        if isinstance(block, dict) and isinstance(block.get("rows"), list):
            for r in block["rows"]:
                if isinstance(r, dict):
                    item = dict(r)
                    item.setdefault("market", mkt.upper())
                    rows.append(item)
    return rows


def _load_json_rows(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []
    return _extract_market_rows(data)


def _fetch_yahoo_closed_candles(
    symbol: str, range_str: str = "6mo", interval: str = "1d"
) -> tuple[list[dict[str, float]], str | None]:
    url = (
        f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
        f"?range={range_str}&interval={interval}"
    )
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        return [], f"fetch_error:{type(exc).__name__}"

    result = (data.get("chart", {}).get("result") or [None])[0]
    if not result:
        return [], "empty_result"

    quote = (result.get("indicators", {}).get("quote") or [{}])[0]
    opens = quote.get("open") or []
    highs = quote.get("high") or []
    lows = quote.get("low") or []
    closes = quote.get("close") or []

    candles: list[dict[str, float]] = []
    for o, h, l, c in zip(opens, highs, lows, closes):
        if None in (o, h, l, c):
            continue
        candles.append(
            {
                "open": float(o),
                "high": float(h),
                "low": float(l),
                "close": float(c),
            }
        )

    closed = candles[:-1] if len(candles) > 1 else []
    if not closed:
        return [], "no_closed_candles"
    return closed, None


def _classify_sa_candle(candles: list[dict[str, float]]) -> str | None:
    if len(candles) < 2:
        return None
    prev_c = candles[-2]
    curr = candles[-1]

    o, h, l, c = curr["open"], curr["high"], curr["low"], curr["close"]
    rng = h - l
    if rng <= 0:
        return None

    if not (c > o and c > prev_c["close"]):
        return None

    body = c - o
    upper_wick = h - c
    lower_wick = o - l

    if (body / rng) >= 0.75 and (upper_wick / rng) <= 0.15 and (lower_wick / rng) <= 0.15:
        return "MARUBOZU"

    if lower_wick >= (2.0 * body) and (upper_wick / rng) <= 0.15:
        return "HAMMER"

    return None


def _is_sa_watch_candle(candles: list[dict[str, float]]) -> bool:
    if len(candles) < 2:
        return False
    prev_c = candles[-2]
    curr = candles[-1]
    rng = curr["high"] - curr["low"]
    if rng <= 0:
        return False
    upper_wick = curr["high"] - curr["close"]
    return (
        curr["close"] > curr["open"]
        and curr["close"] > prev_c["close"]
        and (upper_wick / rng) <= 0.35
    )


def _stoch_k(candles: list[dict[str, float]], period: int) -> float | None:
    if len(candles) < period:
        return None
    win = candles[-period:]
    hi = max(x["high"] for x in win)
    lo = min(x["low"] for x in win)
    if hi == lo:
        return 50.0
    return round(((win[-1]["close"] - lo) / (hi - lo)) * 100.0, 2)


def _compute_atr(candles: list[dict[str, float]], period: int = 14) -> float | None:
    if len(candles) < period + 1:
        return None
    trs: list[float] = []
    for i in range(1, len(candles)):
        curr = candles[i]
        prev_close = candles[i - 1]["close"]
        tr = max(
            curr["high"] - curr["low"],
            abs(curr["high"] - prev_close),
            abs(curr["low"] - prev_close),
        )
        trs.append(tr)
    if len(trs) < period:
        return None
    atr = sum(trs[-period:]) / period
    return round(atr, 4)


def _compute_trade_plan(
    candles: list[dict[str, float]], watch_status: str, price: float
) -> dict[str, Any]:
    atr = _compute_atr(candles, period=14)
    if atr is None or atr <= 0:
        atr = max(round(price * 0.025, 2), 0.05)

    curr = candles[-1]
    swing_low = min(c["low"] for c in candles[-5:]) if len(candles) >= 5 else curr["low"]

    if watch_status == "READY_REVERSAL":
        plan_type = "MARKET_OR_CLOSE_ENTRY"
        entry = round(price, 2)
        stop = round(min(swing_low - (0.35 * atr), entry - (1.25 * atr)), 2)
        risk = max(entry - stop, 0.05)
        tp1 = round(entry + (1.5 * risk), 2)
        tp2 = round(entry + (2.5 * risk), 2)
    else:
        plan_type = "CONDITIONAL_TRIGGER"
        entry = round(max(curr["high"] + 0.02, price + (0.35 * atr)), 2)
        stop = round(min(swing_low - (0.35 * atr), entry - (1.5 * atr)), 2)
        risk = max(entry - stop, 0.05)
        tp1 = round(entry + (1.5 * risk), 2)
        tp2 = round(entry + (2.5 * risk), 2)

    rr_tp1 = round((tp1 - entry) / max(entry - stop, 0.01), 2)
    return {
        "plan_type": plan_type,
        "entry": entry,
        "stop": stop,
        "tp1": tp1,
        "tp2": tp2,
        "rr_tp1": rr_tp1,
        "atr": round(atr, 2),
    }


def _detect_pattern(candles: list[dict[str, float]], side: str) -> str:
    if len(candles) < 5:
        return ""
    c_prev2, c_prev1, c_now = (
        candles[-3]["close"],
        candles[-2]["close"],
        candles[-1]["close"],
    )
    if side == "buy":
        if c_now > c_prev1 and c_prev1 >= c_prev2:
            return "HL"
        return "DIV" if c_now > c_prev2 else ""
    if c_now < c_prev1 and c_prev1 <= c_prev2:
        return "LH"
    return "DIV" if c_now < c_prev2 else ""


def _build_yahoo_watchlist_rows(
    workspace: Path, sa_deep_coil: bool, sa_strict_candle: bool
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    items = _load_json_rows(workspace / "data.json")
    yahoo_rows: list[dict[str, Any]] = []
    sa_watch_rows: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str]] = set()

    sa_diag: dict[str, Any] = {
        "total_sa_symbols": 0,
        "fetched_ok": 0,
        "short_history": 0,
        "fetch_errors": {},
        "failed_candle": 0,
        "failed_coil": 0,
        "ready_reversal_count": 0,
        "coil_watch_count": 0,
        "closest_candidates": [],
    }
    sa_snapshots: list[dict[str, Any]] = []

    for item in items:
        sym = str(
            item.get("sym") or item.get("symbol") or item.get("الرمز") or ""
        ).strip().upper()
        if not sym:
            continue

        market = str(
            item.get("market")
            or ("SA" if sym.endswith(".SR") or sym.isdigit() else "US")
        ).strip().upper()
        if market not in {"SA", "US"}:
            continue

        key = (market, sym)
        if key in seen_keys:
            continue
        seen_keys.add(key)

        if market == "SA":
            sa_diag["total_sa_symbols"] += 1

        yf_sym = f"{sym}.SR" if market == "SA" and not sym.endswith(".SR") else sym
        candles, err = _fetch_yahoo_closed_candles(yf_sym)
        if err:
            if market == "SA":
                sa_diag["fetch_errors"][err] = sa_diag["fetch_errors"].get(err, 0) + 1
            continue

        if len(candles) < 60:
            if market == "SA":
                sa_diag["short_history"] += 1
            continue

        if market == "SA":
            sa_diag["fetched_ok"] += 1

        s9 = _stoch_k(candles, 9)
        s14 = _stoch_k(candles, 14)
        s40 = _stoch_k(candles, 40)
        s60 = _stoch_k(candles, 60)
        if None in (s9, s14, s40, s60):
            continue

        candle_pattern: str | None = None
        if market == "SA":
            side = "buy"
            candle_pattern = _classify_sa_candle(candles)
            pattern = _detect_pattern(candles, side)
            name = str(item.get("الاسم") or item.get("name") or sym).strip()

            under_20_count = sum(1 for v in (s9, s14, s40, s60) if v < 20.0)
            avg_stoch = round((s9 + s14 + s40 + s60) / 4.0, 2)
            candle_ok = _is_sa_watch_candle(candles)
            coil_ok = under_20_count >= 3

            sa_snapshots.append(
                {
                    "sym": sym,
                    "name": name,
                    "avg_stoch": avg_stoch,
                    "under_20_count": under_20_count,
                    "candle_ok": candle_ok,
                    "stoch": [s9, s14, s40, s60],
                }
            )

            if not candle_ok:
                sa_diag["failed_candle"] += 1
            if not coil_ok:
                sa_diag["failed_coil"] += 1

            if coil_ok:
                if candle_ok:
                    watch_status = "READY_REVERSAL"
                    sa_diag["ready_reversal_count"] += 1
                else:
                    watch_status = "COIL_WATCH"
                    sa_diag["coil_watch_count"] += 1

                watch_tier = "DEEP_COIL" if under_20_count == 4 else "NEAR_COIL"
                last_close = round(candles[-1]["close"], 2)
                trade_plan = _compute_trade_plan(candles, watch_status, last_close)

                sa_watch_rows.append(
                    {
                        "market": "SA",
                        "side": "buy",
                        "sym": sym,
                        "name": name,
                        "tv": f"TADAWUL:{sym}",
                        "tf": "1D",
                        "price": last_close,
                        "stoch_9": s9,
                        "stoch_14": s14,
                        "stoch_40": s40,
                        "stoch_60": s60,
                        "avg_stoch": avg_stoch,
                        "under_20_count": under_20_count,
                        "candle_ok": candle_ok,
                        "watch_status": watch_status,
                        "watch_tier": watch_tier,
                        "pattern": pattern or "NONE",
                        "candle_pattern": candle_pattern or (
                            "GREEN_HIGHER_CLOSE" if candle_ok else "AWAITING_CONFIRMATION"
                        ),
                        "trade_plan": trade_plan,
                        "source": "yahoo_closed_sa_watch",
                        "is_closed": True,
                    }
                )

            if sa_strict_candle and candle_pattern is None:
                continue
        else:
            side = "buy" if s14 <= 20 else "sell"
            pattern = _detect_pattern(candles, side)
            name = str(item.get("الاسم") or item.get("name") or sym).strip()

        if not pattern:
            continue

        row: dict[str, Any] = {
            "market": market,
            "side": side,
            "sym": sym,
            "name": name,
            "tv": f"TADAWUL:{sym}" if market == "SA" else sym,
            "tf": "1D",
            "price": round(candles[-1]["close"], 2),
            "stoch_9": s9,
            "stoch_14": s14,
            "stoch_40": s40,
            "stoch_60": s60,
            "pattern": pattern,
            "source": "yahoo_closed_quad_core",
            "is_closed": True,
            "vvm_color": "na",
            "vvm_val": None,
        }
        if market == "SA":
            row["candle_pattern"] = candle_pattern or "NONE"
            row["sa_deep_coil"] = sa_deep_coil
        yahoo_rows.append(row)

    sa_watch_rows.sort(
        key=lambda r: (
            0 if r.get("candle_ok") else 1,
            -int(r.get("under_20_count", 0)),
            float(r.get("avg_stoch", 999.0)),
        )
    )
    sa_snapshots.sort(
        key=lambda r: (
            0 if r.get("candle_ok") else 1,
            -int(r.get("under_20_count", 0)),
            float(r.get("avg_stoch", 999.0)),
        )
    )
    sa_diag["closest_candidates"] = sa_snapshots[:5]
    return yahoo_rows, sa_watch_rows, sa_diag


def _load_candidate_rows(
    workspace: Path, sa_deep_coil: bool, sa_strict_candle: bool
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any], str]:
    merged: list[dict[str, Any]] = []
    sources: list[str] = []

    for rel in (
        "out/quad-candidates.json",
        "quad-candidates.json",
        "out/quad_signals.json",
    ):
        rows = _load_json_rows(workspace / rel)
        if rows:
            merged.extend(rows)
            sources.append(f"file:{rel}")

    feed_url = os.environ.get("QUAD_FEED_URL", "").strip()
    if feed_url:
        try:
            req = urllib.request.Request(feed_url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            rows = _extract_market_rows(data)
            if rows:
                merged.extend(rows)
                sources.append("url:QUAD_FEED_URL")
        except Exception:
            pass

    yahoo_rows, sa_watch_rows, sa_diag = _build_yahoo_watchlist_rows(
        workspace, sa_deep_coil=sa_deep_coil, sa_strict_candle=sa_strict_candle
    )
    if yahoo_rows:
        merged.extend(yahoo_rows)
        sources.append("yahoo_closed_watchlist")

    deduped: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for row in merged:
        market = str(row.get("market", "")).strip().upper()
        sym = str(
            row.get("sym") or row.get("symbol") or row.get("الرمز") or ""
        ).strip().upper()
        tf = str(row.get("tf", "1D")).strip().upper()
        if not market or not sym:
            continue
        key = (market, sym, tf)
        if key in seen:
            continue
        seen.add(key)
        item = dict(row)
        item["market"] = market
        item["sym"] = sym
        item["tf"] = tf
        deduped.append(item)

    return deduped, sa_watch_rows, sa_diag, "+".join(sources) if sources else "none"


def strict_quad_row(
    row: dict[str, Any],
    us_vvm_required: bool = True,
    sa_deep_coil: bool = True,
    sa_strict_candle: bool = True,
) -> dict[str, Any] | None:
    if not isinstance(row, dict) or row.get("is_closed") is not True:
        return None

    market = str(row.get("market", "")).strip().upper()
    side = str(row.get("side", "")).strip().lower()
    if market not in {"SA", "US"}:
        return None
    if market == "SA" and side != "buy":
        return None
    if market == "US" and side not in {"buy", "sell"}:
        return None

    pattern = str(row.get("pattern", "")).strip().upper()
    if side == "buy" and pattern not in {"HL", "DIV"}:
        return None
    if side == "sell" and pattern not in {"LH", "DIV"}:
        return None

    try:
        s9 = float(row["stoch_9"])
        s14 = float(row["stoch_14"])
        s40 = float(row["stoch_40"])
        s60 = float(row["stoch_60"])
    except Exception:
        return None

    if market == "SA":
        if sa_deep_coil:
            if not (s9 < 20.0 and s14 < 20.0 and s40 < 20.0 and s60 < 20.0):
                return None
        else:
            if not (s9 > 20.0 and s14 < 20.0 and s40 < 20.0 and s60 < 20.0):
                return None

        candle_pat = str(row.get("candle_pattern", "")).strip().upper()
        if sa_strict_candle and candle_pat not in {"MARUBOZU", "HAMMER"}:
            return None
    else:
        if side == "buy":
            if not (s9 > 20.0 and s14 < 20.0 and s40 < 20.0 and s60 < 20.0):
                return None
        else:
            if not (s9 < 80.0 and s14 > 80.0 and s40 > 80.0 and s60 > 80.0):
                return None

    out = dict(row)
    out["market"] = market
    out["side"] = side
    out["sym"] = str(row.get("sym", "")).strip().upper()
    out["pattern"] = pattern
    out["stoch_9"] = s9
    out["stoch_14"] = s14
    out["stoch_40"] = s40
    out["stoch_60"] = s60

    if market == "SA":
        out["quad_rule"] = (
            "sa_all4_lt_20_hammer_or_marubozu"
            if (sa_deep_coil and sa_strict_candle)
            else ("sa_all4_lt_20" if sa_deep_coil else "s9_gt_20_others_lt_20")
        )
        out["vvm_required"] = False
        out["vvm_check"] = "skipped_sa_manual_review"
        return out

    out["quad_rule"] = (
        "s9_gt_20_others_lt_20" if side == "buy" else "s9_lt_80_others_gt_80"
    )

    if not us_vvm_required:
        out["vvm_required"] = False
        out["vvm_check"] = "skipped_us_manual_review"
        out.setdefault("vvm_color", "na")
        out.setdefault("vvm_val", None)
        return out

    try:
        vvm_val = float(row.get("vvm_val"))
    except Exception:
        return None
    if not (12.0 <= vvm_val <= 30.0):
        return None

    vvm_color = str(row.get("vvm_color", "")).strip().lower()
    expected_color = "green" if side == "buy" else "red"
    if vvm_color != expected_color:
        return None

    out["vvm_required"] = True
    out["vvm_val"] = vvm_val
    out["vvm_color"] = vvm_color
    out["vvm_check"] = "strict_12_30"
    return out


def main() -> int:
    workspace = Path(os.environ.get("GITHUB_WORKSPACE", ".")).resolve()
    us_vvm_required = os.environ.get("US_VVM_REQUIRED", "1").strip() != "0"
    sa_deep_coil = os.environ.get("SA_DEEP_COIL", "1").strip() != "0"
    sa_strict_candle = os.environ.get("SA_STRICT_CANDLE", "1").strip() != "0"

    raw_rows, sa_watch_rows, sa_diag, src_label = _load_candidate_rows(
        workspace, sa_deep_coil=sa_deep_coil, sa_strict_candle=sa_strict_candle
    )

    filtered: list[dict[str, Any]] = []
    rejected = 0
    for row in raw_rows:
        checked = strict_quad_row(
            row,
            us_vvm_required=us_vvm_required,
            sa_deep_coil=sa_deep_coil,
            sa_strict_candle=sa_strict_candle,
        )
        if checked is not None:
            filtered.append(checked)
        else:
            rejected += 1

    out_dir = workspace / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    updated_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    out_path = out_dir / "quad-data.json"
    payload = {
        "updated_at": updated_at,
        "source": src_label,
        "quad_rule": (
            "sa: all4<20 + green hammer/marubozu | "
            "us_buy: s9>20 & s14,s40,s60<20 | us_sell: s9<80 & s14,s40,s60>80"
        ),
        "sa_vvm_required": False,
        "sa_deep_coil": sa_deep_coil,
        "sa_strict_candle": sa_strict_candle,
        "us_vvm_required": us_vvm_required,
        "rejected_count": rejected,
        "rows": filtered,
    }
    out_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    watch_path = out_dir / "quad-sa-watch.json"
    watch_payload = {
        "updated_at": updated_at,
        "market": "SA",
        "rule": "coil_watch: under_20_count>=3 (READY_REVERSAL if candle_ok else COIL_WATCH)",
        "count": len(sa_watch_rows),
        "scanned_sa": sa_diag["total_sa_symbols"],
        "diagnostics": sa_diag,
        "top_candidates": sa_watch_rows[:5],
        "rows": sa_watch_rows,
    }
    watch_path.write_text(
        json.dumps(watch_payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    print(
        f"Wrote {len(filtered)} Quad rows and {len(sa_watch_rows)} SA watch rows "
        f"(ready={sa_diag['ready_reversal_count']}, coil_watch={sa_diag['coil_watch_count']}, "
        f"rejected={rejected}, source={src_label}) to {out_path}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
