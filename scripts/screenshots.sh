#!/bin/sh
# Refresh the pictures in docs/images from the demo data. Needs Google Chrome (set CHROME to another browser path).
# Start the demo first:  python3 scripts/dev.py &
CHROME="${CHROME:-/Applications/Google Chrome.app/Contents/MacOS/Google Chrome}"
OUT="$(dirname "$0")/../docs/images"
BASE="${BASE:-http://localhost:8099}"
shot() {  # name route [height]
  "$CHROME" --headless=new --disable-gpu --hide-scrollbars --blink-settings=preferredColorScheme=0 --window-size=1280,"${3:-820}" \
    --virtual-time-budget=9000 --screenshot="$OUT/$1.png" "$BASE/#/$2" >/dev/null 2>&1 && echo "$1.png"
}
shot tour-overview overview 1000
shot tour-library library
shot tour-problems problems
shot tour-scans scans 900
shot tour-health health 1100
shot tour-storage storage 700
