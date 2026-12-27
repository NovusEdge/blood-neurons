#!/bin/sh
# Create the dev sandbox, or start it again after auto-stop.
set -eu
cd "$(dirname "$0")/../.."
. scripts/sandbox/env.sh
if daytona info "$name" >/dev/null 2>&1; then
  daytona start "$name"
else
  daytona volume list | grep -q nx-data || daytona volume create nx-data
  daytona create --name "$name" -f sandbox/Dockerfile -c sandbox/wgpu-cc -c sandbox/toolchain.sh \
    --cpu 4 --memory 8 --disk 10 --auto-stop 30 -v nx-data:/data
fi
# Lookup by name can answer "not found" for a while after a delete and re-create.
for _ in $(seq 90); do
  daytona exec "$name" -- true >/dev/null 2>&1 && exit 0
  sleep 2
done
echo "sandbox $name does not accept commands" >&2
exit 1
