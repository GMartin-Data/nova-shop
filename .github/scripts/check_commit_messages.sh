#!/usr/bin/env bash
# check_commit_messages.sh — Checks the message of every non-merge commit of a range with the
# conventional-pre-commit hook, the one git runs locally at the commit-msg stage.
# Why: `pre-commit run --all-files` runs only the pre-commit stage, and `git commit --no-verify`
# skips the local hook; the CI replays the message check on each commit instead.
# Run: .github/scripts/check_commit_messages.sh <base>..<head> (needs the full history). Read-only.
# Good when: every commit shows "Passed" and the script exits 0; one bad message exits 1.
set -euo pipefail

range="${1:?usage: $0 <base>..<head>}"
msg_file="$(mktemp)"
trap 'rm -f "$msg_file"' EXIT

failures=0
checked=0
# A for loop, not "while read": pre-commit could consume the loop's stdin.
for sha in $(git rev-list --no-merges --reverse "$range"); do
    echo "== $(git log -1 --format='%h %s' "$sha")"
    git log -1 --format=%B "$sha" >"$msg_file"
    if ! uv run pre-commit run conventional-pre-commit --hook-stage commit-msg \
        --commit-msg-filename "$msg_file"; then
        failures=$((failures + 1))
    fi
    checked=$((checked + 1))
done

echo "$checked commit(s) checked, $failures with a bad message"
((failures == 0))
