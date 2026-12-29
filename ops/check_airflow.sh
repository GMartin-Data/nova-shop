#!/usr/bin/env bash
# check_airflow.sh — Checks the Airflow stack: DAG imported without error, clock, access of
# the scheduler to the two databases with its own password file. Read-only.
# Run: ops/check_airflow.sh (from anywhere; needs `docker compose up -d --wait`).
# Good when: it prints "OK" for every check and exits 0.
set -euo pipefail

cd "$(dirname "$0")/.."

in_scheduler() {
    docker compose exec -T airflow-scheduler "$@" 2>&1 || true
}

failures=0

check() {
    local name="$1" expected="$2" actual="$3"
    if [[ "$actual" == *"$expected"* ]]; then
        echo "OK    $name"
    else
        echo "FAIL  $name"
        echo "      expected: $expected"
        echo "      actual:   ${actual//$'\n'/ ; }"
        failures=$((failures + 1))
    fi
}

check "no DAG import error" "No data found" "$(in_scheduler airflow dags list-import-errors)"
check "DAG novashop_lot registered" "novashop_lot" "$(in_scheduler airflow dags list -o plain)"
check "clock of the tasks" "$(TZ=Europe/Paris date +%z)" "$(in_scheduler date +%z)"

for db in novashop_oltp novashop_olap; do
    check "scheduler on $db (session_user, current_user)" "('etl_service', 'engineer')" \
        "$(in_scheduler /opt/nova/.venv/bin/python -c "
import psycopg
with psycopg.connect(dbname='$db') as conn:
    print(conn.execute('select session_user::text, current_user::text').fetchone())")"
done

if ((failures > 0)); then
    echo "$failures check(s) failed"
    exit 1
fi
echo "All checks passed"
