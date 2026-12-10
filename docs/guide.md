# LotBound guide

See how to plan a sample, check the design, draw a checklist, and review the results.

## Quickstart

Run this sequence from a fresh Git checkout with Python 3.9 or newer and [uv](https://docs.astral.sh/uv/). The example sets a tolerance of four exceptions and a risk threshold of 5% before inspection, then uses the supplied zero-finding observations. [Example inspection record](../examples/inspection-record.md), [design CSV](../examples/design.csv), [zero-finding CSV](../examples/plan.csv).

`audit --output-dir` requires native no-replace directory rename support on the destination filesystem. Choose an unused output directory and use it in the verification paths. For a filesystem without this support, use the [individual-file commands](#export-individual-files).

```sh
uv sync --locked --no-dev
uv run --locked --no-dev lotbound assess examples/design.csv --alpha 0.05 --tolerance-count 4
uv run --locked --no-dev lotbound audit examples/plan.csv --design examples/design.csv \
  --alpha 0.05 --tolerance-count 4 --output-dir build/inspection
uv run --locked --no-dev lotbound verify build/inspection/certificate.json \
  --plan examples/plan.csv --alpha 0.05 --tolerance-count 4 --json
```

With native rename support, the example exits with status 0 throughout. The design's maximum chance of missing all 5 exceptions is 4% (1/25). After zero findings, the audit retains 4, excludes 5, and publishes `certificate.json` and `report.html` together. The certificate includes the preset tolerance. Verify against the plan, alpha, and tolerance from the original inspection record, which establishes when the tolerance was set. This verification returns `"certificate_valid": true` and `"tolerance_met": true`. Verification exits 2 if the supplied tolerance conflicts with the stored value. [Certificate format](certificate.md).

### Export individual files

After installing and assessing the design, run the audit and verification with explicit output paths. The files are staged together and published individually.

```sh
uv run --locked --no-dev lotbound audit examples/plan.csv --design examples/design.csv \
  --alpha 0.05 --tolerance-count 4 --certificate build/inspection-files/certificate.json \
  --report build/inspection-files/report.html
uv run --locked --no-dev lotbound verify build/inspection-files/certificate.json \
  --plan examples/plan.csv --alpha 0.05 --tolerance-count 4 --json
```

Both commands exit with status 0 for this example. Verification returns the same tolerance decision as the directory workflow.

### Check a saved risk threshold

After the quickstart, save the preset threshold and pass the file with `--alpha-file`. [Commands to write the threshold file and verify the certificate](certificate.md#lotbound-certificates).

### Check the warehouse certificates

Generate the bundled comparison report and verify its two certificates after installation.

```sh
uv run --locked --no-dev lotbound demo --output build/warehouse-demo
uv run --locked --no-dev lotbound verify build/warehouse-demo/uneven.json \
  --plan src/lotbound/data/warehouse-uneven.csv --alpha 0.05 --tolerance-count 200 --json
uv run --locked --no-dev lotbound verify build/warehouse-demo/balanced.json \
  --plan src/lotbound/data/warehouse-balanced.csv --alpha 0.05 --tolerance-count 200 --json
```

Open `build/warehouse-demo/report.html` to see the two allocations and their upper bounds.

### Compare designs before inspection

Run `assess` on the two warehouse designs to compare their sample budgets and risk at the same tolerance and alpha.

```sh
uv run --locked --no-dev lotbound assess examples/warehouse-uneven.csv \
  examples/warehouse-balanced.csv --alpha 0.05 --tolerance-count 200 --details
```

The maximum chance of missing all 201 exceptions is about 63.82% for the uneven design and 1.65% for the proportional design. The design files must describe the same named strata and populations. Their sample counts and row order can differ. Detailed text and JSON include a hypothetical placement of exceptions that attains the maximum miss probability. Add `--exact-risk` for full fractions in text output or `--json` for machine-readable exact results. If `T` equals the lot size, there is no unacceptable total to assess.

When a design passes the risk check, its maximum miss chance at `T + 1` bounds the probability of a supporting decision for every unacceptable lot. The chance of zero findings at an acceptable total depends on the actual placement of exceptions. [Decision rule and example](method.md#assess-a-preset-tolerance), [runnable Python comparison](python-api.md#assess-a-plan-before-inspection).

### Check an unsampled stratum

In the small design, Front and Back each contain five units. With Back unsampled, all five exceptions could be there, making the chance of zero findings 100% at the first unacceptable total. Adding one Back draw lowers the maximum miss chance to 4%, so zero findings under the revised design would support tolerance 4 at 5% risk. Evaluate both plans before drawing either sample.

```sh
uv run --locked --no-dev lotbound assess examples/design-unsampled.csv examples/design.csv \
  --alpha 0.05 --tolerance-count 4
```

## Plan a warehouse sample

Follow the [installation instructions](../README.md#install) and run the commands from the repository root.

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

### Check the warehouse design

Check the design before drawing the sample.

```sh
lotbound assess build/warehouse/design.csv --tolerance-count 200
```

```text
Zero findings would support the exception limit.
Population: 10,000 | Planned sample: 147 | Tolerance: 200
Review the planned sample counts in build/warehouse/design.csv.
```

### Audit the warehouse observations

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

### Verify the warehouse result

```sh
lotbound verify build/warehouse/certificate.json --plan build/warehouse/observations.csv --tolerance-count 200
```

```text
Verified result. Zero findings support the exception limit.
Upper bound: 200 | Limit: 200
Inspection counts match build/warehouse/observations.csv.
```

### Audit a less balanced sample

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

![Warehouse report comparing two allocations of 200 inspections. The upper bounds are 776 and 147.](../assets/warehouse-report.png)

## Draw and tally a checklist

Install the CLI as shown in the [README](../README.md#install).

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

## Installation and tests

From a Git checkout, install the locked development dependencies and run the tests.

```sh
uv sync --locked
uv run --locked pytest -q
```

LotBound and its synthetic demo have no runtime dependencies and run offline. See the [installation instructions](../README.md#install) and the [CI script](../scripts/ci.sh).

## Use your own inspection

1. Before inspecting, set the maximum acceptable exception count `T` and the risk threshold `alpha`.
2. Use a complete sampling frame in which every unit in the lot belongs to exactly one stratum. Include unsampled strata. Establish uniform random selection without replacement independently within each stratum and verify that inspection classifies each sampled unit correctly. The CSV records stratum names and counts, so the sampling and classification checks occur separately.
3. After zero findings, pass the preset `--design` CSV and `--tolerance-count T` to `audit`. The named strata, populations, and sample sizes must agree with the design. Row order may differ. If the inputs disagree, reconcile the records first. A sampling deviation requires evaluating what was actually done before applying the preset decision rule. If `upper <= T`, the result supports the tolerance at the stated nominal confidence level under that design. If `upper > T`, the zero findings are insufficient to establish the tolerance.

Prepare a UTF-8 CSV up to 128 KiB with one row per stratum. Use `stratum,population` for `plan`, `stratum,population,sample` for `assess`, and `stratum,population,sample,exceptions` for `audit` and `compare`. Each required field needs a value. Headers can be reordered and are matched without regard to case or surrounding whitespace. Extra named columns are ignored. Remove `exceptions` from design files for `assess`. Quote counts with comma thousands separators, such as `"1,200"`.

LotBound trims leading and trailing whitespace from stratum names before checking uniqueness. Enter zero in the `exceptions` column after a zero-finding inspection. Set `sample` to zero for an unsampled stratum and include it in the population.

`--tolerance-count` accepts any integer from zero through the lot size. Keep the preset tolerance in your inspection record. Verification uses the tolerance from the certificate when present. Pass `--tolerance-count` to check it against the inspection record or to supply a value for a certificate without one. Use `--plan` and `--alpha` to require a match with the agreed plan and threshold. When the exact threshold is too long for a command-line argument, use `--alpha-file`. The verifier checks the certified placements by local exchange inequalities and recomputes their exact probabilities. [Certificate fields and verification](certificate.md).

### Compare two plans

Pass two zero-finding CSVs with the same stratum names and population sizes. Sample sizes and row order can differ. The command prints each sample budget and its bound at a shared risk threshold, conditional on the zero-finding outcome under each plan. Add `--report` for a side-by-side report. `--primary-label` and `--comparison-label` accept shareable labels of up to 64 printable characters and display them alongside Plan A and Plan B identifiers.

```sh
uv run --locked --no-dev lotbound compare src/lotbound/data/warehouse-uneven.csv \
  src/lotbound/data/warehouse-balanced.csv --alpha 0.05 --tolerance-count 200 \
  --primary-label Uneven --comparison-label Proportional --report build/comparison.html
```

Add `--json` to `audit`, `compare`, or `verify` for machine-readable summaries, including the tolerance count and decision. [JSON output fields](certificate.md#cli-json-summaries).

### Python

```python
from fractions import Fraction
from lotbound import Stratum, assess, audit, verify

strata = [Stratum("Front", 5, 4), Stratum("Back", 5, 1)]
design = assess(strata, tolerance_count=4, alpha="0.05")
assert design.first_unacceptable.probability == Fraction(1, 25)
assert design.zero_findings_support_tolerance
result = audit(strata, alpha=Fraction(1, 20))
assert result.upper.total == 4
assert result.upper.defects == (0, 4)
assert verify(result)
```

[Python API reference](python-api.md) covers validation, return types, and ties.

## Options and limits

- Set `--tolerance-count` and `--alpha` before inspecting. The default alpha is 0.05.
- Use `--report FILE` for an offline HTML report and `--details` to see the risk calculations in the terminal.
- Use `--json` for summary fields from `assess`, `audit`, `compare`, and `verify`.
- A completed zero-finding audit exits 0 even if the evidence is insufficient. An audit with valid positive findings exits 1 and directs you to your inspection procedure without writing result files. Invalid input exits 2.
- Sample randomly without replacement within each group and independently across groups. Classify each sampled unit correctly.
- Use a UTF-8 CSV. Population, design and observation CSVs can be up to 128 KiB. Keep unsampled groups with `sample` set to zero. Include 1 to 128 groups and up to 1,000,000 units in the lot.

## Assumptions and limits

- The strata cover the whole lot without overlaps. Each stratum's sample is fixed in size, drawn uniformly without replacement and independently of the other strata. Each inspected unit is classified correctly as conforming or exceptional.
- The result is a one-sided frequentist confidence bound for the total number of exceptional units across the strata. The upper endpoint is inclusive. A total is excluded when its maximum miss probability is at most `alpha`. Across repeated samples under the design, the procedure covers the true count at least `1 - alpha` of the time when any finding yields the full-lot bound.
- The model covers a single inspection with zero observed exceptions. An audit with valid positive findings exits 1 and directs you to your inspection procedure. Sequential stopping, unequal selection probabilities within a stratum, measurement error, and weighted severities require different methods.
- Inputs support 1 to 128 strata and up to 1,000,000 units in total. Use unique, printable stratum names of up to 64 characters. The `assess`, `audit`, and `compare` commands take `alpha` as a decimal with up to 12 places. For `verify`, the expected threshold can also be an exact fraction with decimal or `0x` hexadecimal integers. Large fixed-total queries can require large exact integers.
- The report gives a hypothetical allocation that attains the maximum miss probability. With tied optimal placements, the CSV row order can change the placement shown while the bound and maximum miss probability stay the same. Nominal confidence is exact for CLI decimal thresholds. Miss probabilities are rounded for display, and endpoint labels show their exact relation to alpha. The certificate contains the exact fractions.

## Method and validation

The no-finding probability in a stratum is hypergeometric. Adding another exception multiplies this probability by a nonincreasing factor. Selecting the largest factors across strata gives the exact maximum, and a binary search finds its crossing of the risk threshold. LotBound ranks the factors with integers and compares probabilities as exact fractions. [Derivation, complexity, and sources](method.md).

The tests enumerate small populations and samples to check exact maximum probabilities and coverage. They also compare 33 probabilities against a checked-in fixture generated with base R, including two published stratified designs. A separate CI job regenerates that fixture with R 4.5.2 and compares the values within tolerance. One printed endpoint differs from the exact first-excluded count under the paper's convention. The method notes give both exact boundaries. [Reference examples and reproduction](method.md#reference-checks).

## Related tools

| Tool | What it covers | LotBound's scope |
| --- | --- | --- |
| [Apple sampleplan](https://github.com/apple-aiml-research/ml-sampleplan) | Sample sizes for data annotation, including hypergeometric single, double, and sequential acceptance sampling. | An upper bound and checkable placement for an already specified, stratified zero-finding design. |
| [auditstratified](https://pypi.org/project/auditstratified/) | Design and evaluation for stratified monetary audits under the Dutch HARo framework. | An exact upper bound on the total count of binary exceptions under independent finite-lot sampling. |
| [stdlib hypergeometric](https://www.npmjs.com/package/@stdlib/stats-base-dists-hypergeometric) | Distribution functions, moments, and quantiles for the hypergeometric law. | Integer optimization across strata, limit inversion, and certificate verification. |
