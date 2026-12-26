#!/bin/sh
# Delete the sandbox. The nx-data volume stays.
set -eu
cd "$(dirname "$0")/../.."
. scripts/sandbox/env.sh
daytona delete "$name"
# Deletion is asynchronous, and an up.sh that runs too early would start the dying sandbox.
for _ in $(seq 60); do
  daytona info "$name" >/dev/null 2>&1 || exit 0
  sleep 2
done
echo "sandbox $name still exists after delete" >&2
exit 1
