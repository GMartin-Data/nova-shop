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
export PATH=/usr/bin:/bin LC_ALL=C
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

# -w: fail instead of asking for a password. The timeout covers a running load, which locks
# the tables it reloads.
pg_dump -w --format=custom --lock-wait-timeout=60s "${selection[@]}" --file="$partial" "$db"

# A database just rebuilt has no history yet: its backup would look recent and be worthless,
# and the rotation would end up deleting the good ones.
contents="$(pg_restore --list "$partial")"
if [[ "$contents" != *"TABLE DATA snapshots "* ]]; then
    log "$kind: no table of the schema snapshots in the backup"
    exit 1
fi

mv "$partial" "$target"
log "$kind: $target ($(stat -c %s "$target") bytes)"

# Only after a success: when the backups fail, the last good ones stay, however old.
# The pattern also covers a *.partial file left by a power cut.
find "$backup_dir" -maxdepth 1 -type f -name "${db}_${kind}_*" \
    -mmin "+$((keep_days * 24 * 60))" -printf "$kind: deleted %f\n" -delete
