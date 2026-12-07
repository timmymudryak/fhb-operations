#!/bin/zsh
set -eu
if [[ -f "$HOME/.ssh/fhb-cloud-desk.json" ]]; then
  export PATH="$HOME/.local/bin:/usr/bin:/bin:$PATH"
  exec gh workflow run operations-request.yml --repo timmymudryak/fhb-operations --ref main -f check=signed
fi
cd "${0:A:h}"
exec /usr/bin/python3 -B engine/signed_desk.py check
