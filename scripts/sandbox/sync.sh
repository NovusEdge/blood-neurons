#!/bin/sh
# Mirror the working tree (tracked and untracked, not ignored) into the sandbox.
set -eu
cd "$(dirname "$0")/../.."
. scripts/sandbox/env.sh
tmp="$(mktemp -d "$PWD/.sync.XXXXXX")"
trap 'rm -rf "$tmp"' EXIT
git ls-files -co --exclude-standard -z | tar --null --ignore-failed-read -T - -czf "$tmp/tree.tgz"
base64 -w0 "$tmp/tree.tgz" | split -b 60000 - "$tmp/part."
upload="$dir.b64"
daytona exec "$name" -- "mkdir -p $dir && rm -f $upload"
# `daytona exec` has no file copy, and one argument is limited to 128 KiB.
for part in "$tmp"/part.*; do
  daytona exec "$name" -- "printf %s $(cat "$part") >> $upload"
done
# Build caches stay across syncs; every other file is replaced so deletions propagate.
daytona exec "$name" -- "cd $dir &&
  find . \\( -name .venv -o -name .blood -o -name target -o -name out -o -name node_modules \\) -prune -o ! -type d -exec rm -f {} + &&
  find . -mindepth 1 -type d -empty -delete &&
  base64 -d $upload | tar -xzf - && rm $upload"
