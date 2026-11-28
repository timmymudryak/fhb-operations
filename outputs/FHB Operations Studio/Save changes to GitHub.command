#!/bin/zsh
set -eu
export PATH="$HOME/.local/bin:/usr/bin:/bin:$PATH"
repo=$(/usr/bin/python3 -c 'from pathlib import Path; import json; print(json.loads((Path.home()/"Library/Application Support/FHB GitHub/machine.json").read_text())["repository"])')
exec /usr/bin/python3 -B "$repo/scripts/watch.py"
