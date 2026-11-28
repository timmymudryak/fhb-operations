#!/bin/zsh
export PATH="$HOME/.local/bin:$PATH"
set -eu
vault_path=$(python3 - <<'PY'
import json
from pathlib import Path
settings = Path.home() / 'Library/Application Support/obsidian/obsidian.json'
vaults = json.loads(settings.read_text())['vaults'].values()
print(next(v['path'] for v in vaults if Path(v['path']).name == 'YIMMY FHB3M'))
PY
)
cd -- "$vault_path"
exec "$HOME/.local/bin/copilot"
