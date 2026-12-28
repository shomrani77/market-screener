name: Update Flip Desk Data

on:
  workflow_dispatch:
  schedule:
    - cron: "*/30 6-12 * * 0-4"
    - cron: "*/30 14-21 * * 1-5"

permissions:
  contents: read

jobs:
  update-desk:
    runs-on: ubuntu-latest
    steps:
      - name: Checkout market-screener
        uses: actions/checkout@v4

      - name: Setup Python
        uses: actions/setup-python@v5
        with:
          python-version: "3.11"

      - name: Export desk feeds
        env:
          GITHUB_WORKSPACE: ${{ github.workspace }}
          QUAD_AUTO_SCAN: "1"
        run: |
          mkdir -p out
          python scripts/export_flip_desk.py || true
          python scripts/export_quad_desk.py

      - name: Push feeds to flip-desk and notify Telegram
        env:
          FLIP_DESK_TOKEN: ${{ secrets.FLIP_DESK_TOKEN }}
          TELEGRAM_BOT_TOKEN: ${{ secrets.TELEGRAM_BOT_TOKEN }}
          TELEGRAM_CHAT_ID: ${{ secrets.TELEGRAM_CHAT_ID }}
        run: |
          if [ -z "$FLIP_DESK_TOKEN" ]; then
            echo "Missing FLIP_DESK_TOKEN secret"
            exit 1
          fi

          rm -rf /tmp/flip-desk-repo
          git clone "https://x-access-token:${FLIP_DESK_TOKEN}@github.com/shomrani77/flip-desk.git" /tmp/flip-desk-repo

          cp out/data.json /tmp/flip-desk-repo/data.json 2>/dev/null || true
          cp out/sa-data.json /tmp/flip-desk-repo/sa-data.json 2>/dev/null || true
          cp out/quad-data.json /tmp/flip-desk-repo/quad-data.json

          cd /tmp/flip-desk-repo
          git config user.name "github-actions[bot]"
          git config user.email "41898282+github-actions[bot]@users.noreply.github.com"

          git add data.json sa-data.json quad-data.json 2>/dev/null || git add quad-data.json
          if git diff --staged --quiet; then
            echo "No changes to push"
            exit 0
          fi

          git commit -m "chore: update desk feeds including quad-data.json"
          git push origin main

          python "${GITHUB_WORKSPACE}/scripts/notify_flip_desk.py" /tmp/flip-desk-repo
