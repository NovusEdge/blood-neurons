#!/bin/sh
# Run one shell command in the sandbox copy of this checkout and return its exit code.
# The sandbox merges stderr into stdout.
set -eu
cd "$(dirname "$0")/../.."
. scripts/sandbox/env.sh
# `daytona exec` joins its arguments with spaces and hands the string to a shell,
# so the command has to arrive as one quoted word.
quoted=$(printf %s "$*" | sed "s/'/'\\\\''/g")
# The venv lives beside the synced tree, so a sync never costs a reinstall.
exec daytona exec "$name" --cwd "$dir" --timeout 3600 -- \
  "NX_SANDBOX=$name NX_WORKDIR=$dir UV_PROJECT_ENVIRONMENT=$venv sh -lc '$quoted'"
