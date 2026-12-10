#!/usr/bin/env bash
set -euo pipefail

: "${UV_PYTHON:=3.12}"
export UV_PYTHON
uv lock --check
uv sync --locked
uv run --locked python --version
uv run --locked pytest -q

if [[ "${LOTBOUND_PACKAGE_SMOKE:-true}" != true ]]; then
  exit 0
fi

uv build --no-sources --clear --out-dir build/ci-dist
uv venv --clear build/ci-wheel-venv
uv pip install --python build/ci-wheel-venv/bin/python --no-index --no-deps build/ci-dist/*.whl
uv venv --clear build/ci-sdist-venv
# Reuse the build backend cached by uv build.
uv pip install --offline --python build/ci-sdist-venv/bin/python --no-deps build/ci-dist/*.tar.gz

(
  unset PYTHONPATH
  cd build
  for distribution in wheel sdist; do
    command="ci-$distribution-venv/bin/lotbound"
    output="ci-$distribution-demo"
    "$command" demo --output "$output"
    test -s "$output/report.html"
    for design in uneven balanced; do
      "$command" verify "$output/$design.json" --alpha 0.05 \
        --plan "../src/lotbound/data/warehouse-$design.csv"
    done
  done
)
printf '%s\n' 'Installed wheel and source archive passed the demo and verification.'
