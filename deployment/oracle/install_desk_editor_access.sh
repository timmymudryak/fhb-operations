#!/bin/sh
# Run as root on the existing FHB Oracle host with these files in the same directory.
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
test "$(id -u)" = 0
id fhb >/dev/null
if ! id fhb-editor >/dev/null 2>&1; then
  useradd --system --user-group --home-dir /var/lib/fhb-editor --shell /sbin/nologin --no-create-home fhb-editor
fi
test "$(id -nG fhb-editor)" = fhb-editor
install -d -m700 -o fhb-editor -g fhb-editor /var/lib/fhb-editor
for dir in /srv/fhb /srv/fhb/system /srv/fhb/system/runtime-state /srv/fhb/system/exchange /srv/fhb/repo /srv/fhb/repo/runtime; do
  setfacl -m u:fhb-editor:--x "$dir"
done
setfacl -R -P -m u:fhb-editor:r-X /srv/fhb/repo/runtime/node_modules
setfacl -R -P -m u:fhb-editor:rwX /srv/fhb/system/runtime-state/n8n-data /srv/fhb/system/exchange/out
setfacl -R -P -m u:fhb-editor:r-X /srv/fhb/system/exchange/input
find /srv/fhb/system/runtime-state/n8n-data /srv/fhb/system/exchange/out -type d -exec setfacl -m d:u:fhb:rwx,d:u:fhb-editor:rwx,d:g::---,d:o::--- '{}' +
find /srv/fhb/system/exchange/input -type d -exec setfacl -m d:u:fhb-editor:r-x,d:g::---,d:o::--- '{}' +
setfacl -x u:fhb-editor /srv/fhb/system/runtime-state/n8n-data/.n8n/config
chmod 600 /srv/fhb/system/runtime-state/n8n-data/.n8n/config

install -d /usr/local/libexec
install -m644 "$here/desk_editor_settings.py" /usr/local/libexec/fhb-desk-editor-settings.py
install -m644 "$here/desk_editor_packet_access.py" /usr/local/libexec/fhb-desk-editor-packets.py
install -m644 "$here/desk_editor_verify.py" /usr/local/libexec/fhb-desk-editor-verify.py
install -m644 "$here/fhb-desk-editor-settings.service" /etc/systemd/system/fhb-desk-editor-settings.service
install -m644 "$here/fhb-desk-editor-idle.service" /etc/systemd/system/fhb-desk-editor-idle.service
install -m644 "$here/fhb-desk-editor-idle.timer" /etc/systemd/system/fhb-desk-editor-idle.timer
install -m644 "$here/fhb-desk-editor.service" /etc/systemd/system/fhb-desk-editor.service
# The producer creates mode-0600 temporary files and renames them atomically.
# ACL defaults alone cannot retain access to replacement inputs.
cat > /etc/systemd/system/fhb-desk-editor-packets.service <<'UNIT'
[Unit]
Description=Refresh the private n8n editor's file access after report packets change
[Service]
Type=oneshot
User=fhb
Group=fhb
WorkingDirectory=/tmp
ExecStart=/usr/bin/python3 -B /usr/local/libexec/fhb-desk-editor-packets.py
ProtectSystem=strict
ProtectHome=true
PrivateTmp=true
PrivateDevices=true
NoNewPrivileges=true
InaccessiblePaths=/srv/fhb/keys /etc/fhb /srv/fhb/scheduler /srv/fhb/system/runtime-state
ReadWritePaths=/srv/fhb/system/exchange/input /srv/fhb/system/exchange/out
IPAddressDeny=any
CapabilityBoundingSet=
UNIT
cat > /etc/systemd/system/fhb-desk-editor-packets.path <<'UNIT'
[Unit]
Description=Watch for replaced report packets used by the private editing desk
[Path]
PathChanged=/srv/fhb/system/exchange/input
PathChanged=/srv/fhb/system/exchange/out
Unit=fhb-desk-editor-packets.service
[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now fhb-desk-editor-packets.path
systemctl start fhb-desk-editor-packets.service
# Retire the previous automatic start only when upgrading a boot-enabled editor.
# A repeated installation must preserve an open, on-demand editing session.
if test -L /etc/systemd/system/multi-user.target.wants/fhb-desk-editor.service; then
  systemctl disable --now fhb-desk-editor.service
fi
