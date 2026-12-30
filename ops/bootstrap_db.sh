#!/usr/bin/env bash
# bootstrap_db.sh — Creates roles, the two databases (owned by engineer), their schemas,
# time zone and access rights, the OLTP tables and their raw copy in the warehouse.
# Run: ops/bootstrap_db.sh (from anywhere; needs the pg-novashop container up). Replayable.
# Good when: it ends with "Bootstrap done" and ops/check_foundation.sh passes.
# Connects as postgres through the container socket (trust auth inside the container):
# the superuser password is never needed on the host.
set -euo pipefail

cd "$(dirname "$0")/.."

psql_admin() {
    docker compose exec -T pg-novashop psql -X -v ON_ERROR_STOP=1 -U postgres "$@"
}

echo "== Roles"
psql_admin -d postgres -f /sql/00_roles.sql

echo "== Users"
psql_admin -d postgres -f /sql/01_users.sql

echo "== Databases"
# create database has no "if not exists" and cannot run inside a do block: guard it here.
for db in novashop_oltp novashop_olap; do
    exists="$(psql_admin -d postgres -tA -c "select 1 from pg_database where datname = '$db'")"
    if [[ "$exists" == "1" ]]; then
        echo "$db already exists"
    else
        psql_admin -d postgres -c "create database $db owner engineer"
    fi
done

echo "== Time zone"
psql_admin -d postgres -f /sql/02_timezone.sql

echo "== Schemas"
psql_admin -d novashop_oltp -f /sql/10_oltp_schema.sql
psql_admin -d novashop_olap -f /sql/11_olap_schemas.sql

echo "== OLTP tables"
psql_admin -d novashop_oltp -f /sql/20_oltp_tables.sql

echo "== Raw copy tables (OLAP)"
psql_admin -d novashop_olap -f /sql/21_oltp_src_tables.sql
psql_admin -d novashop_olap -f /sql/22_lots_charges.sql

echo "== Access rights"
psql_admin -d novashop_olap -f /sql/30_access.sql

echo "Bootstrap done"
