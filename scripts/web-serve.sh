#!/bin/sh
# Serve out/web at / and the packs at /packs/ on :8080 (or $NX_PORT), detached so it outlives the
# `daytona exec` session. Runs inside the sandbox.
# Preview URL, from the laptop: daytona preview-url "$NX_SANDBOX" --port 8080
#
# Packs come from NX_PACKS_DIR, which holds registry.json, or is "tiny" for the fixture pack
# staged in out/packs. Without it: /data/packs once a registry is there, else the fixture.
set -eu
cd "$(dirname "$0")/.."
packs="${NX_PACKS_DIR:-}"
port="${NX_PORT:-8080}"
if [ -z "$packs" ] && [ -f /data/packs/registry.json ]; then packs=/data/packs; fi
if [ -z "$packs" ] || [ "$packs" = tiny ]; then
  packs="$PWD/out/packs"
  rm -rf "$packs"
  mkdir -p "$packs"
  cp -r specs/fixtures/pack/tiny_zstd "$packs/tiny"
  python3 - "$packs" <<'EOF'
import json, sys
from pathlib import Path
root = Path(sys.argv[1])
manifest = json.loads((root / "tiny/manifest.json").read_text())
entry = {"name": "nx-tiny", "variant": "fixture", "descriptor_hash": manifest["descriptor_hash"],
         "neurons": manifest["descriptor"]["addressing"]["neuron_count"], "pack": "tiny/"}
(root / "registry.json").write_text(json.dumps({"format": "nx.registry", "version": 1, "models": [entry]}))
EOF
fi
mkdir -p out
# One server per port, so that the gate can serve beside a running preview.
config="out/Caddyfile.$port"
cat > "$config" <<EOF
{
	admin off
}
:$port {
	@fresh path */registry.json */manifest.json / /index.html *.js *.wasm
	header @fresh Cache-Control no-cache
	handle_path /packs/* {
		root * $packs
		file_server
	}
	handle {
		root * $PWD/out/web
		file_server
	}
}
EOF
pkill -f "caddy run --config $config " 2>/dev/null || true
while pgrep -f "caddy run --config $config " >/dev/null; do sleep 1; done
setsid nohup caddy run --config "$config" --adapter caddyfile >"/tmp/caddy-$port.log" 2>&1 &
for _ in $(seq 30); do
  curl -sf -o /dev/null "localhost:$port/packs/registry.json" && break
  sleep 1
done
echo "packs from $packs"
curl -sI -H 'Range: bytes=0-99' "localhost:$port/surface.wasm" | grep -E '^HTTP/1.1 206|^Content-Range'
