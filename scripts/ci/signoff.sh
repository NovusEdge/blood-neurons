#!/usr/bin/env bash
# Fails when a commit in the range has no Signed-off-by line. The forge has no such check of its own.
#   scripts/ci/signoff.sh <A..B>
set -euo pipefail

range="${1:?usage: scripts/ci/signoff.sh <A..B>}"

# In a shallow clone, git log stops at the boundary without an error, so commits past it would go unchecked.
if ! git merge-base "${range%%..*}" "${range##*..}" >/dev/null 2>&1; then
  echo "The two ends of $range share no commit in the fetched history. Rebase onto the target branch." >&2
  exit 1
fi

# With a separator the trailers print on the commit's own line, so a commit without one is a line of one field.
missing=$(git log --no-merges --format='%h %(trailers:key=Signed-off-by,valueonly,unfold,separator=%x2C)' "$range" | awk 'NF < 2 { print $1 }')

if [ -n "$missing" ]; then
  echo "These commits have no Signed-off-by line. Make each commit with: git commit -s" >&2
  git log --no-walk --format='  %h %s' $missing >&2
  exit 1
fi
echo "all commits signed off"
