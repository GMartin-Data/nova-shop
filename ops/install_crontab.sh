#!/usr/bin/env bash
# install_crontab.sh — Adds the two backup lines to the crontab of the current user. Every other
# line stays as it is; the previous crontab is copied to data/ first.
# Run: ops/install_crontab.sh. Replayable: changes nothing when the two lines are up to date.
# Good when: it prints the two lines and exits 0. Removal: docs/sauvegardes.md.
set -euo pipefail

# A crontab may hold secrets of other jobs: its copy is for the owner only.
umask 077

cd "$(dirname "$0")/.."

job="$PWD/ops/backup.sh"
log="$PWD/data/backup.log"
# Minute 20: away from the daily load, which starts at 12:00. The full backup follows it.
lines="20 */4 * * * \"$job\" snapshots >> \"$log\" 2>&1
35 12 * * * \"$job\" full >> \"$log\" 2>&1"

# crontab -l fails when the user has none yet: any other error must stop here, or the
# existing lines would be lost.
if ! current="$(crontab -l 2>&1)"; then
    if [[ "$current" != "no crontab for"* ]]; then
        echo "$current" >&2
        exit 1
    fi
    current=""
fi

others="$(grep -vF "$job" <<<"$current" || true)"
wanted="${others:+$others$'\n'}$lines"

if [[ "$current" == "$wanted" ]]; then
    echo "Crontab already up to date:"
else
    copy="data/crontab_$(date +%Y%m%dT%H%M%S).txt"
    printf '%s\n' "$current" >"$copy"
    printf '%s\n' "$wanted" | crontab -
    echo "Crontab updated, previous one in $copy:"
fi
crontab -l | grep -F "$job"
