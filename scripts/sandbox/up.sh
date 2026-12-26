#!/bin/sh
# Create the dev sandbox, or start it again after auto-stop.
set -eu
cd "$(dirname "$0")/../.."
. scripts/sandbox/env.sh
if daytona info "$name" >/dev/null 2>&1; then
  daytona start "$name"
  exit 0
fi
daytona volume list | grep -q nx-data || daytona volume create nx-data
daytona create --name "$name" -f sandbox/Dockerfile -c sandbox/wgpu-cc \
  --cpu 4 --memory 8 --disk 10 --auto-stop 30 -v nx-data:/data
