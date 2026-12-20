#!/bin/bash
set -euo pipefail
umask 077
lab=$(dirname "$0")
test -d "$lab/custom"
install -d -m0700 -o fhb -g fhb "$lab/state"
chgrp -R fhb "$lab"
chmod 750 "$lab" "$lab/custom"
chmod 640 "$lab/"*.json "$lab/custom/"*
unit="fhb-intent-test-${lab##*.}"
cd "$lab"
# Keep n8n's runner loopback private. Dedicated, disposable user folder and no inherited deployment environment.
systemd-run --quiet --wait --collect --pipe --unit="$unit" -p User=fhb -p Group=fhb -p UMask=0077 -p NoNewPrivileges=yes \
-p PrivateNetwork=yes -p PrivateTmp=yes -p ProtectSystem=strict -p ProtectHome=yes -p PrivateDevices=yes \
-p "TemporaryFileSystem=/srv/fhb:ro" -p BindReadOnlyPaths=/srv/fhb/repo/runtime \
-p "InaccessiblePaths=-/etc/fhb -/etc/credstore -/run/credentials -/run/fhb-brain-credentials -/var/lib/fhb-brain -/var/lib/fhb-brain-db -/var/lib/fhb-model-route -/run/fhb-brain-db" \
-p "ReadWritePaths=$lab/state" -p WorkingDirectory="$lab/state" -p CPUQuota=55% -p Nice=15 \
-p RuntimeMaxSec=180 -p MemoryHigh=210M -p MemoryMax=355M -p MemorySwapMax=480M -p TasksMax=70 -p OOMScoreAdjust=750 \
/usr/bin/env -i PATH=/opt/fhb/node/bin:/usr/bin:/bin LANG=C.UTF-8 HOME="$lab/state" N8N_USER_FOLDER="$lab/state" N8N_CUSTOM_EXTENSIONS="$lab/custom" \
N8N_LISTEN_ADDRESS=127.0.0.1 N8N_RUNNERS_BROKER_LISTEN_ADDRESS=127.0.0.1 N8N_RUNNERS_BROKER_PORT=5691 N8N_PORT=5692 \
N8N_DIAGNOSTICS_ENABLED=false N8N_VERSION_NOTIFICATIONS_ENABLED=false N8N_PERSONALIZATION_ENABLED=false N8N_TEMPLATES_ENABLED=false N8N_COMMUNITY_PACKAGES_ENABLED=false \
N8N_LOG_LEVEL=warn EXECUTIONS_DATA_SAVE_ON_SUCCESS=all EXECUTIONS_DATA_SAVE_ON_ERROR=all \
/bin/bash -ec '
bin=/srv/fhb/repo/runtime/node_modules/n8n/bin/n8n
test ! -e "$HOME/.n8n/database.sqlite"
test ! -e /srv/fhb/scheduler
test ! -e /srv/fhb/keys
test ! -r /etc/credstore/ppc-openai-project
test ! -e /srv/fhb/system
python3 -IsB -c "import socket; assert [n for i,n in socket.if_nameindex()]==[\"lo\"]"
test "$(wc -l </proc/net/route)" -eq 1
test -z "$(env | grep -Ei "OPENAI|GITHUB|SLACK|AWS_|CREDENTIAL|API_KEY|TOKEN|PASSWORD" || true)"
echo "isolated" >isolated
node "$bin" import:workflow --input="$HOME/../workflow.json" >import.log 2>&1
node "$bin" execute --id=FHBIsoIntent002 --rawOutput >execute.log 2>&1
'
echo "$unit completed"
