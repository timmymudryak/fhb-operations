#!/bin/zsh
set -eu
if [[ -f "$HOME/.ssh/fhb-cloud-desk.json" ]]; then
  exec /usr/bin/python3 -B "$HOME/Documents/GitHub/fhb-operations/deployment/oracle/open_editors.py" nucleus
fi
system_dir="${FHB_NUCLEUS_SYSTEM:-$HOME/Library/Application Support/FHB Nucleus}"
exec /usr/bin/python3 -B "$system_dir/manage.py" open --system "$system_dir"
