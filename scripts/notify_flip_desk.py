import json
import os
import sys
import urllib.parse
import urllib.request
from pathlib import Path

LIST_KEYS = (
    "rows",
    "items",
    "stocks",
    "signals",
    "data",
    "tickers",
    "watchlist",
    "candidates",
    "results",
    "entries",
    "symbols",
)


def count_rows(path: Path) -> int:
    if not path.exists():
        return 0
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return 0

    def _extract(obj) -> int:
        if isinstance(obj, list):
            return len(obj)
        if isinstance(obj, dict):
            for key in LIST_KEYS:
                val = obj.get(key)
                if isinstance(val, list):
                    return len(val)
            for sub_key in ("us", "equity", "equities", "feed", "payload"):
                sub_val = obj.get(sub_key)
                if isinstance(sub_val, (dict, list)):
                    n = _extract(sub_val)
                    if n > 0:
                        return n
        return 0

    return _extract(data)


def main() -> int:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        print("Telegram credentials not set; skipping notification.")
        return 0

    repo_dir = Path(sys.argv[1] if len(sys.argv) > 1 else "/tmp/flip-desk-repo")
    us_count = count_rows(repo_dir / "data.json")
    sa_count = count_rows(repo_dir / "sa-data.json")
    quad_count = count_rows(repo_dir / "quad-data.json")

    message = (
        "Flip Desk Updated\n"
        f"- US Desk ({us_count}): https://shomrani77.github.io/flip-desk/\n"
        f"- TASI Desk ({sa_count}): https://shomrani77.github.io/flip-desk/sa.html\n"
        f"- Quad + VVM ({quad_count}): https://shomrani77.github.io/flip-desk/quad.html"
    )

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = urllib.parse.urlencode(
        {
            "chat_id": chat_id,
            "text": message,
            "disable_web_page_preview": "true",
        }
    ).encode("utf-8")

    request = urllib.request.Request(url, data=payload, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=15) as resp:
            resp.read()
    except Exception as exc:
        print(f"Telegram notification failed: {exc}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
