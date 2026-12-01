# Contributing

Use Python 3.9 or newer and uv for the locked development and release workflows. Run the following from the root of a Git checkout.

```sh
uv sync --locked
uv run --locked pytest -q
uv run --locked lotbound demo
uv run --locked python scripts/scan_release.py
```

A source distribution supports installing the package and running the offline demo. Use a Git checkout for the locked environment, history scan, and CI script.

## Install and run from a wheel

Build the wheel from a Git checkout and install it in a separate virtual environment. A GitHub Actions run triggered by a version tag retains the tested wheel, source archive, and `SHA256SUMS` as its `lotbound-<tag>-distributions` artifact. For a supplied artifact, verify the files with `shasum -a 256 -c SHA256SUMS` or `sha256sum -c SHA256SUMS` from their directory, then point the installation command to the extracted wheel.

```sh
uv build --wheel --no-sources --out-dir build/wheel
uv venv build/demo-venv
uv pip install --python build/demo-venv/bin/python --no-index --no-deps \
  build/wheel/lotbound-0.3.0-py3-none-any.whl
build/demo-venv/bin/lotbound demo --output build/installed-demo
```

On Windows, use `build/demo-venv/Scripts/python.exe` and `build/demo-venv/Scripts/lotbound.exe` for the virtual environment executables. To run the demo directly from source in PowerShell, use:

```powershell
$env:PYTHONPATH = 'src'
python -m lotbound demo
```

Both demos print upper bounds of **776** and **147** and produce the HTML report and certificates.

## Run CI checks

Run the full Ubuntu CI command locally from a clean checkout with `UV_PYTHON=3.12 bash scripts/ci.sh`. The command runs the tests and the locked quickstart without development dependencies, checks both tolerance outcomes, and verifies the tracked warehouse certificates. It builds the package and compares demo artifacts from the installed wheel and source distribution with the checkout's results. GitHub Actions runs the same script on Ubuntu ARM64 with Python 3.9, 3.12, and 3.14 and on Ubuntu x86-64 with Python 3.12.

The Windows job runs the locked pytest suite and full Git scan, checks the tracked certificates, scans the built archives, and reproduces the demo from the installed wheel. The macOS job exercises the CLI and native directory publication, including concurrent publishers and a destination that appears during staging. Both jobs use Python 3.12. A separate job regenerates the reference fixture with R 4.5.2.

Please include a small reproducer when reporting an incorrect bound. Use a synthetic CSV or an explicitly redistributable example. Changes to the probability or endpoint convention should include an independent reference calculation and tests of exact equality at `alpha`.

Check the base R reference fixture with `Rscript --vanilla scripts/verify_r_reference.R` using R 4.5.2. To refresh the fixture, run `Rscript --vanilla scripts/reference.R tests/fixtures/r_boundaries.csv`.

## Capture and check the demo

Use Ubuntu 24.04 ARM64 and Node 24.16.0 to reproduce the committed preview. The pinned Playwright, Chromium, and Inter font go under the ignored `build/` directory. The capture script verifies the font bytes and applies the font only to the desktop preview.

```sh
PYTHONPATH=src python3 -m lotbound demo
npm install --prefix build/playwright --no-save --no-package-lock playwright@1.66.0-alpha-2026-11-18 inter-ui@4.1.1
export PLAYWRIGHT_BROWSERS_PATH="$PWD/build/playwright-browsers"
build/playwright/node_modules/.bin/playwright install --only-shell chromium
PYTHONPATH=src python3 scripts/profile_io.py --comparison-report build/stress-report.html
node scripts/capture_report.mjs build/report.html build/report-captures build/stress-report.html
```

The script captures a desktop preview through the sampling coverage chart and a 320-pixel view. It checks page and table width with the reference CSV expanded and individual cells in a custom comparison with 64-character labels, million-unit counts, and maximum-precision alpha. The 320-pixel checks exercise the report's own fonts.

On Ubuntu ARM64, compare the fresh capture with `cmp build/report-captures/warehouse-report.png assets/warehouse-report.png`. For an intentional visual change, inspect both PNGs before replacing the committed desktop capture. Refresh `assets/warehouse-report.html` and the two `assets/warehouse-*.json` files from the demo when their generated content changes. CI checks the preview bytes and mobile layout on pushes and pull requests. The `browser_check` input controls the browser job in manually dispatched runs.

## Scan release content

Keep release text in English and remove identifying file metadata before committing. Stage intentional release changes before running the scan. It checks staged Git objects, local branch and tag names, and history reachable from local refs. Use a full checkout so the scan can inspect files removed by later commits. The CI script also scans the contents of the built wheel and source archive.

The text checks use patterns for CJK characters, email addresses, selected local path patterns, recognized credential formats, and common credential assignments. Set `LOTBOUND_PRIVATE_TERMS` in your local shell to one private name or identifier per line for case-insensitive literal matching. Diagnostics report categories and counts without printing matched text or affected ref names.

```sh
export LOTBOUND_PRIVATE_TERMS="$(printf '%s\n' 'Private Project Name' 'Internal Identifier')"
uv run --locked python scripts/scan_release.py
```
