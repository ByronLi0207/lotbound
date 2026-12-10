# lotbound

LotBound plans warehouse spot checks and calculates an upper bound on how many exceptions could still be in the lot after finding none.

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

An inspection of 200 out of 10,000 warehouse units finds no exceptions. The preset limit is 200 exceptions (2%) at 5% risk.

```sh
lotbound audit src/lotbound/data/warehouse-balanced.csv --design examples/warehouse-balanced.csv \
  --alpha 0.05 --tolerance-count 200
```

```text
Zero findings support the exception limit.
Upper bound: 147 (1.47%) at 95% nominal confidence | Limit: 200
Inspected: 200 of 10,000 units
One worst-case placement puts 59 exceptions in Receiving, where 80 of 4,000 units were inspected.
Review the inspection counts in src/lotbound/data/warehouse-balanced.csv.
```

The bound of 147 meets the preset limit of 200. The placement is hypothetical.

## More commands

Run these from the repository root with unused output paths. Audit and archive directories require [native no-replace rename support](docs/certificate.md#publish-audit-files).

| Task | Command | Guide |
| --- | --- | --- |
| Find the smallest sample | `lotbound plan examples/warehouse-balanced.csv --alpha 0.05 --tolerance-count 200 --design-out build/warehouse/design.csv` | [Plan a sample](docs/guide.md#plan-a-warehouse-sample) |
| Check a design before inspection | `lotbound assess examples/warehouse-balanced.csv --alpha 0.05 --tolerance-count 200` | [Check the design risk](docs/guide.md#compare-designs-before-inspection) |
| Draw a checklist | `lotbound draw examples/unit-frame.csv examples/design.csv --seed 2026 --output build/checklist.csv` | [Draw a checklist](docs/guide.md#draw-and-tally-a-checklist) |
| Turn checklist results into counts | `lotbound tally build/checklist.csv examples/unit-results.csv --design examples/design.csv --output build/observations.csv` | Run **Draw a checklist** first. [Tally the results](docs/guide.md#draw-and-tally-a-checklist) |
| Save a report and certificate | `lotbound audit src/lotbound/data/warehouse-balanced.csv --design examples/warehouse-balanced.csv --alpha 0.05 --tolerance-count 200 --output-dir build/warehouse-audit` | [Publish an audit](docs/guide.md#quickstart) |
| File a receiving inspection | `lotbound archive build/receiving/checklist.csv build/receiving/results.csv --design build/receiving/design.csv --inspection-record examples/receiving-inspection.csv --seed 20261210 --alpha 0.05 --tolerance-count 3 --output-dir build/receiving/archive` | [Archive a receiving inspection](docs/case-receiving.md#archive-a-receiving-inspection) |
| Hand off a week of receipts | `lotbound weekly examples/receiving-week-records.csv examples/receiving-week-counts.csv --alpha 0.05 --output build/receiving-week.csv` | [Hand off a week of receipts](docs/guide.md#hand-off-a-week-of-receipts) |
| Verify a certificate against the inspection counts | `lotbound verify build/warehouse-audit/certificate.json --plan src/lotbound/data/warehouse-balanced.csv --alpha 0.05 --tolerance-count 200` | Run **Save a report and certificate** first. [Verify the result](docs/guide.md#quickstart) |
| Reproduce the warehouse report | `lotbound demo --output build/warehouse-demo` | [Run the warehouse demo](docs/guide.md#check-the-warehouse-certificates) |

The [guide](docs/guide.md) has full examples and output options.
See the [Python API](docs/python-api.md) for library use and the [method notes](docs/method.md) for the derivation and independent R checks.
See the [SECOM line-test case](docs/case-secom.md) for a spot check with real manufacturing records.

## Input files

- Use UTF-8 CSV. Population, design, and observation files can be up to 128 KiB.
- For `plan`, use `stratum,population`.
- For `assess`, use `stratum,population,sample`.
- For `audit` and `compare`, use `stratum,population,sample,exceptions`.
- The frame and checklist use `lot_id,stratum,unit_id`. Checklist results use `unit_id,result` with `ok` or `exception`. An optional `lot_id` must match the checklist in every row.

## Assumptions and limits

- Set `--tolerance-count` and `--alpha` before inspecting. The default alpha is 0.05.
- Sample randomly without replacement within each group and independently across groups. Classify each sampled unit correctly.
- Include 1 to 128 groups and up to 1,000,000 units. Keep unsampled groups with `sample` set to zero.
- A completed zero-finding audit exits 0 even if the evidence is insufficient.
- An audit or archive with valid positive findings exits 1 and directs you to your inspection procedure without writing result files. Invalid input exits 2.

## Tests

From the repository root with uv installed, run `bash scripts/ci.sh`.
The script runs the Python tests and checks the installed wheel and source distribution.

## License and data

[MIT license](LICENSE). The warehouse examples are synthetic. The [method notes](docs/method.md#license-of-examples) give the sources and license for the reference examples.

Developed with AI coding assistants under the author's direction.
