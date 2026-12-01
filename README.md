# LotBound

LotBound computes an exact finite-population upper bound after a stratified random inspection finds zero exceptions.

From the repository root with **Python 3.9 or newer**, run the demo.

```sh
PYTHONPATH=src python3 -m lotbound demo
```

The demo prints upper bounds of **776** and **147** and writes `build/report.html`. [Uneven plan CSV](src/lotbound/data/warehouse-uneven.csv), [proportional plan CSV](src/lotbound/data/warehouse-balanced.csv).

![LotBound bound and decision cards showing 776 and 147 exceptions for two 200-item warehouse sampling plans.](assets/warehouse-report.png)

[Download the standalone HTML demo](assets/warehouse-report.html?raw=1) and open it in a browser.

Both plans inspect **200 of 10,000** units in a synthetic warehouse. After zero findings in each plan, the upper bounds at 95% nominal confidence are **776** exceptions for the uneven plan and **147** for the proportional plan. Under the uneven plan, placing all 776 exceptions in Returns has about a **5.000200%** chance of producing zero findings. With 777 exceptions, even the most favorable placement misses them all less than 5% of the time.

| Sampling allocation | Upper count | First excluded count | Worst-case miss chance at first excluded count (rounded) |
| --- | ---: | ---: | ---: |
| Uneven | 776 (7.76%) | 777 | 4.955556% |
| Proportional | 147 (1.47%) | 148 | 4.919499% |

For a preset tolerance of **2%** (200 exceptions), zero findings under the proportional plan put its upper bound below tolerance. The uneven plan leaves values above tolerance within its bound. A simple random sample of 200 units from the entire lot, treated as one stratum, also gives an upper bound of **147** in this example. Fixed-quota inspections use their actual per-stratum samples in the calculation.

If your samples have fixed quotas by batch, site, or warehouse zone, the chance of missing every exception depends on where the exceptions are. LotBound maximizes that chance over all allowed placements, then returns the cutoff and an allocation that attains it. You can share the exact calculation as a JSON certificate or show the sampling coverage and allocation in an offline HTML report.

## Installation and tests

In PowerShell, run the same source demo with these commands.

```powershell
$env:PYTHONPATH = 'src'
python -m lotbound demo
```

Open `build/report.html` in a browser. The same command writes `build/uneven.json` and `build/balanced.json`. The demo requires no runtime packages, network access, or credentials. The bundled CSVs are synthetic, created for this project, and distributed under its MIT license.

To install the command into the project's virtual environment with [uv](https://docs.astral.sh/uv/), run `uv sync --locked --no-dev`, then use `uv run --locked --no-dev lotbound` as shown below. An installed wheel also provides the `lotbound` command and both demo plans.

From a Git checkout, install the locked development dependencies and run the test suite.

```sh
uv sync --locked
uv run --locked pytest -q
```

The contributor guide includes the full Linux CI and release checks. [Contributing](CONTRIBUTING.md)

### Install from a wheel

Build the wheel from a checkout and install it in a separate environment. If you already have a wheel and its supplied `SHA256SUMS`, check the files with `shasum -a 256 -c SHA256SUMS` or `sha256sum -c SHA256SUMS` from the archive directory. Then create the environment and point the installation command to your wheel. The wheel has no runtime dependencies.

```sh
uv build --wheel --no-sources --out-dir build/wheel
uv venv build/demo-venv
uv pip install --python build/demo-venv/bin/python --no-index --no-deps \
  build/wheel/lotbound-0.1.0-py3-none-any.whl
build/demo-venv/bin/lotbound demo --output build/installed-demo
```

On Windows, the virtual environment executables are `build/demo-venv/Scripts/python.exe` and `build/demo-venv/Scripts/lotbound.exe`.
The installed demo prints upper bounds of **776** and **147** and saves the report and certificates in `build/installed-demo`.

## Assess a design before inspection

Use a design CSV with three columns. Save the following as `design.csv`.

```csv
stratum,population,sample
Front,5,4
Back,5,1
```

```sh
uv run --locked --no-dev lotbound assess design.csv --alpha 0.05 --tolerance-count 4
```

For a tolerance of 4, the first unacceptable total is **5**. The maximum chance of missing all 5 exceptions is **4% (1/25)**. Since that is within the risk limit of 5%, zero findings would support the tolerance. When `T` equals the lot size, there is no unacceptable total to assess.

## Use your own inspection

1. Before inspecting, set the maximum acceptable exception count `T` and the risk threshold `alpha`.
2. Use a complete sampling frame in which every unit in the lot belongs to exactly one stratum. Include unsampled strata. Establish uniform random selection without replacement independently within each stratum and verify that inspection classifies each sampled unit correctly. The CSV records stratum names and counts, so the sampling and classification checks occur separately.
3. After zero findings, pass `--tolerance-count T` to print the decision or compare the inclusive upper bound with `T` directly. If `upper <= T`, the result supports the tolerance at the stated nominal confidence level under that design. If `upper > T`, the zero findings are insufficient to establish the tolerance.

Prepare a UTF-8 CSV up to 128 KiB with one row per stratum. Use the exact header and column order shown below. LotBound trims leading and trailing whitespace from stratum names before checking uniqueness. Enter zero in the `exceptions` column after a zero-finding inspection. Set `sample` to zero for an unsampled stratum and include it in the population.

```csv
stratum,population,sample,exceptions
Front,5,4,0
Back,5,1,0
```

Save this as `plan.csv`, then run:

```sh
uv run --locked --no-dev lotbound audit plan.csv --alpha 0.05 --tolerance-count 4 \
  --certificate build/audit.json --report build/audit.html
uv run --locked --no-dev lotbound verify build/audit.json --plan plan.csv --alpha 0.05 --tolerance-count 4
```

