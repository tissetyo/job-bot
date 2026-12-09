#!/bin/sh
# Jalur terminal: ambil loker, susun antrean, kirim. Tanpa argumen = pratinjau (tidak ada yang terkirim).
# Untuk kirim sungguhan: sh run.sh --live
# Jadwal harian lebih baik lewat panel (sh panel.sh start); file ini untuk cron atau sekali-sekali.
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
cd "$(dirname "$0")" || exit 1
mkdir -p log
MODE="${1:---dry}"
{
  echo "=== $(date '+%F %T') ==="
  python3 ../loker.py pull
  python3 -c '
import json, subprocess, sys
try:
    c = json.load(open("../config.json", encoding="utf-8"))
except Exception:
    c = {}
cmd = [
    sys.executable, "../loker.py", "queue",
    "--query", str(c.get("query", "developer")),
    "--limit", str(c.get("limit", 3)),
    "--min-score", str(c.get("minScore", 40)),
    "--max-age-h", str(c.get("maxAgeH", 336)),
]
if c.get("remoteOnly"):
    cmd.append("--remote-only")
raise SystemExit(subprocess.call(cmd))
'
  node send.mjs "$MODE"
} >> log/bot.log 2>&1
