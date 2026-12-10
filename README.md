# lotbound

lotbound helps warehouse and quality teams decide how many units to inspect in each group. If no exceptions are found, it calculates an upper bound for how many could still be in the lot and checks it against a preset limit.

![Warehouse report comparing two allocations of 200 inspections. The upper bounds are 776 and 147.](assets/warehouse-report.png)

## Install

Use Python 3.9 or newer. The package has no runtime dependencies.

```sh
pip install git+https://github.com/ByronLi0207/lotbound
```

The walkthrough below uses the sample files in the repository. Run it from a clone:

```sh
git clone https://github.com/ByronLi0207/lotbound.git
cd lotbound
```

## Check a lot after zero findings

The example inspects five of ten units and finds no exceptions. The [inspection record](examples/inspection-record.md) sets a limit of four exceptions before the draw.

```sh
lotbound audit examples/plan.csv --design examples/design.csv --tolerance-count 4
```

```text
Zero findings support the exception limit.
Upper bound: 4 (40%) at 95% nominal confidence | Limit: 4
Inspected: 5 of 10 units
One worst-case placement puts 4 exceptions in Back, where 1 of 5 units were inspected.
Review the inspection counts in examples/plan.csv.
```

The upper bound is four exceptions in the lot at 95% nominal confidence.
It meets the preset limit of four.
The placement line shows one hypothetical distribution used to calculate the bound.

## More commands

Run these from the repository root. The guide shows how to prepare any files in `build/` that a command needs.

| Task | Command | Guide |
| --- | --- | --- |
| Find the smallest sample | `lotbound plan build/warehouse/populations.csv --tolerance-count 200 --design-out build/warehouse/design.csv` | [Plan a sample](docs/guide.md#plan-a-warehouse-sample) |
| Check a design before inspection | `lotbound assess examples/design.csv --tolerance-count 4 --alpha 0.05 --details --exact-risk` | [Check the design risk](docs/guide.md#compare-designs-before-inspection) |
| Draw a checklist | `lotbound draw examples/unit-frame.csv examples/design.csv --seed 2026 --output build/checklist.csv` | [Draw a checklist](docs/guide.md#draw-and-tally-a-checklist) |
| Turn checklist results into counts | `lotbound tally build/checklist.csv examples/unit-results.csv --design examples/design.csv --output build/observations.csv` | [Tally the results](docs/guide.md#draw-and-tally-a-checklist) |
| Save a report and a certificate | `lotbound audit examples/plan.csv --tolerance-count 4 --certificate build/audit.json --report build/audit.html` | [Export individual files](docs/guide.md#export-individual-files) |
| Publish both files in a new directory | `lotbound audit examples/plan.csv --tolerance-count 4 --output-dir build/inspection` | [Publish an audit](docs/guide.md#quickstart) |
| Compare two zero-finding plans | `lotbound compare src/lotbound/data/warehouse-uneven.csv src/lotbound/data/warehouse-balanced.csv --primary-label Uneven --comparison-label Proportional --report build/comparison.html` | [Compare two plans](docs/guide.md#compare-two-plans) |
| Verify a certificate against the inspection counts | `lotbound verify build/inspection/certificate.json --plan examples/plan.csv --tolerance-count 4 --json` | [Verify the result](docs/guide.md#quickstart) |
| Check a certificate against a saved risk threshold | `lotbound verify build/inspection/certificate.json --alpha-file build/agreed-alpha.txt` | [Check the saved threshold](docs/guide.md#check-a-saved-risk-threshold) |
| Reproduce the warehouse report | `lotbound demo --output build/warehouse-demo` | [Run the warehouse demo](docs/guide.md#check-the-warehouse-certificates) |

The [guide](docs/guide.md) has full examples and output options.
See the [Python API](docs/python-api.md) for library use and the [method notes](docs/method.md) for the derivation and independent R checks.

## Input files

- Use UTF-8 CSV. Population, design, and observation files can be up to 128 KiB.
- For `plan`, use `stratum,population`.
- For `assess`, use `stratum,population,sample`.
- For `audit` and `compare`, use `stratum,population,sample,exceptions`.
- The frame and checklist use `lot_id,stratum,unit_id`. Checklist results use `unit_id,result` with `ok` or `exception`.

## Assumptions and limits

- Set `--tolerance-count` and `--alpha` before inspecting. The default alpha is 0.05.
- Sample randomly without replacement within each group and independently across groups. Classify each sampled unit correctly.
- Include 1 to 128 groups and up to 1,000,000 units. Keep unsampled groups with `sample` set to zero.
- A completed zero-finding audit exits 0 even if the evidence is insufficient.
- An audit with valid positive findings exits 1 and directs you to your inspection procedure without writing result files. Invalid input exits 2.

## Tests

From the repository root with uv installed, run `bash scripts/ci.sh`.
The script runs the Python tests and checks the installed wheel and source distribution.

## License and data

[MIT license](LICENSE). The warehouse examples are synthetic. The [method notes](docs/method.md#license-of-examples) give the sources and license for the reference examples.

Developed with AI coding assistants under the author's direction.
