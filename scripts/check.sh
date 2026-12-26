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
