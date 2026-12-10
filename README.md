# lotbound

After an inspection that found nothing wrong, how many exceptions could still be in the lot? lotbound gives the exact upper confidence bound for a stratified random sample with zero findings.

A single-sample formula such as the rule of three treats the lot as one pool. When the sample is split over strata and some strata are barely sampled, exceptions could be concentrated there. lotbound takes the worst case over every way the exceptions could be spread across the strata.

## Install

```sh
pip install git+https://github.com/ByronLi0207/lotbound
```

Python 3.9 or newer. The package has no dependencies.

## Use

Write the inspection as a CSV, one row per stratum:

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

Only 2 of the 1,000 returns were inspected, so up to 776 exceptions could be sitting there without having been seen. The same 200 inspections spread in proportion to the strata give an upper bound of 147.

| Option | Meaning | Default |
| --- | --- | --- |
| `--alpha` | risk of missing the stated number of exceptions | 0.05 |
| `--tolerance-count` | largest acceptable number of exceptions in the lot | none |
| `--report FILE` | write an HTML report | |
| `--json` | print the result as JSON | |

`lotbound compare plan-a.csv plan-b.csv --report report.html` puts two plans for the same lot side by side:

![Report comparing an uneven and a proportional allocation of 200 inspections over four strata. The upper bounds are 776 and 147.](assets/warehouse-report.png)

`lotbound demo` reproduces this report from the two bundled plans.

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

`plan` finds the smallest sample that would support the tolerance if the
inspection finds zero exceptions. The input has `stratum,population` columns.
Headers are case-insensitive and comma-grouped counts must be quoted.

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

`--alpha` defaults to `0.05`. The optional `--design-out` CSV can be used with `assess` or `audit --design`.

## Assumptions

- Each stratum is sampled by simple random sampling without replacement, independently of the others, from a complete list of its units.
- An inspected unit is classified correctly.
- The bound is for zero findings. If anything is found, the tool reports the full lot as the bound and a different method is needed.

## More

- [docs/guide.md](docs/guide.md): exporting result files, checking them later, unsampled strata.
- [docs/python-api.md](docs/python-api.md): the same calculations from Python.
- [docs/method.md](docs/method.md): how the bound is computed and how it was checked against R.

## Tests

```sh
bash scripts/ci.sh
```

This needs [uv](https://docs.astral.sh/uv/). It runs the tests, the examples above and a build of the package.

MIT license.

Developed with AI coding assistants under the author's direction.
