import json
import os
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any


def _load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _count_rows(data: dict[str, Any], *keys: str) -> int:
    for k in keys:
        val = data.get(k)
        if isinstance(val, list):
            return len(val)
    return 0


def _horse_badge(row: dict[str, Any], idx: int) -> str:
    rank_icons = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣"]
    rank = rank_icons[idx] if idx < len(rank_icons) else f"•"

    status = str(row.get("watch_status", "")).upper()
    tier = str(row.get("watch_tier", "")).upper()
    avg = float(row.get("avg_stoch", 999.0))
    under20 = int(row.get("under_20_count", 0))
    sym = str(row.get("sym", "")).strip()
    name = str(row.get("name", sym)).strip()
    price = row.get("price", "-")

    if status == "READY_REVERSAL":
        icon = "🚀🚀"
    elif tier == "DEEP_COIL" and avg <= 5.0:
        icon = "🚀"
    elif tier == "DEEP_COIL":
        icon = "⚡"
    else:
        icon = "👀"

    return f"{rank} {icon} *{sym}* — {name} | `{tier} {under20}/4` | avg: `{avg}` | {price}"


def _build_message(workspace: Path) -> str:
    # قراءة ملفات المخرجات الرئيسية
    us_data = _load_json(workspace / "out" / "data.json")
    if not us_data:
        us_data = _load_json(workspace / "data.json")
    quad_data = _load_json(workspace / "out" / "quad-data.json")
    sa_watch = _load_json(workspace / "out" / "quad-sa-watch.json")

    us_count = _count_rows(us_data, "us_rows", "rows")
    sa_count = _count_rows(us_data, "sa_rows", "rows")
    quad_count = _count_rows(quad_data, "rows")

    # في حال كان التمرير من env متاحاً يأخذ الأولوية
    us_count = int(os.environ.get("US_COUNT", us_count) or 0)
    sa_count = int(os.environ.get("SA_COUNT", sa_count) or 0)
    quad_count = int(os.environ.get("QUAD_COUNT", quad_count) or 0)

    watch_rows = sa_watch.get("top_candidates") or sa_watch.get("rows") or []
    ready_count = sum(1 for r in watch_rows if r.get("watch_status") == "READY_REVERSAL")

    lines = [
        "⚡ *Flip Desk Updated* — الرادار جاهز!",
        "━━━━━━━━━━━━━━━━━━━━",
        f"🇺🇸 US Desk: *{us_count}*",
        f"🇸🇦 TASI Desk: *{sa_count}*",
        f"🎯 Quad + VVM الصارم: *{quad_count}*",
        "",
    ]

    if watch_rows:
        if ready_count > 0:
            lines.append("🚀🚀 *خيول سعودية جاهزة (انضغاط + تأكيد شمعة):*")
        else:
            lines.append("🐎🔥 *أقوى خيول المراقبة SA (بانتظار شمعة تأكيد):*")

        for idx, row in enumerate(watch_rows[:5]):
            lines.append(_horse_badge(row, idx))
    else:
        lines.append("💤 لا توجد خيول سعودية في منطقة الانضغاط حالياً.")

    lines.extend(
        [
            "━━━━━━━━━━━━━━━━━━━━",
            "🔗 *الروابط السريعة:*",
            "• US Desk: https://shomrani77.github.io/flip-desk/",
            "• TASI Desk: https://shomrani77.github.io/flip-desk/sa.html",
            "• Quad Radar: https://shomrani77.github.io/flip-desk/quad.html",
        ]
    )
    return "\n".join(lines)


def _send_telegram(token: str, chat_id: str, text: str) -> None:
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = urllib.parse.urlencode(
        {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "Markdown",
            "disable_web_page_preview": "true",
        }
    ).encode("utf-8")
    req = urllib.request.Request(url, data=payload, method="POST")
    with urllib.request.urlopen(req, timeout=20) as resp:
        resp.read()


def main() -> int:
    workspace = Path(os.environ.get("GITHUB_WORKSPACE", ".")).resolve()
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

    msg = _build_message(workspace)
    print(msg)

    if not token or not chat_id:
        print("Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID; skipped sending.")
        return 0

    _send_telegram(token, chat_id, msg)
    print("Telegram notification sent successfully.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
