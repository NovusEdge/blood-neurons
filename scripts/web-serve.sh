#!/bin/sh
# Serve out/web on :8080, detached so it outlives the `daytona exec` session. Runs inside the sandbox.
# Preview URL, from the laptop: daytona preview-url "$NX_SANDBOX" --port 8080
set -eu
cd "$(dirname "$0")/.."
if ! curl -sf -o /dev/null localhost:8080/testdata/range.bin; then
  setsid nohup caddy file-server --root "$PWD/out/web" --listen :8080 >/tmp/caddy.log 2>&1 &
fi
for _ in $(seq 30); do
  curl -sf -o /dev/null localhost:8080/testdata/range.bin && break
  sleep 1
done
curl -sI -H 'Range: bytes=100-199' localhost:8080/testdata/range.bin | grep -E '^HTTP/1.1 206|^Content-Range'
