#!/bin/bash
# Avvio Training Hub: usato dall'icona sul Desktop (o lanciabile a mano).
# 1) se l'app è già in esecuzione apre solo il browser
# 2) altrimenti attiva il venv, avvia server + bot in background, attende che risponda e apre il browser
set -u
PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$PROJECT_DIR" || exit 1

PORT="${APP_PORT:-$(grep -E '^APP_PORT=' .env 2>/dev/null | cut -d= -f2 | tr -d '[:space:]')}"
PORT="${PORT:-8000}"
URL="http://localhost:${PORT}"
mkdir -p logs

notify() { osascript -e "display notification \"$1\" with title \"Training Hub\"" >/dev/null 2>&1; }
# TH_NO_BROWSER=1 → non apre il browser (utile per test)
open() { if [ -z "${TH_NO_BROWSER:-}" ]; then command open "$@"; else echo "open $*"; fi; }

if curl -fs "${URL}/api/system/status" | grep -q '"training-hub"'; then
  open "$URL"
  exit 0
fi

if [ ! -x ".venv/bin/python" ]; then
  notify "Ambiente Python mancante: esegui ./create_mac_launcher.sh"
  exit 1
fi

# shellcheck disable=SC1091
source .venv/bin/activate
nohup python run_app.py >> logs/launcher.log 2>&1 &

for _ in $(seq 1 60); do
  if curl -fs "${URL}/api/system/status" >/dev/null 2>&1; then
    open "$URL"
    exit 0
  fi
  sleep 0.5
done

notify "Avvio non riuscito: controlla logs/app.log"
exit 1
