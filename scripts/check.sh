#!/bin/sh
# The full gate. Runs inside the sandbox; new suites are appended here.
set -eu
cd "${NX_WORKDIR:-$(dirname "$0")/..}"
# NX_SANDBOX picks a machine, so it has no effect once inside one.
export UV_PROJECT_ENVIRONMENT="${UV_PROJECT_ENVIRONMENT:-$PWD-venv}"
blood --version | grep -q '0\.0\.24'
# A fresh sandbox has an empty package cache.
blood pkg fetch
blood check
blood lint
blood test
( cd tools/py && uv sync --frozen && uv run pytest -q )
if ls web/*_test.js >/dev/null 2>&1; then bun test web/; fi
# The Python validator reads what the Blood packer writes.
blood run nx.packer.main -- specs/fixtures/dataset/tiny out/tiny-pack
( cd tools/py && uv run python -m nx_tools.validate_pack ../../out/tiny-pack )
# The web app in a browser, on the fixture pack, where Chromium is installed
# (`uv run --with playwright playwright install --with-deps chromium`).
if ls -d "${PLAYWRIGHT_BROWSERS_PATH:-$HOME/.cache/ms-playwright}"/chromium* >/dev/null 2>&1; then
  sh scripts/web-build.sh
  NX_PACKS_DIR=tiny NX_PORT=8099 sh scripts/web-serve.sh
  trap 'pkill -f "caddy run --config out/Caddyfile.8099 " || true' EXIT
  ( cd tools/py && NX_URL=http://localhost:8099/ uv run --with playwright python -m nx_tools.web_e2e )
else
  echo "web e2e: skipped, no Chromium"
fi
# The flythrough on the real pack, where one is at hand: NX_GOLDEN_PACK, else a copy at
# /work/pack (reading the volume takes minutes a pass), else the volume.
golden=replay/golden/flythrough.native.sha256
pack="${NX_GOLDEN_PACK:-/work/pack}"
[ -f "$pack/manifest.json" ] || pack=/data/packs/qwen3.5-4b/bf16-v2
if [ -f "$pack/manifest.json" ]; then
  want=$(sed -n 's/^# pack manifest sha256: //p' "$golden")
  if [ "$(sha256sum < "$pack/manifest.json" | cut -d' ' -f1)" != "$want" ]; then
    echo "golden: $pack is not the pack $golden was made from" >&2
    exit 1
  fi
  sh scripts/native-build.sh nx.native.main out/golden/nx-native
  out/golden/nx-native --take replay/flythrough.json --pack "$pack" --frame-hashes out/golden/flythrough.sha256
  grep -v '^#' "$golden" | cmp - out/golden/flythrough.sha256
  echo "golden flythrough: same frames ($pack)"
else
  echo "golden flythrough: skipped, no real pack"
fi
