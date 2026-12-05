#!/bin/sh
# usage: shoot.sh <name> <hash>  -> docs/img/<name>.png (1600x1000 @1.5x) of the running app
EDGE="/c/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"
out="C:/Users/bsail/SNH26-CausalTwin/docs/img/$1.png"
"$EDGE" --headless=new --disable-gpu --hide-scrollbars --user-data-dir="C:/Users/bsail/AppData/Local/Temp/ct-edge-$1" \
  --force-device-scale-factor=1.5 --window-size=1600,1000 --virtual-time-budget=60000 \
  --screenshot="$out" "http://localhost:8765/#$2" 2>&1 | grep -i written
