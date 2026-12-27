#!/bin/sh
# Build nx.web to wasm and stage the site in out/web. Runs inside the sandbox.
set -eu
cd "$(dirname "$0")/.."
mkdir -p out/web
blood pkg fetch
blood build nx.web --cdylib --target wasm32-unknown-unknown -o out/web/surface.wasm
cp web/index.html web/main.js web/bridge.js web/map_canvas.js out/web/
# The licences travel with every copy of the site.
cp LICENSE NOTICE out/web/
# The camera path of `?bench`.
cp replay/flythrough.json out/web/
rm -rf out/web/vendor
cp -r web/vendor out/web/vendor
# The WebGPU path fetches its shader next to render.js. It ships with the locked ui package.
ui_hash=$(awk '$1 == "name:" { dep = $2 } $1 == "hash:" && dep == "\"ui\"" { print $2 }' package.lock | tr -d '"' | cut -d: -f2)
cp "$HOME/.cache/blood/v1/pkgs/$ui_hash/linux/shaders.wgsl.inc" out/web/vendor/ui-web/ui.wgsl
