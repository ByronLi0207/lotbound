# lotbound

lotbound gives the exact upper confidence bound for a stratified random inspection with zero findings. It allows exceptions to be concentrated in strata where few units were inspected.

## Install

With Git and Python 3.9 or newer, run:

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install git+https://github.com/ByronLi0207/lotbound
```

The package has no runtime dependencies. Python 3.11 or newer speeds up large exact-risk calculations.

## Use

Save the inspection as `plan.csv`, one row per stratum:

```csv
stratum,population,sample,exceptions
Receiving,4000,120,0
Reserve,3000,60,0
Pick faces,2000,18,0
Returns,1000,2,0
```

```sh
lotbound audit plan.csv --tolerance-count 200
```

```text
Population: 10,000 | Inspected: 200 | Observed exceptions: 0
Upper bound: 776 (7.76%) at 95% nominal confidence
At upper bound: worst-case miss probability about 5.0002%, above alpha.
First excluded total: 777 (worst-case miss probability about 4.955556%, below alpha)
Across repeated samples under the design, coverage is at least 95% when any finding gives the full-lot bound.
Tolerance decision: insufficient evidence (upper bound 776 > 200).
```

The worst-case placement puts all 776 exceptions in Returns, where only 2 of 1,000 units were inspected. A proportional allocation of the same 200 inspections gives an upper bound of 147.

| Option | Meaning | Default |
| --- | --- | --- |
| `--alpha` | miss-probability threshold for excluding a total | 0.05 |
| `--tolerance-count` | largest acceptable number of exceptions in the lot | none |
| `--report FILE` | write an HTML report | |
| `--json` | print the result as JSON | |

`lotbound demo` runs the bundled comparison and writes `build/report.html`, `build/uneven.json`, and `build/balanced.json`.

![Report comparing an uneven and a proportional allocation of 200 inspections over four strata. The upper bounds are 776 and 147.](assets/warehouse-report.png)

To compare CSV files directly, clone the repository for the remaining examples and run the installed command from its root:

```sh
git clone https://github.com/ByronLi0207/lotbound.git
cd lotbound
lotbound compare src/lotbound/data/warehouse-uneven.csv src/lotbound/data/warehouse-balanced.csv --report report.html
```

### Before the inspection

`assess` checks a planned design: if the inspection finds nothing, will that be enough? The design file has the columns `stratum,population,sample`.

```sh
lotbound assess examples/design.csv --tolerance-count 4
```

```text
Population: 10 | Planned sample: 5 | Tolerance: 4
Risk threshold (alpha): 5% (exactly 1/20).
First unacceptable count: 5.
Maximum miss probability: 4% (below alpha).
Worst-case placement at this count:
  Front: 1
  Back: 4
If the inspection finds zero exceptions: supports tolerance.
```

### Find the minimum sample

`plan` finds the smallest sample that would support the tolerance if the inspection finds zero exceptions. The input has `stratum,population` columns.

```sh
lotbound plan examples/warehouse-populations.csv --tolerance-count 160 --design-out design.csv
```

```text
Population: 8,000 | Minimum sample: 147 | Tolerance: 160
Risk threshold (alpha): 5% (exactly 1/20).
Maximum miss probability at 161 exceptions: about 4.942794% (below alpha).
Sample by stratum:
  Receiving: 84
  Reserve: 40
  Pick faces: 18
  Returns: 5
If the inspection finds zero exceptions: supports tolerance.
```

The optional `--design-out` CSV can be used with `assess` or `audit --design`.

## Assumptions

- Each stratum is sampled by simple random sampling without replacement, independently of the others, from a complete list of its units.
- An inspected unit is classified correctly.
- `audit` and `compare` require zero in the `exceptions` column. Use a different method for inspections with findings.
- Use a UTF-8 CSV up to 128 KiB. Headers are case-insensitive. Quote comma-grouped counts, such as `"1,200"`. Keep unsampled strata with `sample` set to zero. The lot can have 1 to 128 strata and up to 1,000,000 units.

## More

- [docs/guide.md](docs/guide.md): exporting result files, checking them later, unsampled strata.
- [docs/python-api.md](docs/python-api.md): the same calculations from Python.
- [docs/method.md](docs/method.md): how the bound is computed and how it was checked against R.

## Tests

In a fresh shell at the repository root, with [uv](https://docs.astral.sh/uv/) installed:

```sh
bash scripts/ci.sh
```

This runs the test suite, checks the demo and inspection files, and tests the built distributions.

Developed with AI coding assistants under the author's direction.
