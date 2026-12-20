#!/bin/bash
set -euo pipefail
umask 077
cd "$(dirname "$0")"
checkpython=/opt/fhb-brain/venv/bin/python
release=/opt/fhb-model-route/2026.12.20.1
units=(fhb-model-route-oracle.service fhb-model-route-oracle.path fhb-model-route-n8n.service fhb-model-route-n8n.path)
[[ "$(id -u)" == 0 && ! -e "$release" && ! -e /var/lib/fhb-model-route ]]
for item in "${units[@]}";do
  [[ ! -e /etc/systemd/system/"$item" && ! -L /etc/systemd/system/"$item" ]]
  [[ "$(systemctl show "$item" -p LoadState --value)" == not-found ]]
done
exec 8>/run/fhb-model-install.lock
flock -n 8
sha256sum -c SHA256SUMS
"$checkpython" -Bs -m unittest -q test_route
"$checkpython" -IsB /opt/fhb-brain/learning_schedule.py verify
for file in /var/lib/fhb-brain/archive/state/{refresh-receipt,live-evidence}.json;do
  test -f "$file" && test ! -L "$file"
done
"$checkpython" -Bs - <<'PY'
import json,route,pathlib,datetime
for job,cfg in route.SOURCES.items():
    note=pathlib.Path('/srv/fhb/repo/vault/FHB Operations')/cfg['note']
    assert route.hashlib.sha256(note.read_bytes()).hexdigest()==cfg['sha256']
    receipt=json.loads((pathlib.Path('/var/lib/fhb-brain/archive/state')/cfg['source']).read_bytes())
    print('offline precheck',job,route.classify(job,receipt,datetime.datetime.now(datetime.timezone.utc))[:2])
PY
install -d -o root -g root -m0755 /opt/fhb-model-route
mkdir -m0755 "$release"
for f in route.py policy.json test_route.py provision.py install.sh rollback.sh SHA256SUMS "${units[@]}"; do
 install -o root -g root -m0644 "$f" "$release"/
done
cd "$release"
sha256sum -c SHA256SUMS
systemd-analyze verify "$release"/fhb-model-route-*.service "$release"/fhb-model-route-*.path
function fail_closed {
 touch "$release/OFF"
 systemctl disable --now fhb-model-route-{oracle,n8n}.path >/dev/null 2>&1 || true
}
trap fail_closed ERR
for item in "${units[@]}";do
 [[ ! -e /etc/systemd/system/"$item" ]]
 cp --no-clobber "$item" /etc/systemd/system/
 chmod 644 /etc/systemd/system/"$item"
 cmp "$item" /etc/systemd/system/"$item"
done
restorecon -R /opt/fhb-model-route /etc/systemd/system/fhb-model-route-*
systemctl daemon-reload
systemctl start fhb-model-route-{oracle,n8n}.service
systemctl enable --now fhb-model-route-{oracle,n8n}.path
systemctl is-active fhb-model-route-{oracle,n8n}.path
systemctl is-enabled fhb-model-route-{oracle,n8n}.path
trap - ERR
date -u +"%FT%TZ"
