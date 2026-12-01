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
cmp build/ci-demo/report.html assets/warehouse-report.html
for design in uneven balanced; do
  uv run --locked lotbound verify "build/ci-demo/$design.json" --alpha 0.05 \
    --plan "src/lotbound/data/warehouse-$design.csv"
done

uv build --no-sources --out-dir build/ci-dist
uv run --locked python scripts/scan_release.py --archives build/ci-dist/*.whl build/ci-dist/*.tar.gz
uv venv --clear build/ci-wheel-venv
uv pip install --python build/ci-wheel-venv/bin/python --no-index --no-deps build/ci-dist/*.whl
uv venv --clear build/ci-sdist-venv
# Reuse the pinned build backend cached by uv build above.
uv pip install --offline --python build/ci-sdist-venv/bin/python --no-deps build/ci-dist/*.tar.gz
(
  cd build
  ci-wheel-venv/bin/lotbound demo --output ci-wheel-demo
  ci-wheel-venv/bin/lotbound verify ci-wheel-demo/uneven.json --alpha 0.05
  ci-sdist-venv/bin/lotbound demo --output ci-sdist-demo
  for design in uneven balanced; do
    ci-sdist-venv/bin/lotbound verify "ci-sdist-demo/$design.json" --alpha 0.05
  done
)
for file in report.html uneven.json balanced.json; do
  cmp "build/ci-demo/$file" "build/ci-wheel-demo/$file"
  cmp "build/ci-demo/$file" "build/ci-sdist-demo/$file"
done
printf '%s\n' 'Source, wheel and source archive demo artifacts are identical.'
