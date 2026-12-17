#!/usr/bin/env bash
# Retry publication of an existing local generated commit without force-pushing.
set -euo pipefail
branch=${1:?branch required}
git check-ref-format "refs/heads/$branch"
for attempt in 1 2 3; do
    if git pull --rebase -q origin "$branch" && git push origin "HEAD:$branch"; then
        exit 0
    fi
    git rebase --abort 2>/dev/null || true
    printf 'Generated commit publication failed (attempt %s of 3).\n' "$attempt" >&2
    if (( attempt < 3 )); then
        sleep "$((attempt * 5))"
    fi
done
exit 1
