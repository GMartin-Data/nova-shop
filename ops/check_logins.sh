#!/usr/bin/env bash
# check_logins.sh — Checks that the login accounts log in from the host through the
# published port, with the password read from ~/.pgpass (never typed). Read-only.
# Run: ops/check_logins.sh (needs the pg-novashop container up and ops/set_passwords.sh done).
# Good when: it prints "OK" for every account and exits 0.
set -euo pipefail

export PGHOST=localhost PGPORT=5434

failures=0

check() {
    local user="$1" db="$2" expected="$3" actual
    # -w: never prompt for a password; fail instead if ~/.pgpass does not provide it.
    actual="$(psql -X -w -tA -U "$user" -d "$db" -c "select session_user, current_user" 2>&1 \
        || true)"
    if [[ "$actual" == "$expected" ]]; then
        echo "OK    $user on $db (session_user|current_user = $actual)"
    else
        echo "FAIL  $user on $db"
        echo "      expected: $expected"
        echo "      actual:   $actual"
        failures=$((failures + 1))
    fi
}

check etl_service novashop_olap "etl_service|engineer"
check etl_service novashop_oltp "etl_service|engineer"
check dbt_ro novashop_olap "dbt_ro|dbt_ro"
check greg novashop_olap "greg|engineer"
check nora novashop_olap "nora|engineer"
check lea novashop_olap "lea|lea"
check samir novashop_olap "samir|samir"

if ((failures > 0)); then
    echo "$failures check(s) failed"
    exit 1
fi
echo "All checks passed"
