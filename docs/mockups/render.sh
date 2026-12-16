#!/usr/bin/env bash
# Đổi mọi docs/images/*.svg sang PNG (2x) bằng Chrome headless.
set -euo pipefail
cd "$(dirname "$0")/../images"
CHROME="${CHROME:-google-chrome}"
for svg in *.svg; do
  size=$(grep -o 'width="[0-9]*" height="[0-9]*"' "$svg" | head -1 | tr -dc '0-9 ')
  read -r w h <<<"$size"
  "$CHROME" --headless=new --disable-gpu --hide-scrollbars --force-device-scale-factor=2 \
    --window-size="$w,$h" --screenshot="$PWD/${svg%.svg}.png" "file://$PWD/$svg" >/dev/null 2>&1
  echo "rendered ${svg%.svg}.png (${w}x${h})"
done
