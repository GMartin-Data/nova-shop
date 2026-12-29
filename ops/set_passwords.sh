#!/usr/bin/env bash
# set_passwords.sh — Sets random passwords for the login accounts and stores them in ~/.pgpass.
# Run: ops/set_passwords.sh (needs the pg-novashop container up). Prints no secret.
# Needed again after the Docker volume is deleted: the passwords live in the server.
# Replayable: each run rotates the passwords and rewrites the matching ~/.pgpass lines,
# leaving every other line untouched.
# Good when: ops/check_logins.sh passes.
set -euo pipefail

cd "$(dirname "$0")/.."

pgpass="${PGPASSFILE:-$HOME/.pgpass}"
host=localhost
port=5434
accounts=(etl_service dbt_ro greg)

# Every file created from here on is readable by its owner only.
umask 077
touch "$pgpass"
# libpq ignores a password file readable by others.
chmod 600 "$pgpass"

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

    # Replace this account's line, written to a private temporary file then moved in one step.
    tmp="$(mktemp "$pgpass.XXXXXX")"
    grep -v "^$host:$port:\*:$account:" "$pgpass" >"$tmp" || true
    printf '%s:%s:*:%s:%s\n' "$host" "$port" "$account" "$password" >>"$tmp"
    mv "$tmp" "$pgpass"
    chmod 600 "$pgpass"

    echo "$account: password set, ~/.pgpass updated"
done
