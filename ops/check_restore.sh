#!/usr/bin/env bash
# check_restore.sh — Proves that the latest backups can be restored: restores them into a
# throwaway database, compares every table with the warehouse, then drops that database.
# The warehouse is only read. Data changed since the backup shows up as a difference.
# Run: ops/check_restore.sh (needs one full and one partial backup in data/backups/).
# Good when: it prints "OK" for every check and exits 0.
set -euo pipefail

cd "$(dirname "$0")/.."
export PGHOST=localhost PGPORT=5434 PGUSER=etl_service LC_ALL=C

backup_dir="${BACKUP_DIR:-data/backups}"
scratch=restore_check
failures=0

# Creating a database needs the superuser: through the container socket, as the bootstrap does.
admin() {
    docker compose exec -T pg-novashop psql -X -q -v ON_ERROR_STOP=1 -U postgres -d postgres "$@"
}

drop_scratch() {
    admin -c "set client_min_messages = warning" -c "drop database if exists $scratch"
}
trap drop_scratch EXIT

# Closed to everyone but engineer, like the warehouse: it receives the same personal data.
new_scratch() {
    drop_scratch
    admin -c "create database $scratch owner engineer" \
        -c "revoke all on database $scratch from public"
}

# One line per table or view: owner, rights, number of rows, fingerprint of the rows.
inventory() {
    local db="$1" pattern="$2"
    psql -X -w -tA -v ON_ERROR_STOP=1 -d "$db" -c "
        select n.nspname || '.' || c.relname, c.relowner::regrole, c.relacl,
            (xpath('//r/text()', query_to_xml(format(
                'select count(*) || ''|'' || coalesce('
                || 'md5(string_agg(t::text, '','' order by t::text)), ''-'') as r'
                || ' from %I.%I as t', n.nspname, c.relname), true, false, '')))[1]
        from pg_class as c
        inner join pg_namespace as n on c.relnamespace = n.oid
        where c.relkind in ('r', 'v') and n.nspname !~ '^(pg_|information_schema)'
            and n.nspname ~ '$pattern'
        order by 1"
}

default_rights() {
    psql -X -w -tA -d "$1" -c "
        select defaclnamespace::regnamespace::text, defaclrole::regrole, defaclacl
        from pg_default_acl order by 1"
}

# Prints counts only on success, and the differing lines (no row content) on failure.
same() {
    local name="$1" expected="$2" actual="$3"
    if [[ -n "$expected" && "$actual" == "$expected" ]]; then
        echo "OK    $name ($(wc -l <<<"$expected") lines compared)"
    else
        echo "FAIL  $name (< warehouse, > restored)"
        diff <(echo "$expected") <(echo "$actual") | sed 's/^/      /' || true
        failures=$((failures + 1))
    fi
}

latest() {
    { find "$backup_dir" -name "novashop_olap_$1_*.dump" 2>/dev/null || true; } | sort | tail -n 1
}

full="$(latest full)"
partial="$(latest snapshots)"
if [[ -z "$full" || -z "$partial" ]]; then
    echo "FAIL  no full or no partial backup in $backup_dir"
    exit 1
fi
echo "full:    $full"
echo "partial: $partial"

echo "== Full backup, into an empty database"
new_scratch
ops/restore.sh "$full" "$scratch"
same "every table and view: owner, rights, count, content" \
    "$(inventory novashop_olap .)" "$(inventory "$scratch" .)"
same "rights on future tables" "$(default_rights novashop_olap)" "$(default_rights "$scratch")"

echo "== Real recovery: database rebuilt by the bootstrap, full backup, then the partial one"
new_scratch
# Not 30_access.sql: it also sets rights on the two real databases.
for script in 11_olap_schemas 21_oltp_src_tables 22_lots_charges; do
    docker compose exec -T pg-novashop psql -X -q -v ON_ERROR_STOP=1 -U postgres -d "$scratch" \
        -f "/sql/$script.sql" >/dev/null
done
ops/restore.sh "$full" "$scratch"
ops/restore.sh "$partial" "$scratch"
same "every table and view: owner, rights, count, content" \
    "$(inventory novashop_olap .)" "$(inventory "$scratch" .)"
same "rights on future tables" "$(default_rights novashop_olap)" "$(default_rights "$scratch")"

echo "== Partial backup alone, into an empty database"
new_scratch
ops/restore.sh "$partial" "$scratch"
same "the history: owner, rights, count, content" \
    "$(inventory novashop_olap '^snapshots$')" "$(inventory "$scratch" .)"

if ((failures > 0)); then
    echo "$failures check(s) failed"
    exit 1
fi
echo "All checks passed"
