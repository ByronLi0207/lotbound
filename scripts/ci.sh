#!/usr/bin/env bash
set -euo pipefail

: "${UV_PYTHON:=3.12}"
export UV_PYTHON
uv lock --check
uv sync --locked
uv run --locked python --version
uv run --locked pytest -q
uv run --locked python scripts/scan_release.py

mkdir -p build
quickstart=$(mktemp -d build/ci-quickstart.XXXXXX)
(
  export UV_PROJECT_ENVIRONMENT="$PWD/$quickstart/venv"
  uv sync --locked --no-dev
  uv run --locked --no-dev lotbound assess examples/design.csv \
    --alpha 0.05 --tolerance-count 4 --json > "$quickstart/assess.json"
  uv run --locked --no-dev lotbound audit examples/plan.csv \
    --design examples/design.csv --alpha 0.05 --tolerance-count 4 \
    --output-dir "$quickstart/inspection" --json > "$quickstart/audit.json"
  uv run --locked --no-dev lotbound audit examples/plan.csv \
    --design examples/design.csv --alpha 0.05 --tolerance-count 4 \
    --certificate "$quickstart/inspection-files/certificate.json" \
    --report "$quickstart/inspection-files/report.html" \
    --decision "$quickstart/inspection-files/decision.json" > "$quickstart/audit-files.log"
  for file in certificate.json report.html decision.json; do
    cmp "$quickstart/inspection/$file" "$quickstart/inspection-files/$file"
  done
  printf '%s\n' 'Atomic bundle and explicit file outputs are identical.'
  uv run --locked --no-dev lotbound verify "$quickstart/inspection/certificate.json" \
    --decision "$quickstart/inspection/decision.json" --plan examples/plan.csv \
    --alpha 0.05 --tolerance-count 4 --json > "$quickstart/verify-4.json"
  uv run --locked --no-dev lotbound verify "$quickstart/inspection/certificate.json" \
    --plan examples/plan.csv --alpha 0.05 --tolerance-count 3 --json > "$quickstart/verify-3.json"

  uv run --locked --no-dev python - "$quickstart" <<'PY'
import json
import sys
from pathlib import Path

directory = Path(sys.argv[1])


def read(name):
    return json.loads((directory / name).read_text(encoding="utf-8"))


assessment = read("assess.json")
assert assessment["alpha"] == "1/20" and assessment["tolerance_count"] == 4
assert assessment["first_unacceptable"] == 5
assert assessment["maximum_miss_probability"] == "1/25"
assert assessment["zero_findings_support_tolerance"] is True

for filename, tolerance, supported in [
    ("audit.json", 4, True),
    ("verify-4.json", 4, True),
    ("verify-3.json", 3, False),
]:
    result = read(filename)
    assert result["population"] == 10 and result["sample"] == 5, filename
    assert result["observed_exceptions"] == 0 and result["alpha"] == "1/20", filename
    assert result["upper_bound"] == 4 and result["first_excluded"] == 5, filename
    assert result["tolerance_count"] == tolerance and result["tolerance_met"] is supported, filename
    if filename.startswith("verify-"):
        assert result["certificate_valid"] is True, filename

print("Locked quickstart verified with tolerance 4 supported and tolerance 3 insufficient.")
PY
)

uv run --locked lotbound demo --output build/ci-demo
cmp build/ci-demo/report.html assets/warehouse-report.html
for design in uneven balanced; do
  cmp "build/ci-demo/$design.json" "assets/warehouse-$design.json"
  uv run --locked lotbound verify "assets/warehouse-$design.json" --alpha 0.05 \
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
