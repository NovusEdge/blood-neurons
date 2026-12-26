#!/bin/sh
# The full gate. Runs inside the sandbox; new suites are appended here.
set -eu
blood --version | grep -q '0\.0\.23'
# A fresh sandbox has an empty package cache.
blood pkg fetch
blood check
blood lint
blood test
( cd tools/py && uv sync --frozen && uv run pytest -q )
if ls web/*_test.js >/dev/null 2>&1; then bun test web/; fi
