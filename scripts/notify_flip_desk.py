import html
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any


def _load_json(path: Path) -> Any:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _extract_rows(data: Any) -> list[dict[str, Any]]:
    if isinstance(data, list):
        return [r for r in data if isinstance(r, dict)]
    if not isinstance(data, dict):
        return []

    rows: list[dict[str, Any]] = []
    for key in ("rows", "candidates", "signals", "items", "data"):
        val = data.get(key)
        if isinstance(val, list):
            rows.extend(r for r in val if isinstance(r, dict))
    return rows


def _count_market_rows(data: Any, market: str) -> int:
    target = market.strip().upper()
    if isinstance(data, dict):
        block = data.get(target.lower()) or data.get(target)
        if isinstance(block, dict):
            block_rows = _extract_rows(block)
            if block_rows:
                return len(block_rows)
        specific_key = f"{target.lower()}_rows"
        if isinstance(data.get(specific_key), list):
            return len(data[specific_key])

    rows = _extract_rows(data)
    if not rows:
        return 0

    matched = [
        r
        for r in rows
        if str(r.get("market") or r.get("exchange") or "").strip().upper()
        in ({target, "TADAWUL"} if target == "SA" else {target})
    ]
    return len(matched)


def _search_roots(workspace: Path, extra_dir: Path | None) -> list[Path]:
    roots: list[Path] = []
    for p in (
        workspace,
        workspace / "market-screener",
        extra_dir,
        Path("/tmp/flip-desk-repo"),
    ):
        if p is not None and p not in roots:
            roots.append(p)
    return roots


def _find_json_with_path(roots: list[Path], *rel_paths: str) -> tuple[Any, Path | None]:
    for root in roots:
        for rel in rel_paths:
            candidate = root / rel
            loaded = _load_json(candidate)
            if loaded is not None:
                return loaded, candidate
    return None, None


def _find_json(roots: list[Path], *rel_paths: str) -> Any:
    loaded, _ = _find_json_with_path(roots, *rel_paths)
    return loaded


def _resolve_desk_counts(roots: list[Path]) -> tuple[int, int, int, dict[str, str]]:
    desk_data, desk_path = _find_json_with_path(roots, "data.json", "out/data.json")
    us_count = _count_market_rows(desk_data, "US")
    sa_count = _count_market_rows(desk_data, "SA")

    quad_data, quad_path = _find_json_with_path(roots, "out/quad-data.json", "quad-data.json")
    quad_count = len(_extract_rows(quad_data))

    def _env_override(name: str, default: int) -> int:
        raw = os.environ.get(name, "").strip()
        if raw == "":
            return default
        try:
            return int(float(raw))
        except Exception:
            return default

    sources = {
        "desk_json": str(desk_path) if desk_path else "NONE",
        "quad_json": str(quad_path) if quad_path else "NONE",
    }

    return (
        _env_override("US_COUNT", us_count),
        _env_override("SA_COUNT", sa_count),
        _env_override("QUAD_COUNT", quad_count),
        sources,
    )


def _horse_badge(row: dict[str, Any], idx: int) -> str:
    rank_icons = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣"]
    rank = rank_icons[idx] if idx < len(rank_icons) else "•"

    status = str(row.get("watch_status", "")).upper()
    tier = str(row.get("watch_tier", "")).upper()
    avg = float(row.get("avg_stoch", 999.0))
    under20 = int(row.get("under_20_count", 0))
    sym = html.escape(str(row.get("sym", "")).strip())
    name = html.escape(str(row.get("name", sym)).strip())
    price = html.escape(str(row.get("price", "-")))

    if status == "READY_REVERSAL":
        icon = "🚀🚀"
    elif tier == "DEEP_COIL" and avg <= 5.0:
        icon = "🚀"
    elif tier == "DEEP_COIL":
        icon = "⚡"
    else:
        icon = "👀"

    plan = row.get("trade_plan") if isinstance(row.get("trade_plan"), dict) else {}
    plan_line = ""
    if plan:
        label = "تفعيل" if plan.get("plan_type") == "CONDITIONAL_TRIGGER" else "دخول"
        entry = html.escape(str(plan.get("entry", "-")))
        stop = html.escape(str(plan.get("stop", "-")))
        tp1 = html.escape(str(plan.get("tp1", "-")))
        tp2 = html.escape(str(plan.get("tp2", "-")))
        rr = plan.get("rr_tp1")
        rr_tag = f" | R:R <code>1:{html.escape(str(rr))}</code>" if rr is not None else ""
        plan_line = (
            f"\n   ↳ {label}: <code>{entry}</code> | "
            f"🛑 وقف: <code>{stop}</code> | "
            f"💰 أهداف: <code>{tp1}</code> / <code>{tp2}</code>{rr_tag}"
        )

    return (
        f"{rank} {icon} <b>{sym}</b> — {name} | "
        f"<code>{html.escape(tier)} {under20}/4</code> | "
        f"avg: <code>{avg}</code> | {price}{plan_line}"
    )


