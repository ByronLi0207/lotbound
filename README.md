# lotbound

LotBound plans warehouse spot checks and calculates an upper bound on how many exceptions could still be in the lot after finding none.

![Warehouse report comparing two allocations of 200 inspections. The upper bounds are 776 and 147.](assets/warehouse-report.png)

## Install

Use Python 3.9 or newer. The package has no runtime dependencies.

On macOS or Linux, create and activate a virtual environment before installing.

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install git+https://github.com/ByronLi0207/lotbound
```

The walkthrough below uses the sample files in the repository. Run it from a clone:

```sh
git clone https://github.com/ByronLi0207/lotbound.git
cd lotbound
```

If you have [uv](https://docs.astral.sh/uv/), you can run the command without a separate install. uv picks a suitable Python.

```sh
uvx --from git+https://github.com/ByronLi0207/lotbound lotbound --help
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

Nominal confidence is 100% minus the risk threshold. Here, 5% risk gives 95% nominal confidence.
A worst-case placement shows how the exceptions at the upper bound could be spread across the lot to give the sample the highest chance of missing them all. The output shows one area from that placement.

## More commands

After installing, run these commands from the root of the clone. Use fresh output paths.

| Task | Command |
| --- | --- |
| [Plan a sample](docs/guide.md#plan-a-warehouse-sample) | `lotbound plan examples/warehouse-balanced.csv --tolerance-count 200` |
| [Check a design](docs/guide.md#check-the-balanced-warehouse-design) | `lotbound assess examples/warehouse-balanced.csv --tolerance-count 200` |
| [Draw a checklist](docs/guide.md#draw-a-checklist) | `lotbound draw examples/unit-frame.csv examples/design.csv --seed 2026 --output build/checklist.csv` |
| [Tally the results](docs/guide.md#tally-the-checklist-results) | `lotbound draw examples/unit-frame.csv examples/design.csv --seed 2026 --output build/tally-checklist.csv && lotbound tally build/tally-checklist.csv examples/unit-results.csv --design examples/design.csv --output build/observations.csv` |
| [Save a report and certificate](docs/guide.md#publish-a-warehouse-audit) | `lotbound audit examples/plan.csv --tolerance-count 4 --output-dir build/audit` |
| [Hand off a week of receipts](docs/guide.md#hand-off-a-week-of-receipts) | `lotbound weekly examples/receiving-week-records.csv examples/receiving-week-counts.csv --alpha 0.05 --output build/receiving-week.csv` |
| [Plan a spot check with real SECOM data](docs/case-secom.md#plan-from-the-supplied-population) | `lotbound plan examples/secom-population.csv --tolerance-count 78` |

See how to [archive a receiving inspection](docs/case-receiving.md#archive-a-receiving-inspection), [verify a warehouse certificate](docs/guide.md#verify-a-warehouse-certificate), [reconcile weekly receiving exports](docs/guide.md#reconcile-weekly-receiving-exports), [keep inspections in progress in the handoff](docs/guide.md#keep-inspections-in-progress-at-the-weekly-cutoff), or [check the frozen sample in the weekly handoff](docs/guide.md#check-the-frozen-sample-in-the-weekly-handoff).

The [usage guide](docs/guide.md) has full commands and example output.
See the [Python API](docs/python-api.md) for library use and the [method notes](docs/method.md) for the derivation and independent R checks.

## Input files

See the [CSV formats](docs/guide.md#input-files) for each step.
The [quickstart](docs/guide.md#quickstart) uses both a design CSV and an inspection CSV from `examples/`.

## Assumptions and limits

See the [sampling assumptions, input limits, and exit codes](docs/guide.md#assumptions-and-limits).

## Tests

From the repository root with uv installed, run `bash scripts/ci.sh`.

## License and data

[MIT license](LICENSE). The warehouse examples are synthetic. The [method notes](docs/method.md#license-of-examples) give the sources and license for the reference examples.

Developed with AI coding assistants under the author's direction.
