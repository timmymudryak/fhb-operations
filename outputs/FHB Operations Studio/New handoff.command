#!/bin/zsh
if [[ -f "$HOME/.ssh/fhb-cloud-desk.json" ]]; then
  exec "$(dirname "$0")/Open FHB private notes.command" handoff
fi
cd -- "${0:A:h}" || exit 1
exec /usr/bin/python3 -B engine/run.py new-handoff
