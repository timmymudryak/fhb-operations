#!/bin/zsh
set -eu
export PATH="$HOME/.local/bin:/usr/bin:/bin:$PATH"
repo=$(/usr/bin/python3 -c 'from pathlib import Path; import json,os; config=Path(os.environ.get("FHB_MACHINE_CONFIG",Path.home()/"Library/Application Support/FHB GitHub/machine.json")); print(json.loads(config.read_text())["repository"])')
exec /usr/bin/python3 -B "$repo/scripts/watch.py"
