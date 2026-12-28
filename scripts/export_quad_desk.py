from __future__ import annotations

import json
import os
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def strict_quad_row(row: dict[str, Any]) -> dict[str, Any] | None:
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

    try:
        s9 = float(row["stoch_9"])
        s14 = float(row["stoch_14"])
        s40 = float(row["stoch_40"])
        s60 = float(row["stoch_60"])
    except (KeyError, TypeError, ValueError):
        return None

    pattern = str(row.get("pattern", "")).upper().strip()
    if side == "buy":
        if not (s14 < 20 and s40 < 20 and s60 < 20 and s9 >= 20):
            return None
        if pattern not in ("HL", "DIV"):
            return None
    else:
        if not (s14 > 80 and s40 > 80 and s60 > 80 and s9 <= 80):
            return None
        if pattern not in ("LH", "DIV"):
            return None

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

    cleaned = dict(row)
    cleaned["quad_ok"] = True
    return cleaned


def _load_candidate_rows(workspace: Path) -> list[dict[str, Any]]:
    candidates: list[Path] = [
        workspace / "out" / "quad-candidates.json",
        workspace / "quad-candidates.json",
    ]
    for path in candidates:
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, list):
                    return [r for r in data if isinstance(r, dict)]
                if isinstance(data, dict) and isinstance(data.get("rows"), list):
                    return [r for r in data["rows"] if isinstance(r, dict)]
            except Exception:
                pass

    feed_url = os.environ.get("QUAD_FEED_URL", "").strip()
    if feed_url:
        try:
            with urllib.request.urlopen(feed_url, timeout=15) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                if isinstance(data, list):
                    return [r for r in data if isinstance(r, dict)]
                if isinstance(data, dict) and isinstance(data.get("rows"), list):
                    return [r for r in data["rows"] if isinstance(r, dict)]
        except Exception:
            pass

    return []


def main() -> int:
    workspace = Path(os.environ.get("GITHUB_WORKSPACE", ".")).resolve()
    auto_scan = os.environ.get("QUAD_AUTO_SCAN", "0").strip() == "1"

    raw_rows = _load_candidate_rows(workspace) if not auto_scan else []
    filtered: list[dict[str, Any]] = []
    for row in raw_rows:
        checked = strict_quad_row(row)
        if checked is not None:
            filtered.append(checked)

    out_path = workspace / "out" / "quad-data.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": "tradingview_closed_strict",
        "rows": filtered,
    }
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote {len(filtered)} strict Quad rows to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
