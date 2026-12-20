#!/bin/bash
set -euo pipefail
cd /opt/fhb-auto-route/r1
sha256sum -c SHA256SUMS
/usr/bin/python3 -IB check_suite.py
test "$(stat -c '%U.%G.%a' /etc/credstore/fhb-routing-responses)" = root.root.600
test ! -e /opt/fhb-auto-route/OFF
test ! -e /opt/fhb-model-route/2026.12.20.1/OFF
systemctl is-active fhb-model-route-n8n.path fhb-model-route-oracle.path
systemd-analyze verify "$PWD"/fhb-autoread.{service,path}
for i in fhb-autoread.{service,path};do
  test ! -e "/etc/systemd/system/$i" && test ! -L "/etc/systemd/system/$i" || exit 1
  test "$(systemctl show "$i" -p LoadState --value)" = not-found
done
trap 'touch /opt/fhb-auto-route/OFF; systemctl disable --now fhb-autoread.path || true' ERR
for i in fhb-autoread.{service,path};do install -o root -g root -m0644 "$i" /etc/systemd/system;done
systemctl daemon-reload
systemctl enable --now fhb-autoread.path
systemctl is-enabled fhb-autoread.path
systemctl is-active fhb-autoread.path
for i in fhb-autoread.{service,path};do cmp "$i" "/etc/systemd/system/$i";done
