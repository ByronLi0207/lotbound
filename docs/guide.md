# LotBound guide

See how to plan a sample, check the design, draw a checklist, and review the results.

## Quickstart

Follow the [installation instructions](../README.md#install) and run the commands from the repository root. The example sets a tolerance of four exceptions and a risk threshold of 5% before inspection, then uses the supplied zero-finding observations. [Example inspection record](../examples/inspection-record.md), [design CSV](../examples/design.csv), [zero-finding CSV](../examples/plan.csv).

`audit --output-dir` requires native no-replace directory rename support on the destination filesystem. Choose an unused output directory and use it in the verification paths. For a filesystem without this support, use the [individual-file commands](#export-individual-files).

```sh
lotbound assess examples/design.csv --alpha 0.05 --tolerance-count 4
lotbound audit examples/plan.csv --design examples/design.csv \
  --alpha 0.05 --tolerance-count 4 --output-dir build/inspection
lotbound verify build/inspection/certificate.json \
  --plan examples/plan.csv --alpha 0.05 --tolerance-count 4 --json
```

With native rename support, the example exits with status 0 throughout. The design's maximum chance of missing all 5 exceptions is 4% (1/25). After zero findings, the audit retains 4, excludes 5, and publishes `certificate.json` and `report.html` together. The certificate includes the preset tolerance. Verify against the plan, alpha, and tolerance from the original inspection record, which establishes when the tolerance was set. This verification returns `"certificate_valid": true` and `"tolerance_met": true`. Verification exits 2 if the supplied tolerance conflicts with the stored value. [Certificate format](certificate.md).

### Export individual files

After installing and assessing the design, run the audit and verification with explicit output paths. The files are staged together and published individually.

```sh
lotbound audit examples/plan.csv --design examples/design.csv \
  --alpha 0.05 --tolerance-count 4 --certificate build/inspection-files/certificate.json \
  --report build/inspection-files/report.html
lotbound verify build/inspection-files/certificate.json \
  --plan examples/plan.csv --alpha 0.05 --tolerance-count 4 --json
```

Both commands exit with status 0 for this example. Verification returns the same tolerance decision as the directory workflow.

### Check a saved risk threshold

After the quickstart, use `--alpha-file` to verify against the threshold recorded before inspection. [Verify with a threshold file](certificate.md#verify-with-a-threshold-file).

### Check the warehouse certificates

Generate the bundled comparison report and verify its two certificates after installation.

```sh
lotbound demo --output build/warehouse-demo
lotbound verify build/warehouse-demo/uneven.json \
  --plan src/lotbound/data/warehouse-uneven.csv --alpha 0.05 --tolerance-count 200 --json
lotbound verify build/warehouse-demo/balanced.json \
  --plan src/lotbound/data/warehouse-balanced.csv --alpha 0.05 --tolerance-count 200 --json
```

Open `build/warehouse-demo/report.html` to see the two allocations and their upper bounds.

### Compare designs before inspection

Run `assess` on the two warehouse designs to compare their sample budgets and risk at the same tolerance and alpha.

```sh
lotbound assess examples/warehouse-uneven.csv \
  examples/warehouse-balanced.csv --alpha 0.05 --tolerance-count 200 --details
```

The maximum chance of missing all 201 exceptions is about 63.82% for the uneven design and 1.65% for the proportional design. The design files must describe the same named strata and populations. Their sample counts and row order can differ. Detailed text and JSON include a hypothetical placement of exceptions that attains the maximum miss probability. Add `--exact-risk` for full fractions in text output or `--json` for machine-readable exact results. If `T` equals the lot size, there is no unacceptable total to assess.

When a design passes the risk check, its maximum miss chance at `T + 1` bounds the probability of a supporting decision for every unacceptable lot. The chance of zero findings at an acceptable total depends on the actual placement of exceptions. [Decision rule and example](method.md#assess-a-preset-tolerance), [runnable Python comparison](python-api.md#assess-a-plan-before-inspection).

### Check an unsampled stratum

In the small design, Front and Back each contain five units. With Back unsampled, all five exceptions could be there, making the chance of zero findings 100% at the first unacceptable total. Adding one Back draw lowers the maximum miss chance to 4%, so zero findings under the revised design would support tolerance 4 at 5% risk. Evaluate both plans before drawing either sample.

```sh
lotbound assess examples/design-unsampled.csv examples/design.csv \
  --alpha 0.05 --tolerance-count 4
```

## Plan a warehouse sample

This synthetic lot has 10,000 units across four groups. Before inspection, set a limit of 200 exceptions and a 5% risk threshold. Find the smallest sample using the group populations in the sample warehouse file.

```sh
lotbound plan examples/warehouse-balanced.csv --alpha 0.05 --tolerance-count 200 \
  --design-out build/warehouse/design.csv
```

```text
Minimum sample: 147 of 10,000 units for a limit of 200 exceptions.
Review the planned sample counts in build/warehouse/design.csv.
```

Add `--details` to show the allocation and risk in the terminal.

### Check the warehouse design

Check the design before drawing the sample.

```sh
lotbound assess build/warehouse/design.csv --alpha 0.05 --tolerance-count 200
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
  --alpha 0.05 --tolerance-count 200 --report build/warehouse/report.html \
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
lotbound verify build/warehouse/certificate.json --plan build/warehouse/observations.csv \
  --alpha 0.05 --tolerance-count 200
```

```text
Verified result. Zero findings support the exception limit.
Upper bound: 200 | Limit: 200
Inspection counts match build/warehouse/observations.csv.
```

### Audit a less balanced sample

A different allocation of 200 inspections on the same lot leaves Returns under-sampled.

```sh
lotbound audit src/lotbound/data/warehouse-uneven.csv --alpha 0.05 \
  --tolerance-count 200 --report build/warehouse/uneven.html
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

These synthetic receiving records use a design in the format written by `plan --design-out`. Use a new output path for each draw and tally.

```sh
lotbound draw examples/unit-frame.csv examples/design.csv --seed 2026 --output build/checklist.csv
lotbound tally build/checklist.csv examples/unit-results.csv --design examples/design.csv --output build/observations.csv
lotbound audit build/observations.csv --design examples/design.csv --alpha 0.05 --tolerance-count 4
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

The frame and checklist use `lot_id,stratum,unit_id` for one lot with unique unit IDs. Return one `unit_id,result` row per selected unit with `ok` or `exception`. If the results include `lot_id`, fill it in on every row with the same ID as the checklist.
Keep the frame, design and seed to repeat the draw. It sorts strata and IDs, then uses Python's Mersenne Twister and a partial Fisher-Yates shuffle without replacement. Use `--details` for per-stratum counts.

To file a receiving decision with a report and certificate, follow the [receiving case](case-receiving.md#archive-a-receiving-inspection).

## Hand off a week of receipts

Use one inspection record per receipt and one reconciled count row per pallet. The [inspection records](../examples/receiving-week-records.csv) and [pallet counts](../examples/receiving-week-counts.csv) below are synthetic.

```sh
lotbound weekly examples/receiving-week-records.csv examples/receiving-week-counts.csv --alpha 0.05 --output build/receiving-week.csv
```

```text
2 of 3 receipts need follow-up.
Weekly handoff written to build/receiving-week.csv.
```

The CSV starts with shared details, including nominal confidence (95%), count unit (ea), and source file names. The table starts after the blank row.

```csv
Receipt No,Part No,Inspection Item,Decision,Inspected,Exceptions,Exception Limit,Upper Bound
DEMO-RCV-102,DEMO-CON-02,Connector pin height,Follow inspection procedure,6,2,3,
DEMO-RCV-103,DEMO-CON-03,Connector pin height,Insufficient evidence for the exception limit,2,0,3,9
DEMO-RCV-101,DEMO-CON-01,Connector pin height,Supports the exception limit,6,0,3,3
```

Choose a fresh `.html` output path instead for a standalone report. Excel can open the UTF-8 CSV. Import numeric-only IDs as Text to keep leading zeros.

- **Records** use `GRN` (or `Receipt No`), `SKU` (or `Part No`), `Inspection Item`, `Inspection Date`, `Measurement Unit`, and the preset `Exception Limit (ea)` (or `Exception Limit (units)`).
- **Counts** use `GRN` (or `Receipt No` or `lot_id`), `LPN` (or `Pallet ID` or `stratum`), `population`, `sample`, and `exceptions`. Tag each receipt's reconciled `tally` rows with its original receipt ID and append them to this file. Include every pallet, even when its sample count is zero.
- Header case and extra spaces are ignored. Use dates as `YYYY-MM-DD`, `YYYY/MM/DD`, or month-first `M/D/YYYY`. Use whole counts, such as `1250` or quoted `"1,250.00"`.

Use the same preset `--alpha` for all receipts. The command checks the counts and assumes the inspections were reconciled against their fixed designs. It lists exceptions first, followed by insufficient evidence and inspections with no units checked. The upper bound is blank for positive findings and pending inspections. The column is omitted if every bound is blank. A written handoff exits 0 with or without findings.

## Installation and tests

From a Git checkout, install the locked development dependencies and run the tests.

```sh
uv sync --locked
uv run --locked pytest -q
```

LotBound and its synthetic demo have no runtime dependencies and run offline. See the [installation instructions](../README.md#install) and the [CI script](../scripts/ci.sh).

Record the source commit as well as the package version when you hand off results. The `v0.3.0` tag predates `plan`, `draw`, and `tally`.

## Use your own inspection

1. Before inspecting, set the maximum acceptable exception count `T` and the risk threshold `alpha`.
2. Use a complete sampling frame in which every unit in the lot belongs to exactly one stratum. Include unsampled strata. Establish uniform random selection without replacement independently within each stratum and verify that inspection classifies each sampled unit correctly. The CSV records stratum names and counts, so the sampling and classification checks occur separately.
3. After zero findings, pass the preset `--design` CSV, `--alpha`, and `--tolerance-count` to `audit`. The named strata, populations, and sample sizes must agree with the design. Row order may differ. If the inputs disagree, reconcile the records first. A sampling deviation requires evaluating what was actually done before applying the preset decision rule. If `upper <= T`, the result supports the tolerance at the stated nominal confidence level under that design. If `upper > T`, the zero findings are insufficient to establish the tolerance.

The quickstart supports a limit of four exceptions at 5% risk, with an upper bound of four. With a preset risk threshold of 1%, the same observations give an upper bound of five and insufficient evidence for the limit.

```sh
lotbound audit examples/plan.csv --design examples/design.csv --alpha 0.01 --tolerance-count 4
```

Prepare a UTF-8 CSV up to 128 KiB with one row per stratum. Use `stratum,population` for `plan`, `stratum,population,sample` for `assess`, and `stratum,population,sample,exceptions` for `audit` and `compare`. Each required field needs a value. Headers can be reordered and are matched without regard to case or surrounding whitespace. With `audit --design`, an optional `lot_id` column must contain one consistent ID on every row. If both files include it, their IDs must match. Other extra named columns are ignored. Remove `exceptions` from design files for `assess`. Use whole counts. In quoted numbers such as `"1,200.00"`, commas mark thousands and a period marks the decimal point.

LotBound trims leading and trailing whitespace from stratum names before checking uniqueness. Enter zero in the `exceptions` column after a zero-finding inspection. Set `sample` to zero for an unsampled stratum and include it in the population.

`--tolerance-count` accepts any integer from zero through the lot size. Keep the preset tolerance in your inspection record. Verification uses the tolerance from the certificate when present. Pass `--tolerance-count` to check it against the inspection record or to supply a value for a certificate without one. Use `--plan` and `--alpha` to require a match with the agreed plan and threshold. When the exact threshold is too long for a command-line argument, use `--alpha-file`. The verifier checks the certified placements by local exchange inequalities and recomputes their exact probabilities. [Certificate fields and verification](certificate.md).

### Compare two plans

Pass two zero-finding CSVs with the same stratum names and population sizes. Sample sizes and row order can differ. The command prints each sample budget and its bound at a shared risk threshold, conditional on the zero-finding outcome under each plan. Add `--report` for a side-by-side report. `--primary-label` and `--comparison-label` accept shareable labels of up to 64 printable characters and display them alongside Plan A and Plan B identifiers.

```sh
lotbound compare src/lotbound/data/warehouse-uneven.csv \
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

## Assumptions and limits

See the [README](../README.md#assumptions-and-limits) for input size limits and exit statuses.

- The result is a one-sided frequentist confidence bound for the total number of exceptional units across the strata. The upper endpoint is inclusive. A total is excluded when its maximum miss probability is at most `alpha`. Across repeated samples under the design, the procedure covers the true count at least `1 - alpha` of the time when any finding yields the full-lot bound.
- Sequential stopping, unequal selection probabilities within a stratum, measurement error, and weighted severities require different methods.
- Use unique, printable stratum names of up to 64 characters. The `assess`, `audit`, and `compare` commands take `alpha` as a decimal with up to 12 places. For `verify`, the expected threshold can also be an exact fraction with decimal or `0x` hexadecimal integers. Large fixed-total queries can require large exact integers.
- The report gives a hypothetical allocation that attains the maximum miss probability. With tied optimal placements, the CSV row order can change the placement shown while the bound and maximum miss probability stay the same. Nominal confidence is exact for CLI decimal thresholds. Miss probabilities are rounded for display, and endpoint labels show their exact relation to alpha. The certificate contains the exact fractions.

## Method and validation

The no-finding probability in a stratum is hypergeometric. Adding another exception multiplies this probability by a nonincreasing factor. Selecting the largest factors across strata gives the exact maximum, and a binary search finds its crossing of the risk threshold. LotBound ranks the factors with integers and compares probabilities as exact fractions. [Derivation, complexity, and sources](method.md).

The tests enumerate small populations and samples to check exact maximum probabilities and coverage. They also compare 33 probabilities against a checked-in fixture generated with base R, including two published stratified designs. A separate CI job regenerates that fixture with R 4.5.2 and compares the values within tolerance. One printed endpoint differs from the exact first-excluded count under the paper's convention. The method notes give both exact boundaries. [Reference examples and reproduction](method.md#reference-checks).
