#!/usr/bin/env bash
# check_access.sh — Proves the access rules with real logins from the host, one per named user:
# analysts read marts and nothing else, engineers do everything without being superuser,
# dbt_ro reads the raw copy and the dev schemas. Changes nothing: every write is refused,
# matches no row, or is rolled back.
# Run: ops/check_access.sh (needs ops/set_passwords.sh done and one batch loaded by Airflow).
# Good when: it prints "OK" for every check and exits 0.
set -euo pipefail

export PGHOST=localhost PGPORT=5434
# English client messages; the server already answers in English.
export LC_ALL=C

failures=0

# -w: never prompt for a password; fail instead if ~/.pgpass does not provide it.
query() {
    local user="$1" db="$2" sql="$3"
    psql -X -w -q -tA -U "$user" -d "$db" -c "$sql" 2>&1 || true
}

report() {
    local passed="$1" name="$2" expected="$3" actual="$4"
    if [[ "$passed" == yes ]]; then
        echo "OK    $name"
    else
        echo "FAIL  $name"
        echo "      expected: $expected"
        echo "      actual:   ${actual//$'\n'/ ; }"
        failures=$((failures + 1))
    fi
}

returns() {
    local name="$1" expected="$2" actual="$3" passed=no
    [[ "$actual" == "$expected" ]] && passed=yes
    report "$passed" "$name" "$expected" "$actual"
}

# The reason must match too: a missing table or a wrong password is not a refusal.
refused() {
    local name="$1" reason="$2" actual="$3" passed=no
    [[ "$actual" == *"permission denied $reason"* ]] && passed=yes
    report "$passed" "$name" "permission denied $reason" "$actual"
}

# Tables and views of the schemas matching a pattern that the user cannot read.
unreadable() {
    local user="$1" pattern="$2"
    query "$user" novashop_olap "
        select count(*)
        from pg_class as c
        inner join pg_namespace as n on c.relnamespace = n.oid
        where n.nspname ~ '$pattern' and c.relkind in ('r', 'v')
            and not (has_schema_privilege(n.oid, 'usage') and has_table_privilege(c.oid, 'select'))"
}

# A table that engineer creates now, as each build does, must be readable at once: this fails
# if the default privileges are missing, even when every existing table has its grant.
future_table() {
    local reader="$1" schema="$2"
    returns "$reader will read the next table of $schema" "t" "$(query greg novashop_olap "
        begin;
        create table $schema.access_probe (id integer);
        select has_table_privilege('$reader', '$schema.access_probe', 'select');
        rollback")"
}

for user in lea samir; do
    echo "== $user (analyst)"
    returns "reads the 5 tables of marts, joined" "t" "$(query "$user" novashop_olap "
        select count(*) = (select count(*) from marts.fct_ventes)
        from marts.fct_ventes
        inner join marts.dim_client using (client_sk)
        inner join marts.dim_produit using (produit_sk)
        inner join marts.dim_categorie using (categorie_id)
        inner join marts.dim_date using (date_id)")"
    returns "no unreadable table in marts" "0" "$(unreadable "$user" '^marts$')"

    # "where false": the privilege is checked, but no row could change.
    refused "insert refused" "for table" "$(query "$user" novashop_olap \
        "insert into marts.dim_categorie select * from marts.dim_categorie where false")"
    refused "update refused" "for table" "$(query "$user" novashop_olap \
        "update marts.dim_categorie set libelle = libelle where false")"
    refused "delete refused" "for table" "$(query "$user" novashop_olap \
        "delete from marts.dim_categorie where false")"
    refused "truncate refused" "for table" "$(query "$user" novashop_olap \
        "begin; truncate marts.dim_categorie; rollback")"
    refused "create table refused" "for schema marts" "$(query "$user" novashop_olap \
        "begin; create table marts.access_probe (id integer); rollback")"
    refused "temporary table refused" "to create temporary tables" "$(query "$user" \
        novashop_olap "create temporary table access_probe (id integer)")"

    refused "snapshots refused" "for schema snapshots" "$(query "$user" novashop_olap \
        "select count(*) from snapshots.snap_clients")"
    refused "oltp_src refused" "for schema oltp_src" "$(query "$user" novashop_olap \
        "select count(*) from oltp_src.clients")"
    refused "staging refused" "for schema staging" "$(query "$user" novashop_olap \
        "select count(*) from staging.stg_ventes")"
    refused "cannot become engineer" "to set role" "$(query "$user" novashop_olap \
        "set role engineer")"
    refused "connection to the OLTP refused" "for database \"novashop_oltp\"" \
        "$(query "$user" novashop_oltp "select 1")"
done

for user in greg nora; do
    echo "== $user (engineer)"
    for target in novashop_oltp:oltp.categories novashop_olap:marts.dim_categorie; do
        db="${target%%:*}"
        table="${target#*:}"
        # The altered table was created by another account: all of them create as engineer.
        returns "creates, modifies and drops in $db" "done" "$(query "$user" "$db" "
            begin;
            set local lock_timeout = '5s';
            create schema access_probe;
            create table access_probe.t (id integer);
            insert into access_probe.t values (1);
            update access_probe.t set id = 2;
            delete from access_probe.t;
            drop table access_probe.t;
            drop schema access_probe;
            alter table $table add column access_probe integer;
            update $table set access_probe = 1;
            delete from $table where false;
            select 'done';
            rollback")"
    done
    returns "is not superuser, nor is engineer" "f" "$(query "$user" novashop_olap \
        "select bool_or(rolsuper) from pg_roles where rolname in (session_user, current_user)")"
done

echo "== Future tables"
for user in lea samir; do
    future_table "$user" marts
done
for schema in oltp_src dev_snapshots dev_staging dev_marts; do
    future_table dbt_ro "$schema"
done

echo "== dbt_ro (service account, read only)"
returns "reads the raw copy" "t" "$(query dbt_ro novashop_olap \
    "select count(*) > 0 from oltp_src.clients")"
returns "no unreadable table in oltp_src and dev_*" "0" \
    "$(unreadable dbt_ro '^(oltp_src|dev_.*)$')"
refused "insert refused" "for table" "$(query dbt_ro novashop_olap \
    "insert into oltp_src.categories select * from oltp_src.categories where false")"
refused "create table refused" "for schema dev_marts" "$(query dbt_ro novashop_olap \
    "begin; create table dev_marts.access_probe (id integer); rollback")"
refused "snapshots refused" "for schema snapshots" "$(query dbt_ro novashop_olap \
    "select count(*) from snapshots.snap_clients")"
refused "connection to the OLTP refused" "for database \"novashop_oltp\"" \
    "$(query dbt_ro novashop_oltp "select 1")"

if ((failures > 0)); then
    echo "$failures check(s) failed"
    exit 1
fi
echo "All checks passed"
