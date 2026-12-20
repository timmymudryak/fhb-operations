#!/bin/bash
set -euo pipefail
cd /opt/fhb-model-route/2026.12.20.1
test "$(id -u)" = 0
for u in fhb-model-route-{oracle,n8n}.{path,service};do cmp "$u" "/etc/systemd/system/$u";done
touch OFF
systemctl disable --now fhb-model-route-{oracle,n8n}.path
systemctl stop fhb-model-route-{oracle,n8n}.service
for u in fhb-model-route-{oracle,n8n}.{path,service};do
 cmp "$u" "/etc/systemd/system/$u"
 mv "/etc/systemd/system/$u" "$u.retired"
done
systemctl daemon-reload
echo 'Pilot retired. Existing jobs untouched. Private receipts retained.'
