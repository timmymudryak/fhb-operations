#!/bin/bash
set -euo pipefail
cd /opt/fhb-auto-route/r1
for i in fhb-autoread.{service,path};do cmp "$i" "/etc/systemd/system/$i";done
touch /opt/fhb-auto-route/OFF
systemctl disable --now fhb-autoread.path
echo "Paused. Already reserved requests may finish. Existing business jobs are independent."
