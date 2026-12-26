#!/bin/sh
# Delete the sandbox. The nx-data volume stays.
set -eu
cd "$(dirname "$0")/../.."
. scripts/sandbox/env.sh
daytona delete "$name"
