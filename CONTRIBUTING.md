# Contributing

Use Python 3.9 or newer and uv for the locked development and release workflows. Run the following from the root of a Git checkout.

```sh
uv sync --locked
uv run --locked pytest -q
uv run --locked lotbound demo
uv run --locked python scripts/scan_release.py
```

A source distribution supports installing the package and running the offline demo. Use a Git checkout for the locked environment, history scan, and CI script.

Run the full Ubuntu CI command locally with `UV_PYTHON=3.12 bash scripts/ci.sh`. The command runs tests and the demo, verifies both certificates, builds the package, and compares the installed wheel's demo artifacts with the source results. GitHub Actions runs the same script on Ubuntu ARM64 with Python 3.9, 3.12, and 3.14.

Please include a small reproducer when reporting an incorrect bound. Use a synthetic CSV or an explicitly redistributable example. Changes to the probability or endpoint convention should include an independent reference calculation and tests of exact equality at `alpha`.

To refresh the base R reference fixture, use `Rscript --vanilla scripts/reference.R tests/fixtures/r_boundaries.csv`. To refresh the demo, copy the generated `build/report.html` to `assets/warehouse-report.html`. Capture the same page in a browser at a desktop viewport for the README image. Review the visible numbers and tabular layout at desktop and mobile widths. Keep release text in English and remove identifying file metadata before committing. Stage intentional release changes before running the scan. It reads the staged Git objects and the history reachable from local refs. Use a full checkout so files removed by later commits can still be checked. The CI script also scans the contents of the built wheel and source archive.
