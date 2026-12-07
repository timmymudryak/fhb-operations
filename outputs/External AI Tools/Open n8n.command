#!/bin/zsh
set -eu
if [[ -f "$HOME/.ssh/fhb-cloud-desk.json" ]]; then
  exec /usr/bin/python3 -B "$HOME/Documents/GitHub/fhb-operations/deployment/oracle/open_editors.py" n8n
fi
runtime="$HOME/Library/Application Support/FHB Tools"
export PATH="$runtime/node/bin:$PATH"
export N8N_USER_FOLDER="$runtime/n8n-data"
export N8N_LISTEN_ADDRESS=127.0.0.1 N8N_HOST=127.0.0.1 N8N_PORT=5783
export N8N_DIAGNOSTICS_ENABLED=false
url="http://127.0.0.1:5783"
if curl -fsS --max-time 2 "$url/healthz/readiness" 2>/dev/null | grep -q '"status":"ok"'; then
  open "$url/workflow/FHBOnboarding001"
else
  exec "$runtime/n8n-runtime/node_modules/.bin/n8n" start --open
fi
