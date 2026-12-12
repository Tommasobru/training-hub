#!/bin/bash
# Installa Training Hub e crea l'app avviabile "Training Hub.app" sul Desktop.
#
#   ./create_mac_launcher.sh            → setup completo + icona sul Desktop
#   ./create_mac_launcher.sh --no-app   → solo setup ambiente (venv, dipendenze, .env)
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"
APP_NAME="Training Hub"
APP_PATH="$HOME/Desktop/${APP_NAME}.app"
cd "$PROJECT_DIR"

echo "▶ Progetto: $PROJECT_DIR"

# 1) Python e virtualenv
PY="$(command -v python3.13 || command -v python3.12 || command -v python3.11 || command -v python3 || true)"
if [ -z "$PY" ]; then echo "✖ Python 3.11+ non trovato. Installalo da python.org o con Homebrew."; exit 1; fi
"$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' || { echo "✖ Serve Python 3.11+ ($("$PY" --version))"; exit 1; }
if [ ! -x .venv/bin/python ]; then
  echo "▶ Creo l'ambiente virtuale (.venv) con $("$PY" --version)"
  "$PY" -m venv .venv
fi
echo "▶ Installo le dipendenze"
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements.txt

# 2) File .env
if [ ! -f .env ]; then
  cp .env.example .env
  chmod 600 .env
  echo "▶ Creato .env da .env.example: inserisci le tue chiavi (ANTHROPIC_API_KEY, TELEGRAM_TOKEN, TELEGRAM_CHAT_ID)"
fi

# 3) Database
.venv/bin/python -c "from backend.database import init_db; init_db()"
echo "▶ Database pronto in data/training.db"

chmod +x scripts/start.sh scripts/stop.sh

if [ "${1:-}" = "--no-app" ]; then echo "✔ Setup completato."; exit 0; fi

# 4) Icona
mkdir -p build
echo "▶ Genero l'icona"
.venv/bin/python scripts/make_icon.py build/icon_1024.png
ICONSET="build/AppIcon.iconset"
rm -rf "$ICONSET" && mkdir -p "$ICONSET"
for s in 16 32 128 256 512; do
  sips -z $s $s build/icon_1024.png --out "$ICONSET/icon_${s}x${s}.png" >/dev/null
  d=$((s * 2))
  sips -z $d $d build/icon_1024.png --out "$ICONSET/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o build/AppIcon.icns

# 5) App AppleScript sul Desktop
echo "▶ Creo \"$APP_PATH\""
rm -rf "$APP_PATH"
START_SCRIPT="$PROJECT_DIR/scripts/start.sh"
osacompile -o "$APP_PATH" -e "do shell script quoted form of \"${START_SCRIPT}\" & \" > /dev/null 2>&1 &\""
cp build/AppIcon.icns "$APP_PATH/Contents/Resources/applet.icns"
# Su macOS recenti Assets.car + CFBundleIconName hanno la precedenza su applet.icns: li rimuoviamo
rm -f "$APP_PATH/Contents/Resources/Assets.car"
/usr/libexec/PlistBuddy -c "Delete :CFBundleIconName" "$APP_PATH/Contents/Info.plist" 2>/dev/null || true
# Firma ad-hoc dopo aver cambiato l'icona (richiesto su Apple Silicon)
codesign --force --deep --sign - "$APP_PATH" >/dev/null 2>&1 || true
touch "$APP_PATH"

echo
echo "✔ Fatto! Doppio click su \"${APP_NAME}\" sul Desktop per avviare."
echo "  • Spegnimento: pulsante \"⏻ Spegni\" nell'app web, oppure ./scripts/stop.sh"
echo "  • Log: $PROJECT_DIR/logs/app.log"
