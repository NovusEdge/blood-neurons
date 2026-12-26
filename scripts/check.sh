#!/bin/sh
# The full gate. Runs inside the sandbox; new suites are appended here.
set -eu
cd "${NX_WORKDIR:-$(dirname "$0")/..}"
# NX_SANDBOX picks a machine, so it has no effect once inside one.
export UV_PROJECT_ENVIRONMENT="${UV_PROJECT_ENVIRONMENT:-$PWD-venv}"
blood --version | grep -q '0\.0\.23'
# A fresh sandbox has an empty package cache.
blood pkg fetch
blood check
blood lint
# Tests of a package that depends on `ui` link its C, which needs the image's compiler wrapper.
BLOOD_CC=/usr/local/bin/nx-cc blood test
( cd tools/py && uv sync --frozen && uv run pytest -q )
if ls web/*_test.js >/dev/null 2>&1; then bun test web/; fi