def _build_message(workspace: Path, extra_dir: Path | None) -> tuple[str, dict[str, Any]]:
    roots = _search_roots(workspace, extra_dir)
    us_count, sa_count, quad_count, sources = _resolve_desk_counts(roots)

    sa_watch, watch_path = _find_json_with_path(roots, "out/quad-sa-watch.json", "quad-sa-watch.json")
    if not isinstance(sa_watch, dict):
        sa_watch = {}

    sources["sa_watch_json"] = str(watch_path) if watch_path else "NONE"

    watch_rows = sa_watch.get("top_candidates") or sa_watch.get("rows") or []
    if not isinstance(watch_rows, list):
        watch_rows = []

    watch_count = len(watch_rows)
    ready_count = sum(
        1 for r in watch_rows if isinstance(r, dict) and r.get("watch_status") == "READY_REVERSAL"
    )
    has_trade_plan_count = sum(
        1
        for r in watch_rows
        if isinstance(r, dict) and isinstance(r.get("trade_plan"), dict) and r.get("trade_plan")
    )

    sa_watch_tag = f" (🐎 {watch_count} مراقبة)" if watch_count > 0 else ""

    lines = [
        "⚡ <b>Flip Desk Updated</b> — الرادار جاهز!",
        "━━━━━━━━━━━━━━━━━━━━",
        f"🇺🇸 US Desk: <b>{us_count}</b>",
        f"🇸🇦 TASI Desk: <b>{sa_count}</b>{sa_watch_tag}",
        f"🎯 Quad + VVM الصارم: <b>{quad_count}</b>",
        "",
    ]

    if watch_rows:
        if ready_count > 0:
            lines.append("🚀🚀 <b>خيول سعودية جاهزة (انضغاط + تأكيد شمعة):</b>")
        else:
            lines.append("🐎🔥 <b>أقوى خيول المراقبة SA (بانتظار شمعة تأكيد):</b>")

        for idx, row in enumerate(watch_rows[:5]):
            if isinstance(row, dict):
                lines.append(_horse_badge(row, idx))
    else:
        lines.append("💤 لا توجد خيول سعودية في منطقة الانضغاط حالياً.")

    lines.extend(
        [
            "━━━━━━━━━━━━━━━━━━━━",
            "🔗 <b>الروابط السريعة:</b>",
            '• US Desk: <a href="https://shomrani77.github.io/flip-desk/">flip-desk</a>',
            '• TASI Desk: <a href="https://shomrani77.github.io/flip-desk/sa.html">sa.html</a>',
            '• Quad Radar: <a href="https://shomrani77.github.io/flip-desk/quad.html">quad.html</a>',
            '• SA Watch JSON: <a href="https://shomrani77.github.io/flip-desk/quad-sa-watch.json">quad-sa-watch.json</a>',
        ]
    )

    debug_info = {
        "roots": [str(r) for r in roots],
        "sources": sources,
        "counts": {"us": us_count, "sa": sa_count, "quad": quad_count, "sa_watch": watch_count},
        "trade_plan_rows": has_trade_plan_count,
    }
    return "\n".join(lines), debug_info


def _send_telegram(token: str, chat_id: str, text: str) -> None:
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = urllib.parse.urlencode(
        {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": "true",
        }
    ).encode("utf-8")
    req = urllib.request.Request(url, data=payload, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            print(f"Telegram API response: {body}")
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Telegram HTTP {exc.code}: {err_body}") from exc


def main() -> int:
    workspace = Path(os.environ.get("GITHUB_WORKSPACE", ".")).resolve()
    extra_dir = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 and sys.argv[1].strip() else None

    token = (
        os.environ.get("TELEGRAM_BOT_TOKEN")
        or os.environ.get("TG_TOKEN")
        or ""
    ).strip()
    chat_id = (
        os.environ.get("TELEGRAM_CHAT_ID")
        or os.environ.get("TG_CHAT_ID")
        or ""
    ).strip()

    msg, debug_info = _build_message(workspace, extra_dir)
    print(f"[debug] {json.dumps(debug_info, ensure_ascii=False)}")
    print(msg)

    if not token or not chat_id:
        print("Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID; skipped sending.")
        return 0

    _send_telegram(token, chat_id, msg)
    print("Telegram notification sent successfully.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
