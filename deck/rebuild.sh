#!/bin/sh
# Build the deck, render every slide with PowerPoint, tile 2x2 sheets for review.
cd "$(dirname "$0")"
NODE_PATH="$PWD/node_modules" PPTX_SKILL="C:/Users/bsail/AppData/Local/Claude-Data/claude_pzs8sxrjxfjjc/local-agent-mode-sessions/skills-plugin/67969df5-c6c0-4e08-9d1a-03f37283777b/5afd6dae-4313-4e1a-b6c7-6aa6ad641158/skills/pptx" node build.js || exit 1
powershell -NoProfile -ExecutionPolicy Bypass -File render.ps1 -Deck CausalTwin_SNH26.pptx -OutDir render
rm -f render/sheet*.png
for k in 0 1 2 3; do
  a=$((k*4+1)); set --
  for j in 0 1 2 3; do f=$(printf "render/slide-%02d.png" $((a+j))); [ -f "$f" ] || f=render/slide-01.png; set -- "$@" -i "$f"; done
  ffmpeg -y -loglevel error "$@" -filter_complex "[0][1][2][3]xstack=inputs=4:layout=0_0|w0_0|0_h0|w0_h0,scale=2000:-1" render/sheet$((k+1)).png
done
ls render
