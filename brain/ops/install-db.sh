#!/usr/bin/env bash
# Fresh, dedicated cluster only. Invocation without "install" checks preconditions.
set -Eeuo pipefail
umask 077
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
export LC_ALL=C
readonly prefix=/opt/fhb-brain pg=/usr/pgsql-16/bin data=/var/lib/fhb-brain-db
readonly service=fhb-brain-db.service socket=/run/fhb-brain-db conf=/etc/fhb
readonly repo=https://download.postgresql.org/pub/repos/yum
readonly key_sha=a70c9527426017d00fa4e6f9d2941d515357a27a7be82e155248ece53bbe5453
fail() { printf 'FHB database stopped: %s\n' "$1" >&2; exit 1; }
free_mib() { df -Pm -- "$1" | awk 'END{print $4}'; }
ensure_free() {
    local x
    for x in /var/lib /var/tmp /usr /opt; do
        (( $(free_mib "$x") >= 2048 )) || fail "need at least 2 GiB free under $x"
    done
    awk '/MemAvailable:/{a=$2} /SwapTotal:/{s=$2} /SwapFree:/{f=$2}
        END{exit !(a>=131072 && s>=3670016 && f>=1048576)}' /proc/meminfo ||
        fail 'need 128 MiB available RAM and a 4 GiB swap area with 1 GiB free'
}
[[ $# -le 1 && ( ${1:-check} == check || $1 == install ) ]] || fail 'expected check or install'
[[ $EUID == 0 ]] || fail 'administrator required'
# shellcheck disable=SC1091
source /etc/os-release
[[ $ID == ol && ${VERSION_ID%%.*} == 9 && $(uname -m) == x86_64 ]] || fail 'requires Oracle Linux 9 x86_64'
for tool in curl sha256sum rpm dnf awk systemctl runuser useradd groupadd stat flock pgrep; do
    command -v "$tool" >/dev/null || fail "missing $tool"
done
# Reject reused service identities, data, software, sockets and service definitions.
for x in "$data" "$socket" "$conf/brain-reader.env" "$conf/brain-writer.env" \
         "/etc/systemd/system/$service" /usr/pgsql-16 /var/lib/pgsql/16 /var/lib/pgsql/data; do
    [[ ! -e $x && ! -L $x ]] || fail "$x already exists"
done
[[ $(systemctl show -p LoadState --value "$service") == not-found ]] || fail 'unit already defined'
if pgrep -x postgres >/dev/null || pgrep -x postmaster >/dev/null; then fail 'PostgreSQL already running'; fi
if rpm -qa --qf '%{NAME}\n' | grep -E '^postgresql[0-9]*-server$' >/dev/null; then
    fail 'existing PostgreSQL server packages'
fi
for account in fhbread fhbingest fhbpg fhbbrdb; do
    if getent passwd "$account" >/dev/null || getent group "$account" >/dev/null; then
        fail "account or group $account exists"
    fi
done
for x in /opt "$prefix" "$prefix/ops" "$prefix/ops/$service" "$prefix/schema.sql" "$prefix/ops/install-db.sh" "$conf"; do
    if [[ $x == "$conf" && ! -e $x && ! -L $x ]]; then continue; fi
    [[ -e $x && ! -L $x && $(stat -c %u "$x") == 0 ]] || fail "missing or unsafe owner at $x"
    (( (8#$(stat -c %a "$x") & 022) == 0 )) || fail "unsafe permissions on $x"
done
selinux=0
if command -v getenforce >/dev/null && [[ $(getenforce) != Disabled ]]; then
    selinux=1
    if ! command -v semanage >/dev/null || ! command -v restorecon >/dev/null || ! command -v matchpathcon >/dev/null; then
        fail 'SELinux requires policycoreutils-python-utils and restorecon'
    fi
fi
ensure_free
printf 'Fresh OL9 node preconditions met. No existing PostgreSQL touched.\n'
[[ ${1:-check} == install ]] || exit 0
exec 9>/run/fhb-brain-db.install.lock
flock -n 9 || fail 'another installation is active'
work=$(mktemp -d /var/tmp/fhb-brain-dnf.XXXXXXXX)
started=0
cleanup() {
    local rc=$?
    if (( rc != 0 && started )); then
        systemctl stop "$service" || true
        printf 'Bootstrap did not pass. New cluster preserved, application activation blocked.\n' >&2
    fi
    rm -rf -- "$work"
}
trap cleanup EXIT
curl -fsS --proto '=https' --connect-timeout 10 --max-time 60 "$repo/keys/PGDG-RPM-GPG-KEY-RHEL" -o "$work/pgdg.key"
printf '%s  %s\n' "$key_sha" "$work/pgdg.key" | sha256sum -c - || fail 'PGDG key mismatch'
# Temporary repository definition. No module changes, no reset of existing repository settings.
cat > "$work/fhb-pgdg.repo" <<EOF
[fhb-pgdg16]
name=PostgreSQL 16 EL9 x86_64
baseurl=$repo/16/redhat/rhel-9-x86_64/
enabled=1
includepkgs=postgresql16,postgresql16-server,postgresql16-libs,pgvector_16
module_hotfixes=1
gpgcheck=1
repo_gpgcheck=1
sslverify=1
gpgkey=file://$work/pgdg.key
EOF
rpmkeys --import "$work/pgdg.key"
mkdir -m 700 "$work/rpm"
dnf -y --setopt=reposdir=/etc/yum.repos.d,"$work" --setopt=cachedir="$work/cache" \
    --setopt=max_parallel_downloads=1 --setopt=install_weak_deps=False --setopt=gpgcheck=1 \
    --disablerepo='*' --enablerepo=ol9_baseos_latest,ol9_appstream,fhb-pgdg16 \
    install --downloadonly --downloaddir="$work/rpm" postgresql16-server pgvector_16
packages=("$work"/rpm/*.rpm)
[[ -f ${packages[0]} ]] || fail 'no verified packages downloaded'
for x in "${packages[@]}"; do
    rpmkeys -K "$x" | grep -F 'signatures OK' >/dev/null || fail 'package signature did not verify'
    name=$(rpm -qp --qf '%{NAME}' "$x")
    if rpm -q "$name" >/dev/null; then fail "would change existing package $name"; fi
done
# Never remove or upgrade another package to satisfy this installation.
rpm --test -ivh "${packages[@]}"
rpm -ivh "${packages[@]}"
[[ -x "$pg/postgres" && -f /usr/pgsql-16/share/extension/vector.control ]] || fail 'missing binaries'
ensure_free
groupadd --system fhbbrdb
for account in fhbpg fhbread fhbingest; do
    useradd --system --user-group --home-dir /nonexistent --no-create-home --shell /sbin/nologin \
        --groups fhbbrdb "$account"
done
install -d -m 0700 -o fhbpg -g fhbpg "$data"
if (( selinux )); then
    semanage fcontext -a -t postgresql_db_t "$data(/.*)?"
    # EL9 commonly aliases /run to /var/run in SELinux's persistent file map.
    label_path=$socket
    if semanage fcontext -l | grep -E '^/run[[:space:]]*=[[:space:]]*/var/run$' >/dev/null; then
        label_path="/var$socket"
    fi
    semanage fcontext -a -t postgresql_var_run_t "$label_path(/.*)?"
    [[ $(matchpathcon -n "$socket") == *:postgresql_var_run_t:* ]] || fail 'socket SELinux label unavailable'
    restorecon -R "$data"
fi
cd /
as_pg() { runuser -u fhbpg -- env -i PATH="$pg:/usr/bin" HOME=/nonexistent "$@"; }
as_pg "$pg/initdb" -D "$data/data" -U fhbpg --auth-local=peer --auth-host=reject \
    --data-checksums -E UTF8 --locale=C
cat > "$data/data/pg_hba.conf" <<'EOF'
local all fhbpg peer
local fhb_brain fhbread,fhbingest peer
local all all reject
host all all all reject
EOF
cat >> "$data/data/postgresql.conf" <<'EOF'
listen_addresses = ''
unix_socket_directories = '/run/fhb-brain-db'
unix_socket_permissions = 0770
port = 5432
max_connections = 12
shared_buffers = '24MB'
effective_cache_size = '96MB'
work_mem = '1MB'
temp_buffers = '1MB'
maintenance_work_mem = '16MB'
autovacuum_work_mem = '8MB'
autovacuum_max_workers = 1
max_worker_processes = 2
max_parallel_workers = 0
max_parallel_workers_per_gather = 0
max_wal_size = '256MB'
min_wal_size = '64MB'
wal_compression = on
jit = off
huge_pages = off
log_statement = 'none'
log_min_error_statement = 'panic'
log_parameter_max_length_on_error = 0
log_error_verbosity = 'terse'
EOF
if (( selinux )); then restorecon -R "$data"; fi
install -o root -g root -m 0644 "$prefix/ops/$service" "/etc/systemd/system/$service"
systemctl daemon-reload
started=1
systemctl start "$service"
admin() { as_pg "$pg/psql" -h "$socket" -U fhbpg -d "$1" -Xq -v ON_ERROR_STOP=1; }
admin postgres <<'SQL'
CREATE ROLE fhbread LOGIN CONNECTION LIMIT 4;
CREATE ROLE fhbingest LOGIN CONNECTION LIMIT 2;
CREATE DATABASE fhb_brain;
REVOKE ALL ON DATABASE fhb_brain FROM PUBLIC;
GRANT CONNECT ON DATABASE fhb_brain TO fhbread, fhbingest;
SQL
admin fhb_brain < "$prefix/schema.sql"
admin fhb_brain <<'SQL'
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT fhb_brain_reader TO fhbread;
GRANT fhb_brain_writer TO fhbingest;
ALTER ROLE fhbread SET default_transaction_read_only TO ON;
ALTER ROLE fhbread SET statement_timeout TO '5s';
ALTER ROLE fhbingest SET statement_timeout TO '30s';
DO $$
BEGIN
  IF current_setting('listen_addresses') <> '' OR
     EXISTS (SELECT FROM pg_hba_file_rules WHERE error IS NOT NULL) OR
     has_table_privilege('fhbread','fhb_brain.receipts','SELECT') OR
     has_table_privilege('fhbingest','fhb_brain.receipts','DELETE') THEN
    RAISE EXCEPTION 'unsafe permissions';
  END IF;
END $$;
SQL
for account in fhbread fhbingest; do
    runuser -u "$account" -- env -i "$pg/psql" -h "$socket" -U "$account" -d fhb_brain -Xq \
        -v ON_ERROR_STOP=1 -c 'SELECT count(*) FROM fhb_brain.visible;'
done
if [[ ! -d $conf ]]; then install -d -m 0750 -o root -g root "$conf"; fi
printf 'BRAIN_DSN="host=%s dbname=fhb_brain user=fhbread"\n' "$socket" > "$conf/brain-reader.env"
printf 'BRAIN_WRITER_DSN="host=%s dbname=fhb_brain user=fhbingest"\n' "$socket" > "$conf/brain-writer.env"
systemctl enable "$service"
printf 'Private knowledge database ready. No application or schedules started.\n'
