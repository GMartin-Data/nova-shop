#!/usr/bin/env bash
# check_backup.sh — Proves ops/backup.sh in the environment of cron: content of the two backups,
# file rights, rotation, behavior on failure, and no password in ops/ nor in the crontab.
# Works in a temporary folder and, for the degraded cases, in a throwaway database: neither the
# real backups nor the warehouse are touched.
# Run: ops/check_backup.sh (needs the warehouse loaded and ops/set_passwords.sh done).
# Good when: it prints "OK" for every check and exits 0.
set -euo pipefail

cd "$(dirname "$0")/.."
# PostgreSQL 18 tools first: Debian's wrapper would pick the newest version installed.
export PATH="/usr/lib/postgresql/18/bin:$PATH" LC_ALL=C
scratch=backup_check

work="$(mktemp -d)"

# Creating a database needs the superuser: through the container socket, as the bootstrap does.
admin() {
    docker compose exec -T pg-novashop psql -X -q -v ON_ERROR_STOP=1 -U postgres -d postgres "$@"
}

drop_scratch() {
    admin -c "set client_min_messages = warning" \
        -c "drop database if exists $scratch with (force)"
}

cleanup() {
    rm -f "${work:?}"/*
    rmdir "${work:?}"
    drop_scratch
}
trap cleanup EXIT

failures=0

check() {
    local name="$1" expected="$2" actual="$3"
    if [[ "$actual" == "$expected" ]]; then
        echo "OK    $name"
    else
        echo "FAIL  $name"
        echo "      expected: $expected"
        echo "      actual:   ${actual//$'\n'/ ; }"
        [[ ! -s "$work/output.log" ]] || sed 's/^/      last run: /' "$work/output.log"
        failures=$((failures + 1))
    fi
}

# Same variables as cron, nothing from the user's shell. Extra ones come first: NAME=value.
# Prints the exit code; the output goes to a file, shown when a check fails.
backup() {
    local kind="${*: -1}" code=0
    env -i HOME="$HOME" LOGNAME="$LOGNAME" SHELL=/bin/sh PATH=/usr/bin:/bin \
        BACKUP_DIR="$work" RETRY_DELAY=1 "${@:1:$#-1}" "$PWD/ops/backup.sh" "$kind" \
        >"$work/output.log" 2>&1 || code=$?
    echo "$code"
}

files() {
    find "$work" -name "$1" -printf '%f\n' | sort
}

# Schemas whose rows are in the archive.
schemas_of() {
    pg_restore --list "$1" | awk '$4 == "TABLE" && $5 == "DATA" {print $6}' | sort -u | xargs
}

stamp='[0-9]{8}T[0-9]{6}'

echo "== Refusals"
check "unknown kind refused" "2" "$(backup monthly)"
# 2 is the exit code of psql when it cannot connect.
check "no password file: failure" "2" "$(backup PGPASSFILE=/dev/null snapshots)"
check "nothing left behind after a failure" "" "$(files 'novashop_olap_*')"

echo "== Partial backup, and its rotation (7 days)"
touch -d '8 days ago' "$work/novashop_olap_snapshots_old.dump"
touch -d '8 days ago' "$work/novashop_olap_snapshots_interrupted.dump.partial"
touch -d '6 days ago' "$work/novashop_olap_snapshots_recent.dump"
touch -d '13 days ago' "$work/novashop_olap_full_recent.dump"
touch -d '15 days ago' "$work/novashop_olap_full_old.dump"
check "a failure deletes no old backup" "2 5" \
    "$(backup PGPASSFILE=/dev/null snapshots) $(files 'novashop_olap_*' | wc -l)"
check "success" "0" "$(backup snapshots)"
partial="$(files 'novashop_olap_snapshots_2*.dump')"
check "one time-stamped file" "yes" \
    "$([[ "$partial" =~ ^novashop_olap_snapshots_$stamp\.dump$ ]] && echo yes || echo "$partial")"
check "contains the schema snapshots only" "snapshots" "$(schemas_of "$work/$partial")"
check "readable by its owner only" "600" "$(stat -c %a "$work/$partial")"
check "older than 7 days deleted, the others kept" \
    "$partial novashop_olap_snapshots_recent.dump" "$(files 'novashop_olap_snapshots_*' | xargs)"
check "the full backups are left alone" \
    "novashop_olap_full_old.dump novashop_olap_full_recent.dump" \
    "$(files 'novashop_olap_full_*' | xargs)"

echo "== Full backup, and its rotation (14 days)"
check "success" "0" "$(backup full)"
full="$(files 'novashop_olap_full_2*.dump')"
check "one time-stamped file" "yes" \
    "$([[ "$full" =~ ^novashop_olap_full_$stamp\.dump$ ]] && echo yes || echo "$full")"
check "contains every schema that holds tables" \
    "$(psql -X -w -h localhost -p 5434 -U etl_service -d novashop_olap -tA -c "
        select distinct schemaname from pg_tables
        where schemaname not in ('pg_catalog', 'information_schema') order by 1" | xargs)" \
    "$(schemas_of "$work/$full")"
check "older than 14 days deleted, the others kept" "$full novashop_olap_full_recent.dump" \
    "$(files 'novashop_olap_full_*' | xargs)"

check "made by pg_dump 18, like the server" "18" \
    "$(pg_restore --list "$work/$full" | sed -n 's/.*Dumped by pg_dump version: \([0-9]*\).*/\1/p')"

echo "== Degraded cases, in a throwaway database"
in_scratch() {
    psql -X -w -q -v ON_ERROR_STOP=1 -h localhost -p 5434 -U etl_service -d "$scratch" "$@"
}
drop_scratch
admin -c "create database $scratch owner engineer" \
    -c "revoke all on database $scratch from public"
ops/restore.sh "$work/$full" "$scratch" >/dev/null
in_scratch -c "create table oltp_src.kept as select * from oltp_src.clients"

# What etl.warehouse does, slowed down: the backup starts while the table is locked.
reload() {
    in_scratch -c "begin; truncate oltp_src.clients; select pg_sleep(2);
        insert into oltp_src.clients select * from oltp_src.kept; commit" >/dev/null
}
rows_of_clients() {
    pg_restore --data-only --schema=oltp_src --table=clients --file=- "$1" |
        awk '/^COPY /{on=1; next} /^\\\.$/{on=0} on{n++} END{print n + 0}'
}

reload &
sleep 1
check "backup during a load: success" "0" "$(backup BACKUP_DB="$scratch" full)"
wait
check "no table emptied by the load" "$(in_scratch -tAc "select count(*) from oltp_src.kept")" \
    "$(rows_of_clients "$(find "$work" -name "${scratch}_full_*.dump" | sort | tail -n 1)")"

reload &
sleep 1
env -i HOME="$HOME" PATH=/usr/bin:/bin BACKUP_DIR="$work" BACKUP_DB="$scratch" \
    "$PWD/ops/backup.sh" full >"$work/killed.log" 2>&1 &
killed=$!
sleep 0.5
kill -TERM "$killed"
wait
check "stopped by a signal: logged, nothing left" "1 0" \
    "$(grep -c FAILED "$work/killed.log" || true) $(files '*.partial' | wc -l)"

in_scratch -c "truncate snapshots.snap_clients"
check "an emptied history is a failure" "1" "$(backup BACKUP_DB="$scratch" snapshots)"
check "a database without history is a failure" "1" "$(backup BACKUP_DB=novashop_oltp full)"

echo "== No password in clear"
# Prints where, never what: the output may end up in a report.
secrets='PGPASSWORD=|password *= *[^ ]|postgres(ql)?://[^ ]*:[^ ]*@'
check "none in ops/" "" "$(grep -rnEi "$secrets" ops/ |
    grep -v -e 'check_backup.sh' -e 'password="\$' | cut -d: -f1,2 || true)"
check "none in the crontab" "0" "$(crontab -l 2>/dev/null | grep -cEi "$secrets" || true)"

if ((failures > 0)); then
    echo "$failures check(s) failed"
    exit 1
fi
echo "All checks passed"
