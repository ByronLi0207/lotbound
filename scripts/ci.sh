#!/usr/bin/env bash
set -euo pipefail

: "${UV_PYTHON:=3.12}"
export UV_PYTHON
uv lock --check
uv sync --locked
uv run --locked python --version
uv run --locked pytest -q
uv run --locked python scripts/scan_release.py

uv run --locked lotbound demo --output build/ci-demo
for design in uneven balanced; do
  uv run --locked lotbound verify "build/ci-demo/$design.json" \
    --plan "src/lotbound/data/warehouse-$design.csv"
done

uv build --no-sources --out-dir build/ci-dist
uv venv --clear build/ci-wheel-venv
uv pip install --python build/ci-wheel-venv/bin/python --no-index --no-deps build/ci-dist/*.whl
(
  cd build
  ci-wheel-venv/bin/lotbound demo --output ci-wheel-demo
  ci-wheel-venv/bin/lotbound verify ci-wheel-demo/uneven.json
)
for file in report.html uneven.json balanced.json; do
  cmp "build/ci-demo/$file" "build/ci-wheel-demo/$file"
done
printf '%s\n' 'Source and wheel demo artifacts are identical.'
