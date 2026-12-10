# lotbound

lotbound helps warehouse and quality teams decide how many units to inspect in each group. If no exceptions are found, it calculates an upper bound for how many could still be in the lot and checks it against a preset limit.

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

## Warehouse walkthrough

This synthetic lot has 10,000 units across four groups. Before inspection, set a limit of 200 exceptions and use the default 5% risk threshold. Extract the group populations from the sample warehouse file and find the smallest sample.

```sh
mkdir -p build/warehouse
cut -d, -f1,2 examples/warehouse-balanced.csv > build/warehouse/populations.csv
lotbound plan build/warehouse/populations.csv --tolerance-count 200 \
  --design-out build/warehouse/design.csv
```

```text
Minimum sample: 147 of 10,000 units for a limit of 200 exceptions.
Sample by stratum:
  Receiving: 59
  Reserve: 44
  Pick faces: 29
  Returns: 15
Review the planned sample counts in build/warehouse/design.csv.
```

Check the design before drawing the sample.

```sh
lotbound assess build/warehouse/design.csv --tolerance-count 200
```

```text
Zero findings would support the exception limit.
Population: 10,000 | Planned sample: 147 | Tolerance: 200
Review the planned sample counts in build/warehouse/design.csv.
```

For this example, simulate zero findings by adding an `exceptions` column. For a real inspection, enter the counts from the inspection record.

```sh
awk '{print $0 (NR == 1 ? ",exceptions" : ",0")}' build/warehouse/design.csv > build/warehouse/observations.csv
lotbound audit build/warehouse/observations.csv --design build/warehouse/design.csv \
  --tolerance-count 200 --report build/warehouse/report.html \
  --certificate build/warehouse/certificate.json
```

```text
Zero findings support the exception limit.
Upper bound: 200 (2%) at 95% nominal confidence | Limit: 200
Inspected: 147 of 10,000 units
One worst-case placement puts 67 exceptions in Reserve, where 44 of 3,000 units were inspected.
Open build/warehouse/report.html.
```

```sh
lotbound verify build/warehouse/certificate.json --plan build/warehouse/observations.csv --tolerance-count 200
```

```text
Verified result. Zero findings support the exception limit.
Upper bound: 200 | Limit: 200
Inspection counts match build/warehouse/observations.csv.
```

A different allocation of 200 inspections on the same lot leaves Returns under-sampled.

```sh
lotbound audit src/lotbound/data/warehouse-uneven.csv --tolerance-count 200 --report build/warehouse/uneven.html
```

```text
Zero findings provide insufficient evidence for the exception limit.
Upper bound: 776 (7.76%) at 95% nominal confidence | Limit: 200
Inspected: 200 of 10,000 units
One worst-case placement puts 776 exceptions in Returns, where 2 of 1,000 units were inspected.
Open build/warehouse/uneven.html.
```

![Warehouse report comparing two allocations of 200 inspections. The upper bounds are 776 and 147.](assets/warehouse-report.png)

## Draw and tally a checklist

Run from the root of a cloned repository. These synthetic receiving records use a design in the format written by `plan --design-out`.

```sh
lotbound draw examples/unit-frame.csv examples/design.csv --seed 2026 --output build/checklist.csv
lotbound tally build/checklist.csv examples/unit-results.csv --design examples/design.csv --output build/observations.csv
lotbound audit build/observations.csv --design examples/design.csv --tolerance-count 4
```

```text
Checklist ready for lot RCV-241017-06: 5 of 10 units.
Share build/checklist.csv with the inspection team.
Inspection reconciled for lot RCV-241017-06: 5 units checked, 0 exceptions.
Inspection counts written to build/observations.csv.
Zero findings support the exception limit.
Upper bound: 4 (40%) at 95% nominal confidence | Limit: 4
Inspected: 5 of 10 units
One worst-case placement puts 4 exceptions in Back, where 1 of 5 units were inspected.
Review the inspection counts in build/observations.csv.
```

The frame and checklist use `lot_id,stratum,unit_id` for one lot with unique unit IDs. Return one `unit_id,result` row per selected unit with `ok` or `exception`.
Keep the frame, design and seed to repeat the draw. It sorts strata and IDs, then uses Python's Mersenne Twister and a partial Fisher-Yates shuffle without replacement. Use `--details` for per-stratum counts.

## Options and limits

- Set `--tolerance-count` and `--alpha` before inspecting. The default alpha is 0.05.
- Use `--report FILE` for an offline HTML report and `--details` to see the risk calculations in the terminal.
- Use `--json` for summary fields from `assess`, `audit`, `compare`, and `verify`.
- A completed zero-finding audit exits 0 even if the evidence is insufficient. An audit with valid positive findings exits 1 and directs you to your inspection procedure without writing result files. Invalid input exits 2.
- Sample randomly without replacement within each group and independently across groups. Classify each sampled unit correctly.
- Use a UTF-8 CSV. Population, design and observation CSVs can be up to 128 KiB. Keep unsampled groups with `sample` set to zero. Include 1 to 128 groups and up to 1,000,000 units in the lot.

See the [guide](docs/guide.md) for report exports and the bundled comparison, the [Python API](docs/python-api.md) for library use, and the [method notes](docs/method.md) for the derivation and independent R checks.

## Tests

From the repository root with uv installed, run:

```sh
bash scripts/ci.sh
```

The script runs the Python tests and checks the installed wheel and source distribution.

Developed with AI coding assistants under the author's direction.
