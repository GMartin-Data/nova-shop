#!/usr/bin/env bash
# check_backup.sh — Proves ops/backup.sh in the environment of cron: content of the two backups,
# file rights, rotation, behavior on failure, and no password in ops/ nor in the crontab.
# Works in a temporary folder: the real backups are not touched.
# Run: ops/check_backup.sh (needs the warehouse loaded and ops/set_passwords.sh done).
# Good when: it prints "OK" for every check and exits 0.
set -euo pipefail

cd "$(dirname "$0")/.."
export LC_ALL=C

work="$(mktemp -d)"
trap 'rm -f "${work:?}"/*; rmdir "${work:?}"' EXIT

failures=0

check() {
    local name="$1" expected="$2" actual="$3"
    if [[ "$actual" == "$expected" ]]; then
        echo "OK    $name"
    else
        echo "FAIL  $name"
        echo "      expected: $expected"
        echo "      actual:   ${actual//$'\n'/ ; }"
        failures=$((failures + 1))
    fi
}

# Same variables as cron, nothing from the user's shell. Extra ones come first: NAME=value.
# Prints the exit code; the output goes to a file, shown when a check fails.
backup() {
    local kind="${*: -1}" code=0
    env -i HOME="$HOME" LOGNAME="$LOGNAME" SHELL=/bin/sh PATH=/usr/bin:/bin \
        BACKUP_DIR="$work" "${@:1:$#-1}" "$PWD/ops/backup.sh" "$kind" \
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
check "no password file: failure" "1" "$(backup PGPASSFILE=/dev/null snapshots)"
check "nothing left behind after a failure" "" "$(files 'novashop_olap_*')"

echo "== Partial backup, and its rotation (7 days)"
touch -d '8 days ago' "$work/novashop_olap_snapshots_old.dump"
touch -d '8 days ago' "$work/novashop_olap_snapshots_interrupted.dump.partial"
touch -d '6 days ago' "$work/novashop_olap_snapshots_recent.dump"
touch -d '13 days ago' "$work/novashop_olap_full_recent.dump"
touch -d '15 days ago' "$work/novashop_olap_full_old.dump"
check "a failure deletes no old backup" "1 5" \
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

echo "== Empty history"
# The raw copy exists right after the bootstrap, the history does not: another database
# without snapshots stands for it. Such a backup must not pass for a good one.
check "a database without history is a failure" "1" "$(backup BACKUP_DB=novashop_oltp full)"

echo "== No password in clear"
secrets='PGPASSWORD=|password *= *[^ ]|postgres(ql)?://[^ ]*:[^ ]*@'
check "none in ops/" "" \
    "$(grep -rnEi "$secrets" ops/ | grep -v -e 'check_backup.sh' -e 'password="\$' || true)"
check "none in the crontab" "" "$(crontab -l 2>/dev/null | grep -Ei "$secrets" || true)"

if ((failures > 0)); then
    echo "$failures check(s) failed"
    exit 1
fi
echo "All checks passed"
