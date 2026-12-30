#!/bin/sh
# Linux / macOS launcher
set -e
cd "$(dirname "$0")"
V="${XDG_DATA_HOME:-$HOME/.local/share}/plugandsee/venv"
if [ ! -f "$V/hazir" ]; then
  echo "First-time setup... / İlk kurulum yapılıyor..."
  python3 -m venv "$V"
  "$V/bin/pip" install -q --disable-pip-version-check pyserial pyelftools pyocd
  touch "$V/hazir"
fi
exec "$V/bin/python" -m plugandsee "$@"
