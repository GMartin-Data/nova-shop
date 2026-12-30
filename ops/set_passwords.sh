#!/usr/bin/env bash
# set_passwords.sh — Sets random passwords for the login accounts and stores them in ~/.pgpass.
# etl_service also gets a password file of its own, mounted read-only in the Airflow scheduler:
# ~/.config/nova_shop/pgpass (inside Docker, the server has another name and port).
# Run: ops/set_passwords.sh (needs the pg-novashop container up). Prints no secret.
# Needed again after the Docker volume is deleted: the passwords live in the server.
# Replayable: each run rotates the passwords and rewrites the matching lines of the two files,
# leaving every other line untouched. Airflow reads the new password at its next connection.
# Good when: ops/check_logins.sh passes.
set -euo pipefail

cd "$(dirname "$0")/.."

pgpass="${PGPASSFILE:-$HOME/.pgpass}"
airflow_pgpass="$HOME/.config/nova_shop/pgpass"
accounts=(etl_service dbt_ro greg nora lea samir)

# Every file created from here on is readable by its owner only.
umask 077
mkdir -p "$(dirname "$airflow_pgpass")"

# Replace the line of an account, written to a private temporary file then moved in one step.
store_password() {
    local file="$1" server="$2" account="$3" password="$4" tmp
    touch "$file"
    tmp="$(mktemp "$file.XXXXXX")"
    grep -v "^$server:\*:$account:" "$file" >"$tmp" || true
    printf '%s:*:%s:%s\n' "$server" "$account" "$password" >>"$tmp"
    mv "$tmp" "$file"
    # libpq ignores a password file readable by others.
    chmod 600 "$file"
}

for account in "${accounts[@]}"; do
    # Alphanumeric only: nothing to escape in SQL nor in ~/.pgpass (where : and \ are special).
    # Built with parameter expansion, not "| head": head would break the pipe under pipefail.
    raw="$(openssl rand -base64 48)"
    password="${raw//[^A-Za-z0-9]/}"
    password="${password:0:32}"

    # The statement goes through stdin (printf is a shell builtin): never as a command-line
    # argument, which any user can read with ps.
    printf "alter role %s password '%s';\n" "$account" "$password" |
        docker compose exec -T pg-novashop psql -X -q -v ON_ERROR_STOP=1 -U postgres -d postgres

    store_password "$pgpass" localhost:5434 "$account" "$password"
    if [[ "$account" == etl_service ]]; then
        store_password "$airflow_pgpass" pg-novashop:5432 "$account" "$password"
    fi
    echo "$account: password set, password file updated"
done
