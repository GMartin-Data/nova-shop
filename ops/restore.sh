#!/usr/bin/env bash
# restore.sh — Restores a backup made by ops/backup.sh into a database that exists already.
# REPLACES what the backup contains (tables, data, rights); leaves the other schemas alone.
# Run: ops/restore.sh FILE DATABASE   (no default: the target is always written in full).
# One transaction: a failure leaves the database as it was. Replayable.
# Good when: it prints "Restored" and exits 0. Real recovery: docs/sauvegardes.md.
set -euo pipefail

if (($# != 2)); then
    echo "usage: ops/restore.sh FILE DATABASE" >&2
    exit 2
fi
file="$1"
db="$2"

# PostgreSQL 18 tools first, like the server: Debian's wrapper would pick the newest installed.
export PATH="/usr/lib/postgresql/18/bin:$PATH" LC_ALL=C
export PGHOST=localhost PGPORT=5434 PGUSER=etl_service

pg_restore -w --clean --if-exists --single-transaction --dbname="$db" "$file"
echo "Restored $file into $db"
