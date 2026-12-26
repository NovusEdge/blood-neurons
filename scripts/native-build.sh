#!/bin/sh
# Build a native `ui` program in the sandbox: native-build.sh <entry> <out-binary>.
set -eu
entry="$1"
out="$2"
mkdir -p "$(dirname "$out")"
blood build "$entry" --release -o "$out"
