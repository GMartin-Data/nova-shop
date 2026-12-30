#!/usr/bin/env bash
# check_foundation.sh — Checks the phase 1 foundation: roles, database and schema owners,
# time zone, raw copy tables, default role of etl_service and greg. Read-only.
# Run: ops/check_foundation.sh (from anywhere; needs the pg-novashop container up).
# Good when: it prints "OK" for every check and exits 0.
set -euo pipefail

cd "$(dirname "$0")/.."

# Query through the container socket (trust auth inside the container): no password needed.
query() {
    local user="$1" db="$2" sql="$3"
    docker compose exec -T pg-novashop psql -X -tA -U "$user" -d "$db" -c "$sql" 2>&1 || true
}

failures=0

check() {
    local name="$1" expected="$2" actual="$3"
    if [[ "$actual" == "$expected" ]]; then
        echo "OK    $name"
    else
        echo "FAIL  $name"
        echo "      expected: ${expected//$'\n'/ ; }"
        echo "      actual:   ${actual//$'\n'/ ; }"
        failures=$((failures + 1))
    fi
}

check "roles (name|login|superuser|member of)" \
    "analyst|f|f|
dbt_ro|t|f|
engineer|f|f|
etl_service|t|f|engineer
greg|t|f|engineer
lea|t|f|analyst
nora|t|f|engineer
samir|t|f|analyst" \
    "$(query postgres postgres "
        select r.rolname, r.rolcanlogin, r.rolsuper,
               coalesce(string_agg(g.rolname, ',' order by g.rolname), '')
        from pg_roles as r
        left join pg_auth_members as m on m.member = r.oid
        left join pg_roles as g on g.oid = m.roleid
        where r.rolname in ('engineer', 'analyst', 'etl_service', 'dbt_ro', 'greg', 'nora',
                            'lea', 'samir')
        group by r.rolname, r.rolcanlogin, r.rolsuper
        order by r.rolname")"

check "database owners" \
    "novashop_olap|engineer
novashop_oltp|engineer" \
    "$(query postgres postgres "
        select datname, datdba::regrole from pg_database
        where datname like 'novashop%' order by datname")"

check "OLTP schema owner" \
    "oltp|engineer" \
    "$(query postgres novashop_oltp "
        select nspname, nspowner::regrole from pg_namespace
        where nspname = 'oltp'")"

check "OLAP schema owners" \
    "dev_marts|engineer
dev_snapshots|engineer
dev_staging|engineer
marts|engineer
oltp_src|engineer
snapshots|engineer
staging|engineer" \
    "$(query postgres novashop_olap "
        select nspname, nspowner::regrole from pg_namespace
        where nspname in ('oltp_src', 'snapshots', 'staging', 'marts',
                          'dev_snapshots', 'dev_staging', 'dev_marts') order by nspname")"

for db in novashop_oltp novashop_olap; do
    check "time zone of $db" "Europe/Paris" "$(query postgres "$db" "show timezone")"
done

check "raw copy tables, loaded batches, and owners" \
    "categories|engineer
clients|engineer
lots_charges|engineer
produits|engineer
ventes|engineer" \
    "$(query postgres novashop_olap "
        select tablename, tableowner from pg_tables
        where schemaname = 'oltp_src' order by tablename")"

check "etl_service acts as engineer (session_user|current_user)" \
    "etl_service|engineer" \
    "$(query etl_service novashop_olap "select session_user, current_user")"

check "greg acts as engineer (session_user|current_user)" \
    "greg|engineer" \
    "$(query greg novashop_olap "select session_user, current_user")"

if ((failures > 0)); then
    echo "$failures check(s) failed"
    exit 1
fi
echo "All checks passed"