This example prints an upper count of **4** and a first excluded count of **5**. The upper bound equals the preset tolerance of 4 and supports it. A tolerance of 3 yields insufficient evidence. `--tolerance-count` accepts any integer from zero through the lot size. The certificate contains exact rational probabilities and placements at both the retained and excluded endpoints. The verifier checks the two placements by local exchange inequalities and recomputes their probabilities without rerunning the allocation search. Verification prints the recorded risk threshold as a percentage and an exact fraction. Keep the preset tolerance in the inspection record and pass it to `verify` to assess the certified bound against it. Use `--plan` and `--alpha` to require a match with the agreed design and threshold. Specify output paths that refer to distinct files from one another and from the input plan. [Certificate fields and verification](docs/certificate.md).

### Compare two plans

Pass two zero-finding CSVs with the same stratum names and population sizes. Sample sizes and row order can differ. The command prints each sample budget and its bound at a shared risk threshold, conditional on the zero-finding outcome under each plan. Add `--report` for a side-by-side report. `--primary-label` and `--comparison-label` accept shareable labels of up to 64 printable characters.

```sh
uv run --locked --no-dev lotbound compare src/lotbound/data/warehouse-uneven.csv \
  src/lotbound/data/warehouse-balanced.csv --alpha 0.05 --tolerance-count 200 \
  --primary-label Uneven --comparison-label Proportional --report build/comparison.html
```

Add `--json` to `audit` or `compare` for machine-readable summaries, including the tolerance count and decision for each plan. [JSON output fields](docs/certificate.md#cli-json-summaries).

For a Python-based comparison before inspection, when `T` is less than the lot size, evaluate `worst_case(strata, T + 1)` at the first unacceptable count. If its maximum miss probability is at most `alpha`,
zero findings would put the upper bound at or below `T`. At `T = 200`, the warehouse plans give about **63.82%** for the uneven plan
and **1.65%** for the proportional plan at 201 exceptions. [Runnable plan assessment](docs/python-api.md#assess-a-plan-before-inspection).

### Python

```python
from fractions import Fraction
from lotbound import Stratum, audit, verify, worst_case

strata = [Stratum("Front", 5, 4), Stratum("Back", 5, 1)]
result = audit(strata, alpha=Fraction(1, 20))
assert result.upper.total == 4
assert result.upper.defects == (0, 4)
assert worst_case(strata, 5).probability == Fraction(1, 25)
assert verify(result)
```

[Python API reference](docs/python-api.md) covers validation, return types, and ties.

## Assumptions and limits

- The strata cover the whole lot without overlaps. Each stratum's sample is fixed in size, drawn uniformly without replacement and independently of the other strata. Each inspected unit is classified correctly as conforming or exceptional.
- The result is a one-sided frequentist confidence bound for the total number of exceptional units across the strata. The upper endpoint is inclusive. A total is excluded when its maximum miss probability is at most `alpha`. Across repeated samples under the design, the procedure covers the true count at least `1 - alpha` of the time when any finding yields the full-lot bound.
- The model covers a single inspection with zero observed exceptions. Positive findings, sequential stopping, unequal selection probabilities within a stratum, measurement error, and weighted severities require different methods.
- Inputs support 1 to 128 strata and up to 1,000,000 units in total. Use unique, printable stratum names of up to 64 characters. The CLI takes `alpha` as a decimal with up to 12 places. Large arbitrary-total API queries can require large exact integers.
- The report gives a hypothetical allocation that attains the maximum miss probability. With tied optimal placements, the CSV row order can change the placement shown while the bound and maximum miss probability stay the same. Nominal confidence is exact for CLI decimal thresholds. Miss probabilities are rounded for display, and endpoint labels show their exact relation to alpha. The certificate contains the exact fractions.

## Method and validation

The no-finding probability in a stratum is hypergeometric. Adding another exception multiplies this probability by a nonincreasing factor. Selecting the largest factors across strata gives the exact maximum, and a binary search finds its crossing of the risk threshold. LotBound ranks the factors with integers and compares probabilities as exact fractions. [Derivation, complexity, and sources](docs/method.md).

The tests enumerate small populations and samples to check exact maximum probabilities and coverage. They also compare 33 probabilities against a checked-in fixture generated with base R, including two published stratified designs. A separate CI job regenerates that fixture with R 4.5.2 and compares the values within tolerance. One printed endpoint differs from the exact first-excluded count under the paper's convention. The method notes give both exact boundaries. [Reference examples and reproduction](docs/method.md#reference-checks), [reproducible timings](docs/method.md#reproduce-the-performance-measurements).

## Related tools

| Tool | What it covers | LotBound's scope |
| --- | --- | --- |
| [Apple sampleplan](https://github.com/apple-aiml-research/ml-sampleplan) | Sample sizes for data annotation, including hypergeometric single, double, and sequential acceptance sampling. | An upper bound and checkable placement for an already specified, stratified zero-finding design. |
| [auditstratified](https://pypi.org/project/auditstratified/) | Design and evaluation for stratified monetary audits under the Dutch HARo framework. | An exact upper bound on the total count of binary exceptions under independent finite-lot sampling. |
| [stdlib hypergeometric](https://www.npmjs.com/package/@stdlib/stats-base-dists-hypergeometric) | Distribution functions, moments, and quantiles for the hypergeometric law. | Integer optimization across strata, limit inversion, and certificate verification. |

## Citation and license

Cite **{{AUTHOR}}. LotBound (version 0.1.0) [Computer software].** See [CITATION.cff](CITATION.cff) and the [MIT License](LICENSE).

## Development note

This project was developed with AI coding assistants under the author's direction; the author reviewed the code, tests and documentation.
