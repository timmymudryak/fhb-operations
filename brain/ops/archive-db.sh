#!/usr/bin/env bash
# Root operator only. Data streams directly into age. No private SQL files.
set -Eeuo pipefail
umask 077
export PATH=/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
readonly cluster=/var/lib/fhb-brain-db/data socket=/run/fhb-brain-db
readonly store=/var/backups/fhb-brain
readonly pub=/opt/fhb/ppc-calibration/ppc-nightly-recovery.pub
readonly identity=/srv/fhb/keys/host-recovery
readonly company=/opt/fhb-brain/ops/recovery-recipient.txt
readonly pg=/usr/pgsql-16/bin
readonly cols='key,revision,namespace,doc,sha256,captured_at,tombstone,lexical'
fail() { printf 'Brain recovery stopped: %s\n' "$1" >&2; exit 1; }
psql_db() {
    local db=$1
    shift
    runuser -u fhbpg -- env -i PATH="$pg:/usr/bin" HOME=/nonexistent "$pg/psql" \
        -XqAt -h "$socket" -p 5432 -U fhbpg -v ON_ERROR_STOP=1 -d "$db" "$@"
}
[[ $EUID == 0 ]] || fail 'administrator required'
[[ ( $# == 1 && $1 == backup ) || ( $# == 3 && ( $1 == drill || $1 == shadow ) ) ]] ||
    fail 'use backup, drill FILE SHA256, or shadow FILE SHA256'
[[ -r $identity && -x /usr/local/bin/age ]] || fail 'private recovery identity or age unavailable'
exec 9>/run/fhb-brain-archive.lock
flock -n 9 || fail 'busy'
cd /
[[ $(psql_db postgres -c "SHOW data_directory") == "$cluster" ]] || fail 'unexpected cluster'
if [[ ! -e $store && ! -L $store ]]; then install -d -m 0700 -o root -g root "$store"; fi
[[ ! -L $store && $(stat -c '%u:%a' "$store") == 0:700 ]] || fail 'unsafe backup directory'
for mount in "$store" "$cluster"; do
    (( $(df -Pm "$mount" | awk 'END{print $4}') >= 1024 )) || fail 'less than 1 GiB free'
done
stage=$(mktemp -d "$store/.partial.XXXXXXXX")
trial=
cleanup() {
    if [[ -n $trial ]]; then
        psql_db postgres -c "DROP DATABASE $trial" || printf 'Remove failed scratch database %s\n' "$trial" >&2
    fi
    rm -rf -- "$stage"
}
trap cleanup EXIT
if [[ $1 == backup ]]; then
    for f in "$pub" "$company"; do
        [[ -f $f && ! -L $f && $(stat -c %u "$f") == 0 && $(cat "$f") =~ ^age1[0-9a-z]{58}$ ]] ||
            fail 'missing pinned recovery recipient'
        (( (8#$(stat -c %a "$f") & 022) == 0 )) || fail 'unsafe recipient permissions'
    done
    [[ $(cat "$company") != "$(cat "$pub")" ]] || fail 'independent recipient required'
    file="$stage/receipts.age"
    psql_db fhb_brain -c "COPY (SELECT $cols FROM fhb_brain.receipts ORDER BY key, revision) TO STDOUT (FORMAT BINARY)" |
        /usr/local/bin/age -R "$pub" -R "$company" > "$file"
else
    file=$2
    [[ $file == /* && ! -L $file && -f $file && $3 =~ ^[0-9a-f]{64}$ ]] || fail 'need absolute path and trusted digest'
    [[ $(sha256sum -- "$file" | cut -c1-64) == "$3" ]] || fail 'ciphertext digest mismatch'
fi
# Verify only in a newly created private scratch DB. No arbitrary SQL from the archive.
name="fhb_brain_check_$(date -u +%Y%m%d%H%M%S)_$$"
psql_db postgres -c "CREATE DATABASE $name"
trial=$name
psql_db postgres -c "REVOKE ALL ON DATABASE $trial FROM PUBLIC"
psql_db "$trial" < /opt/fhb-brain/schema.sql
/usr/local/bin/age -d -i "$identity" "$file" |
    psql_db "$trial" -c "COPY fhb_brain.receipts ($cols) FROM STDIN (FORMAT BINARY)" 2>/dev/null ||
    fail 'could not import authenticated receipt stream'
psql_db "$trial" <<'SQL'
INSERT INTO fhb_brain.heads SELECT key,max(revision) FROM fhb_brain.receipts GROUP BY key;
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM fhb_brain.heads) OR EXISTS (
        SELECT key FROM fhb_brain.receipts GROUP BY key HAVING max(revision)<>count(*) OR
              count(DISTINCT namespace)>1 OR count(DISTINCT coalesce(lead_id::text,''))>1
    ) THEN RAISE EXCEPTION 'empty, incomplete or cross-scope history'; END IF;
END $$;
SELECT 'verified receipt count '||count(*) FROM fhb_brain.receipts;
SQL
if [[ $1 == backup ]]; then
    output="$store/brain-$(date -u +%Y%m%dT%H%M%SZ)-$$.age"
    ln "$file" "$output"
    sha256sum "$output"
elif [[ $1 == shadow ]]; then
    printf 'Preserved isolated %s without application access.\n' "$trial"
    trial=
fi
