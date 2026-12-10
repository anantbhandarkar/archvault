#!/bin/sh
# Build the tutorial from the page templates and the rendered fragments.
#   public/index.html          standalone page (own styles)
#   dist/archvault/index.html  buildmysaas.ai/archvault/ page (site styles)
set -e
cd "$(dirname "$0")"
V="${VIZ:-$HOME/.claude/skills/tutorial-visuals/viz.mjs}"
for f in specs/*.json; do n=$(basename "$f" .json); node "$V" render "$f" > "$n.frag"; done
mkdir -p public dist/archvault
python3 -c '
import re,pathlib
for src,out in (("page.src.html","public/index.html"),("page.bms.src.html","dist/archvault/index.html")):
    s=pathlib.Path(src).read_text()
    s=re.sub(r"\{\{(\w+)\}\}", lambda m: pathlib.Path(m.group(1)+".frag").read_text(), s)
    pathlib.Path(out).write_text(s)'
for p in public/index.html dist/archvault/index.html; do node "$V" sync "$p"; node "$V" lint "$p"; done
