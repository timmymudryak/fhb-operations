#!/bin/bash
# Install a separately verified, frozen Nucleus release as a private Oracle editor.
set -euo pipefail
umask 077
if (( EUID != 0 || $# != 1 )); then
  echo 'Usage: sudo bash install.sh /absolute/path/to/restored-nucleus' >&2
  exit 2
fi
source_root=$(realpath -- "$1")
units=$(cd -- "$(dirname -- "$0")" && pwd)
root=/var/lib/fhb-nucleus
live=$root/system
test -s "$source_root/nucleus.sqlite"
test -s "$source_root/recovery-manifest.json"
test -s "$source_root/dist/index.html"
# The source is a completed immutable restore, whose main DB includes every business row.
if test -s "$source_root/nucleus.sqlite-wal"; then
  echo 'Source has an outstanding SQLite write log. Use a frozen, complete recovery.' >&2
  exit 1
fi
getent group fhb-nucleus >/dev/null || groupadd --system fhb-nucleus
id fhb-nucleus >/dev/null 2>&1 || useradd --system --gid fhb-nucleus --home-dir "$root" --no-create-home --shell /sbin/nologin fhb-nucleus
install -d -m 0750 -o root -g fhb-nucleus "$root"
setfacl -m u:fhb:rx "$root"
if ! test -d "$live"; then
  stage=$(mktemp -d "$root/.incoming.XXXXXXXX")
  cp -a --reflink=auto "$source_root/." "$stage/"
  chown -R fhb-nucleus:fhb-nucleus "$stage"
  setfacl -R -m u:fhb:rX "$stage"
  find "$stage" -type d -exec setfacl -m d:u:fhb:r-x {} +
  setfacl -m u:fhb:rwx,d:u:fhb:rwx,d:u:fhb-nucleus:rwx "$stage"
  chmod 0660 "$stage/nucleus.sqlite"
  setfacl -m u:fhb:rw "$stage/nucleus.sqlite"
  install -d -m 0700 -o fhb -g fhb "$stage/maintenance"
  if test -d "$stage/audits"; then
    chown -R fhb:fhb "$stage/audits"
  else
    install -d -m 0700 -o fhb -g fhb "$stage/audits"
  fi
  setfacl -R -m u:fhb-nucleus:rX "$stage/audits"
  setfacl -m d:u:fhb-nucleus:r-x "$stage/audits"
  sudo -u fhb-nucleus /bin/sh -c 'umask 007; /usr/bin/python3 -c "import secrets; print(secrets.token_hex(24))" > "$1/instance.id"' sh "$stage"
  mv -T "$stage" "$live"
fi
# An already existing live editor is preserved. Its runtime SQLite sidecars can
# persist across service restarts or originate in the read-verified restore.
setfacl -m u:fhb:rwx,d:u:fhb:rwx,d:u:fhb-nucleus:rwx "$live"
for name in nucleus.sqlite nucleus.sqlite-wal nucleus.sqlite-shm; do
  if test -f "$live/$name"; then setfacl -m u:fhb:rw "$live/$name"; fi
done
install -d -m 0750 -o fhb -g fhb-nucleus "$root/desktop-reports"
install -d -m 0755 /usr/local/libexec /etc/systemd/system/fhb-nucleus-private.service.d
install -m 0644 "$units/project_reports.py" /usr/local/libexec/fhb-nucleus-project-reports
install -m 0644 "$units/media_acl.py" /usr/local/libexec/fhb-nucleus-media-access
install -m 0644 "$units/../fhb-nucleus-private.service" /etc/systemd/system/
for unit in fhb-nucleus-reports.service fhb-nucleus-reports.path fhb-nucleus-media-access.service fhb-nucleus-media-access.path; do
  install -m 0644 "$units/$unit" /etc/systemd/system/
done
install -m 0644 "$units/reports.conf" /etc/systemd/system/fhb-nucleus-private.service.d/
restorecon -RF /usr/local/libexec/fhb-nucleus-project-reports /usr/local/libexec/fhb-nucleus-media-access /etc/systemd/system/fhb-nucleus* "$root"
systemctl daemon-reload
systemd-analyze verify fhb-nucleus-private.service fhb-nucleus-reports.path fhb-nucleus-media-access.path
systemctl enable --now fhb-nucleus-reports.path fhb-nucleus-media-access.path
systemctl start fhb-nucleus-reports.service fhb-nucleus-media-access.service
systemctl enable --now fhb-nucleus-private.service
