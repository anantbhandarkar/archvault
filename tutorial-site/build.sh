#!/bin/sh
# Build public/index.html from page.src.html and the rendered fragments.
set -e
cd "$(dirname "$0")"
V="${VIZ:-$HOME/.claude/skills/tutorial-visuals/viz.mjs}"
for f in specs/*.json; do n=$(basename "$f" .json); node "$V" render "$f" > "$n.frag"; done
mkdir -p public
python3 -c '
import re,pathlib
s=pathlib.Path("page.src.html").read_text()
s=re.sub(r"\{\{(\w+)\}\}", lambda m: pathlib.Path(m.group(1)+".frag").read_text(), s)
pathlib.Path("public/index.html").write_text(s)'
node "$V" sync public/index.html
node "$V" lint public/index.html
