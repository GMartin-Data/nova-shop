#!/usr/bin/env bash
# backup.sh — Backs up the warehouse with pg_dump into a time-stamped file, then deletes the
# backups of the same kind that are too old.
#   ops/backup.sh full        whole database novashop_olap, kept 14 days
#   ops/backup.sh snapshots   schema snapshots only (the history, found nowhere else), kept 7 days
# Run: by cron (ops/install_crontab.sh), or by hand. Each run adds a file, whatever the others.
# The password comes from ~/.pgpass, read by libpq. BACKUP_DIR changes the target folder.
# Good when: it prints the name of the file and exits 0; ops/check_restore.sh proves the content.
set -euo pipefail

# cron gives almost no environment: set here everything the script relies on.
# PostgreSQL 18 tools first, like the server: Debian's wrapper would pick the newest installed.
export PATH=/usr/lib/postgresql/18/bin:/usr/bin:/bin LC_ALL=C
export PGHOST=localhost PGPORT=5434 PGUSER=etl_service

cd "$(dirname "$0")/.."

log() {
    echo "$(date '+%Y-%m-%d %H:%M:%S') $*"
}

case "${1:-}" in
    full)
        keep_days=14
        selection=()
        ;;
    snapshots)
        keep_days=7
        selection=(--schema=snapshots)
        ;;
    *)
        echo "usage: ops/backup.sh full|snapshots" >&2
        exit 2
        ;;
esac
kind="$1"
db="${BACKUP_DB:-novashop_olap}"
backup_dir="${BACKUP_DIR:-data/backups}"

# Personal data inside: folder and files for their owner only.
umask 077
mkdir -p "$backup_dir"

target="$backup_dir/${db}_${kind}_$(date +%Y%m%dT%H%M%S).dump"
partial="$target.partial"

# The final name appears only once the backup is complete: a *.dump file is always whole.
finish() {
    local code=$?
    if ((code != 0)); then
        rm -f "$partial"
        log "$kind: FAILED (exit code $code)"
    fi
}
trap finish EXIT
trap 'exit 143' TERM INT HUP

# Changes each time a table is truncated or recreated, which is what a load does.
storage() {
    psql -X -w -tA -v ON_ERROR_STOP=1 -d "$db" -c "
        select md5(string_agg(c.oid || ':' || c.relfilenode, ',' order by c.oid))
        from pg_class as c
        inner join pg_namespace as n on c.relnamespace = n.oid
        where c.relkind = 'r' and n.nspname !~ '^(pg_|information_schema)'"
}

# Succeeds if every table of the schema snapshots has at least one row in the archive.
has_history() {
    pg_restore --data-only --schema=snapshots --file=- "$partial" | awk '
        in_table && /^\\\.$/ { if (rows == 0) empty++; in_table = 0; next }
        in_table { rows++; next }
        /^COPY / { in_table = 1; rows = 0; tables++ }
        END { exit (tables == 0 || empty > 0) }'
}

# A table truncated by a load after pg_dump took its snapshot is dumped EMPTY, without an error
# (TRUNCATE ignores snapshots). So a dump that crossed a load is thrown away and made again.
# -w: fail instead of asking for a password.
attempts=3
for ((attempt = 1; ; attempt++)); do
    before="$(storage)"
    pg_dump -w --format=custom --lock-wait-timeout=60s "${selection[@]}" --file="$partial" "$db"
    after="$(storage)"
    [[ "$after" != "$before" ]] || break
    if ((attempt == attempts)); then
        log "$kind: a load was running at each of the $attempts attempts"
        exit 1
    fi
    log "$kind: a load was running, trying again"
    sleep "${RETRY_DELAY:-60}"
done

# Missing or emptied history: the backup would look recent and be worthless, and the rotation
# would end up deleting the good ones.
if ! has_history; then
    log "$kind: no history in the backup (table of the schema snapshots missing or empty)"
    exit 1
fi

mv "$partial" "$target"
log "$kind: $target ($(stat -c %s "$target") bytes)"

# Only after a success: when the backups fail, the last good ones stay, however old.
# The pattern also covers a *.partial file left by a power cut.
find "$backup_dir" -maxdepth 1 -type f -name "${db}_${kind}_*" \
    -mmin "+$((keep_days * 24 * 60))" -printf "$kind: deleted %f\n" -delete
