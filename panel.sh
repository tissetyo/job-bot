#!/bin/sh
# Nyalakan/matiin panel loker. sh panel.sh start|stop|restart|status|open
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
DIR="$(cd "$(dirname "$0")" && pwd)"
PIDF="$DIR/panel.pid"
URL="http://127.0.0.1:$(python3 -c "import json;print(json.load(open('$DIR/config.json')).get('port',8765))" 2>/dev/null || echo 8765)"

alive() { [ -f "$PIDF" ] && kill -0 "$(cat "$PIDF" 2>/dev/null)" 2>/dev/null; }

case "$1" in
  start)
    if alive; then echo "sudah jalan: $URL"; exit 0; fi
    rm -f "$PIDF"
    mkdir -p "$DIR/log"
    nohup python3 "$DIR/panel.py" --no-browser >> "$DIR/log/panel.out" 2>&1 &
    echo $! > "$PIDF"
    i=0
    until curl -s -o /dev/null "$URL/api/state"; do
      if ! alive; then
        echo "panel berhenti mendadak, lihat log/panel.out"
        tail -10 "$DIR/log/panel.out"
        rm -f "$PIDF"
        exit 1
      fi
      i=$((i+1)); [ $i -gt 40 ] && { echo "gagal start, lihat log/panel.out"; tail -10 "$DIR/log/panel.out"; exit 1; }
      sleep 0.25
    done
    echo "panel jalan: $URL (pid $(cat "$PIDF"))"
    ;;
  stop)
    LF="$DIR/wabot/log/listen.pid"
    if [ -f "$LF" ]; then
      LP="$(cat "$LF" 2>/dev/null)"
      if [ -n "$LP" ] && ps -p "$LP" -o command= 2>/dev/null | grep -q listen.mjs; then
        kill "$LP" 2>/dev/null && echo "penyimak grup dimatikan"
      fi
      rm -f "$LF"
    fi
    if alive; then
      PID="$(cat "$PIDF")"
      kill "$PID" 2>/dev/null
      i=0
      while kill -0 "$PID" 2>/dev/null; do
        i=$((i+1))
        if [ $i -gt 20 ]; then
          kill -9 "$PID" 2>/dev/null
          break
        fi
        sleep 0.2
      done
      rm -f "$PIDF"
      echo "panel dimatikan"
    else
      echo "tidak jalan"
      rm -f "$PIDF"
    fi
    ;;
  restart)
    sh "$0" stop
    sh "$0" start
    ;;
  open)
    alive || sh "$0" start || exit 1
    open "$URL"
    ;;
  status|"")
    if alive; then echo "jalan  pid $(cat "$PIDF")  $URL"; else echo "mati   ($URL)"; fi
    LP="$(cat "$DIR/wabot/log/listen.pid" 2>/dev/null)"
    if [ -n "$LP" ] && ps -p "$LP" -o command= 2>/dev/null | grep -q listen.mjs; then
      echo "penyimak grup hidup  pid $LP"
    else
      echo "penyimak grup mati"
    fi
    ;;
  *) echo "pakai: sh panel.sh start|stop|restart|status|open"; exit 1 ;;
esac
