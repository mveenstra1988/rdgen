#!/bin/bash
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd -P)"
ROOT="$HERE/lokaal-auto"
cd "$ROOT"

export PATH="/opt/homebrew/bin:/usr/local/bin:${HOME}/.local/bin:${HOME}/.lmstudio/bin:${HOME}/.grok/bin:${HOME}/Library/Application Support/fnm/aliases/default/bin:${HOME}/.local/share/fnm/aliases/default/bin:${PATH}"
export PYTHONDONTWRITEBYTECODE=1

LOG_DIR="${HOME}/Library/Logs/VIT AI system"
SUPPORT="${HOME}/Library/Application Support/VIT AI system"
VENV="$SUPPORT/venv"
if [[ -n "${LOKAAL_AUTO_APP_HOME:-}" ]]; then
  SUPPORT="$LOKAAL_AUTO_APP_HOME"
  LOG_DIR="$LOKAAL_AUTO_APP_HOME/logs"
fi
mkdir -p "$LOG_DIR" "$SUPPORT"
LOG="$LOG_DIR/server.log"

fail() {
  echo "Fout: $1" >>"$LOG"
  osascript -e "display dialog \"$1\" buttons {\"OK\"} default button 1" >/dev/null || true
  exit 1
}

trap 'echo "Fout: startscript stopte op regel $LINENO" >>"$LOG"' ERR

if [[ ! -x "$VENV/bin/python" ]] || ! "$VENV/bin/python" -c 'import fastapi, uvicorn' >/dev/null 2>&1; then
  PYTHON=""
  for candidate in /opt/homebrew/bin/python3 /usr/local/bin/python3 python3; do
    if command -v "$candidate" >/dev/null 2>&1; then
      PYTHON="$(command -v "$candidate")"
      break
    fi
  done
  [[ -n "$PYTHON" ]] || fail "Python 3 ontbreekt. Installeer Python of Homebrew en open VIT AI system opnieuw."
  "$PYTHON" -m venv "$VENV" >>"$LOG" 2>&1 || fail "De Python-omgeving kon niet worden gemaakt."
  "$VENV/bin/python" -m pip install -q -r requirements.txt >>"$LOG" 2>&1 || fail "De onderdelen van VIT AI system konden niet worden geïnstalleerd."
fi

SERVER_PID=""
cleanup() {
  if [[ -n "$SERVER_PID" ]]; then
    kill "$SERVER_PID" 2>/dev/null || true
    wait "$SERVER_PID" 2>/dev/null || true
  fi
}
trap cleanup EXIT
trap 'exit 130' INT TERM

PROFILE="$SUPPORT/chrome"
export LOKAAL_AUTO_WINDOW="$PROFILE"
REPLACED="$("$VENV/bin/python" -m app.port replace 2>>"$LOG" || echo 0)"
if [[ "$REPLACED" != "0" ]]; then
  echo "Oude versie van VIT AI system gestopt." >>"$LOG"
  /usr/bin/pkill -f -- "--user-data-dir=$PROFILE" 2>/dev/null || true
  for _ in $(seq 1 50); do
    /usr/bin/pgrep -f -- "--user-data-dir=$PROFILE" >/dev/null 2>&1 || break
    sleep 0.1
  done
fi

CHOICE="$("$VENV/bin/python" -m app.port 2>>"$LOG")" || fail "VIT AI system vond geen vrije poort."
read -r ACTION PORT <<<"$CHOICE"
export LOKAAL_AUTO_PORT="$PORT"

if [[ "$ACTION" != "reuse" ]]; then
  "$VENV/bin/python" -m app >>"$LOG" 2>&1 &
  SERVER_PID=$!

  READY=0
  for _ in $(seq 1 240); do
    if ! kill -0 "$SERVER_PID" 2>/dev/null; then
      break
    fi
    if "$VENV/bin/python" -m app.port check "$PORT"; then
      READY=1
      break
    fi
    sleep 0.25
  done
  if [[ "$READY" != "1" ]]; then
    fail "VIT AI system kon niet starten. Zie ~/Library/Logs/VIT AI system/server.log."
  fi
fi

BUILD="$("$VENV/bin/python" -m app.port build 2>>"$LOG" || echo 0)"
URL="http://127.0.0.1:${PORT}/?v=${BUILD}"
echo "VIT AI system venster: ${URL}" >>"$LOG"

# Een achtergebleven venster hoort bij een server die niet meer draait.
if [[ "$ACTION" != "reuse" ]] && /usr/bin/pgrep -f -- "--user-data-dir=$PROFILE" >/dev/null 2>&1; then
  /usr/bin/pkill -f -- "--user-data-dir=$PROFILE" 2>/dev/null || true
  for _ in $(seq 1 50); do
    /usr/bin/pgrep -f -- "--user-data-dir=$PROFILE" >/dev/null 2>&1 || break
    sleep 0.1
  done
fi
if [[ -d "/Applications/Google Chrome.app" ]]; then
  /usr/bin/open -n -W -a "/Applications/Google Chrome.app" --args \
    --app="$URL" --user-data-dir="$PROFILE" --no-first-run --no-default-browser-check >>"$LOG" 2>&1 || true
  # Chrome kan het venster aan een al draaiend proces met dit profiel geven.
  while /usr/bin/pgrep -f -- "--user-data-dir=$PROFILE" >/dev/null 2>&1; do
    sleep 1
  done
elif [[ -d "/Applications/Microsoft Edge.app" ]]; then
  /usr/bin/open -n -W -a "/Applications/Microsoft Edge.app" --args --app="$URL" >>"$LOG" 2>&1 || true
else
  /usr/bin/open "$URL"
  osascript -e 'display dialog "VIT AI system draait. Klik op Stop om de app en de lokale modellen te sluiten." buttons {"Stop"} default button 1' >/dev/null || true
fi
