# LotBound guide

## Quickstart

Follow the [installation instructions](../README.md#install) and run the commands from the repository root. The example sets a limit of four exceptions and a risk threshold (`alpha`) of 5% before inspection, then uses the supplied counts from an inspection that found none. [Example inspection record](../examples/inspection-record.md), [design CSV](../examples/design.csv), [inspection CSV](../examples/plan.csv).

Choose a folder that does not exist yet. LotBound creates it and saves both files there. Use the certificate in that folder when you verify. If your system or drive cannot save the files together, [save them separately](#export-individual-files).

```sh
lotbound assess examples/design.csv --alpha 0.05 --tolerance-count 4
lotbound audit examples/plan.csv --design examples/design.csv \
  --alpha 0.05 --tolerance-count 4 --output-dir build/inspection
lotbound verify build/inspection/certificate.json \
  --plan examples/plan.csv --alpha 0.05 --tolerance-count 4 --json
```

The design's maximum chance of missing all 5 exceptions is 4% (1/25). After zero findings, the audit reports an upper bound of 4 exceptions and saves `certificate.json` and `report.html` together. The certificate includes the preset limit. When you verify, use the recorded inspection counts and the risk threshold and exception limit set before sampling. The original inspection record shows when you set the limit. This verification returns `"certificate_valid": true` and `"tolerance_met": true`. Verification exits 2 if the supplied limit differs from the saved one. [Certificate format](certificate.md).

### Export individual files

After installing and assessing the design, give the report and certificate separate output paths. Use the certificate path in the verification command.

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

## Check the warehouse certificates

Generate the bundled comparison report and its two certificates.

```sh
lotbound demo --output build/warehouse-demo
```

```text
Uneven warehouse allocation
Zero findings provide insufficient evidence for the exception limit.
Upper bound: 776 (7.76%) at 95% nominal confidence | Limit: 200
Inspected: 200 of 10,000 units
One worst-case placement puts 776 exceptions in Returns, where 2 of 1,000 units were inspected.

Proportional warehouse allocation
Zero findings support the exception limit.
Upper bound: 147 (1.47%) at 95% nominal confidence | Limit: 200
Inspected: 200 of 10,000 units
One worst-case placement puts 59 exceptions in Receiving, where 80 of 4,000 units were inspected.
Open build/warehouse-demo/report.html.
```

Nominal confidence is 100% minus the risk threshold. Here, a 5% risk threshold gives 95% nominal confidence. A worst-case placement shows how the exceptions at the upper bound could be spread across the lot to give the sample the highest chance of missing them all.

Verify both certificates against the bundled inspection counts.

```sh
lotbound verify build/warehouse-demo/uneven.json \
  --plan src/lotbound/data/warehouse-uneven.csv --alpha 0.05 --tolerance-count 200 --json
lotbound verify build/warehouse-demo/balanced.json \
  --plan src/lotbound/data/warehouse-balanced.csv --alpha 0.05 --tolerance-count 200 --json
```

Both certificates return `"certificate_valid": true`. The uneven result has an upper bound of 776 and `"tolerance_met": false`. The proportional result has an upper bound of 147 and `"tolerance_met": true`.

## Check the balanced warehouse design

Assess the bundled 200-unit design before inspection. Set the exception limit to 200 and the risk threshold to 5%.

```sh
lotbound assess examples/warehouse-balanced.csv --tolerance-count 200
```

```text
Zero findings would support the exception limit.
Population: 10,000 | Planned sample: 200 | Tolerance: 200
Review the planned sample counts in examples/warehouse-balanced.csv.
```

### Publish a warehouse audit

Use the [quickstart output instructions](#quickstart). This example uses a limit of four exceptions and the default 5% risk threshold.

```sh
lotbound audit examples/plan.csv --tolerance-count 4 --output-dir build/audit
```

```text
Zero findings support the exception limit.
Upper bound: 4 (40%) at 95% nominal confidence | Limit: 4
Inspected: 5 of 10 units
One worst-case placement puts 4 exceptions in Back, where 1 of 5 units were inspected.
Open build/audit/report.html.
```

Pass `--design` to check the counts against the preset design. This warehouse example uses a limit of 200 exceptions at 5% risk.

```sh
lotbound audit src/lotbound/data/warehouse-balanced.csv --design examples/warehouse-balanced.csv \
  --alpha 0.05 --tolerance-count 200 --output-dir build/warehouse-audit
```

```text
Zero findings support the exception limit.
Upper bound: 147 (1.47%) at 95% nominal confidence | Limit: 200
Inspected: 200 of 10,000 units
One worst-case placement puts 59 exceptions in Receiving, where 80 of 4,000 units were inspected.
Open build/warehouse-audit/report.html.
```

The output directory contains `report.html` and `certificate.json`.

With `--design`, an observations CSV declaring the same `lot_id` on every row puts that ID in the HTML title and report body. If the design also declares a lot ID, it must match the observations.

```sh
lotbound audit examples/observations-with-lot.csv --design examples/design.csv \
  --tolerance-count 4 --output-dir build/receipt-audit
```

Use `--design-columns` to map missing `stratum`, `population`, or `sample` headers in the approved design export. Standard headers take priority, and `--columns` still applies to the observations.

```sh
lotbound audit examples/depot-results.csv --design examples/depot-approved.csv \
  --columns 'stratum=Depot Code,population=Stock Units,sample=Checks Completed,exceptions=Exceptions Recorded' \
  --design-columns 'stratum=Depot Code,population=Stock Units,sample=Checks Assigned' \
  --tolerance-count 2 --output-dir build/depot-audit
```

```text
Zero findings support the exception limit.
Upper bound: 2 (11.111111%) at 95% nominal confidence | Limit: 2
Inspected: 11 of 18 units
```

### Verify a warehouse certificate

[Publish the warehouse audit](#publish-a-warehouse-audit) first. Check its certificate against the inspection counts and the preset threshold and limit.

```sh
lotbound verify build/warehouse-audit/certificate.json --plan src/lotbound/data/warehouse-balanced.csv \
  --alpha 0.05 --tolerance-count 200
```

```text
Verified result. Zero findings support the exception limit.
Upper bound: 147 | Limit: 200
Inspection counts match src/lotbound/data/warehouse-balanced.csv.
```

### Compare designs before inspection

Run `assess` on the two warehouse designs to compare their sample budgets and risk at the same tolerance and alpha.

```sh
lotbound assess examples/warehouse-uneven.csv \
  examples/warehouse-balanced.csv --alpha 0.05 --tolerance-count 200 --details
```

The maximum chance of missing all 201 exceptions is about 63.82% for the uneven design and 1.65% for the proportional design. The design files must describe the same groups, called strata, with matching names and population sizes. Their sample counts and row order can differ. Detailed text and JSON show a hypothetical spread of exceptions that the sample would be most likely to miss. Add `--exact-risk` for full fractions in text output or `--json` for machine-readable exact results. If the exception limit equals the lot size, every possible count is within the limit.

The reported maximum is the highest chance of finding no exceptions in any lot over the limit. A design passes if that chance is at or below the risk threshold. For a lot within the limit, the chance of finding none depends on where the exceptions are. [Decision rule and example](method.md#assess-a-preset-tolerance), [runnable Python comparison](python-api.md#assess-a-plan-before-inspection).

### Check an unsampled stratum

In the small design, Front and Back each contain five units. With Back unsampled, all five exceptions could be there, making the chance of zero findings 100% at the first unacceptable total. Adding one Back draw lowers the maximum miss chance to 4%, so zero findings under the revised design would support tolerance 4 at 5% risk. Evaluate both plans before drawing either sample.

```sh
lotbound assess examples/design-unsampled.csv examples/design.csv \
  --alpha 0.05 --tolerance-count 4
```

## Plan a warehouse sample

This synthetic lot has 10,000 units across four groups. Before inspection, set a limit of 200 exceptions and a 5% risk threshold. Find the smallest sample using the group populations in the sample warehouse file.

```sh
lotbound plan examples/warehouse-balanced.csv --tolerance-count 200
```

```text
Minimum sample: 147 of 10,000 units for a limit of 200 exceptions.
Sample by stratum:
  Receiving: 59
  Reserve: 44
  Pick faces: 29
  Returns: 15
```

Use `--design-out` to save the allocation for `assess` or `draw`.

```sh
lotbound plan examples/warehouse-balanced.csv --alpha 0.05 --tolerance-count 200 \
  --design-out build/warehouse/design.csv
```

```text
Minimum sample: 147 of 10,000 units for a limit of 200 exceptions.
Review the planned sample counts in build/warehouse/design.csv.
```

Add `--details` to show the allocation and risk in the terminal.

If your export lists individual units, use `--from-frame` with the same `lot_id,stratum,unit_id` CSV you will pass to `draw`. LotBound counts one row per unique unit in the lot.

```sh
lotbound plan examples/unit-frame.csv --from-frame --tolerance-count 4 \
  --design-out build/frame-design.csv
```

```text
Minimum sample: 4 of 10 units for a limit of 4 exceptions.
Review the planned sample counts in build/frame-design.csv.
```

Use the same `--frame-columns` mapping for `plan --from-frame` and `draw` when the frame export uses other headers. Each mapping applies only when its standard header is absent.

```sh
columns='lot_id=Job Number,stratum=Production Line,unit_id=Bundle Barcode'
lotbound plan examples/bindery-frame.csv --from-frame --frame-columns "$columns" \
  --tolerance-count 1 --design-out build/bindery-design.csv
lotbound draw examples/bindery-frame.csv build/bindery-design.csv --frame-columns "$columns" \
  --seed 51 --keep-column 'Staging Bay' --output build/bindery-checklist.csv
```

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

### Draw a checklist

Run `lotbound draw --help` to see the required frame, design, seed, and output path. The help begins with this usage line.

```text
usage: lotbound draw [-h] --seed SEED --output OUTPUT [--keep-column HEADER]
                     [--details] [--frame-columns FIELD=HEADER,...]
                     frame design
```

```sh
lotbound draw examples/unit-frame.csv examples/design.csv --seed 2026 --output build/checklist.csv
```

```text
Checklist ready for lot RCV-241017-06: 5 of 10 units.
Share build/checklist.csv with the inspection team.
```

The frame and checklist use `lot_id,stratum,unit_id` for one lot with unique unit IDs. The draw selects units at random within each stratum and selects each unit at most once. Keep the frame, design, and seed to repeat the draw, even if the rows are reordered. Use `--details` for per-stratum counts. For a workflow with real manufacturing records, see the [SECOM line-test case](case-secom.md). For a zero-finding audit of a public data catalog, see the [USGS earthquake case](case-usgs.md). For a comparison of sample plans before a catalog import, see the [USDA Foundation Foods case](case-foundation-foods.md).

Use `--keep-column` for fields the inspection team needs, such as a location or file path, and repeat it for additional headers. This example uses the [design generated from the frame](#plan-a-warehouse-sample) and appends `location` to the standard checklist fields.

```sh
lotbound draw examples/unit-frame.csv build/frame-design.csv --seed 2026 \
  --keep-column location --output build/location-checklist.csv
head -3 build/location-checklist.csv
```

```text
Checklist ready for lot RCV-241017-06: 4 of 10 units.
Share build/location-checklist.csv with the inspection team.
lot_id,stratum,unit_id,location
RCV-241017-06,Back,0034727,B-04-01
RCV-241017-06,Back,0034743,B-04-03
```

### Tally the checklist results

[Draw the checklist](#draw-a-checklist) first. Return one `unit_id,result` row per selected unit with `ok` or `exception`. If the results include `lot_id`, fill it in on every row with the same ID as the checklist.

Run `lotbound tally --help` to see the required checklist, results, design, and output path.

```text
usage: lotbound tally [-h] --design DESIGN --output OUTPUT [--details]
                      [--include-lot-id] [--result-columns FIELD=HEADER,...]
                      checklist results
```

```sh
lotbound tally build/checklist.csv examples/unit-results.csv --design examples/design.csv --output build/observations.csv
```

```text
Inspection reconciled for lot RCV-241017-06: 5 units checked, 0 exceptions.
Inspection counts written to build/observations.csv.
```

For a scanner export, use `--result-columns` to map missing headers. Each mapping is used only if the corresponding standard header is absent.

```sh
lotbound tally build/checklist.csv examples/unit-results-export.csv --design examples/design.csv \
  --result-columns 'lot_id=Inspection Batch,unit_id=Item Barcode,result=Scan Outcome' \
  --output build/scanner-observations.csv
```

```text
Inspection reconciled for lot RCV-241017-06: 5 units checked, 0 exceptions.
Inspection counts written to build/scanner-observations.csv.
```

Add `--include-lot-id` to carry the checklist lot ID into every observations row. The checklist must contain at least one selected unit, and `audit --design` uses the ID in the HTML report.

```sh
lotbound tally build/checklist.csv examples/unit-results.csv --design examples/design.csv \
  --include-lot-id --output build/observations-with-lot.csv
head -2 build/observations-with-lot.csv
```

```text
Inspection reconciled for lot RCV-241017-06: 5 units checked, 0 exceptions.
Inspection counts written to build/observations-with-lot.csv.
lot_id,stratum,population,sample,exceptions
RCV-241017-06,Front,5,4,0
```

### Hand off cold-room label discrepancies

Use `--pass-fail` when the scanner records `PASS` and `FAIL` (case-insensitive). The standard `ok` and `exception` values still work.
For a separate follow-up CSV, use `--exceptions-only` with a fresh output path and repeat `--keep-column` for the checklist fields the team needs. LotBound reconciles every checked unit before writing one row per exception in checklist order, or a header alone when there are no findings.

```sh
frame='lot_id=Count Journal,stratum=Zone,unit_id=License Plate'
results='lot_id=Count Journal,unit_id=License Plate,result=Check status'
lotbound plan examples/cold-stock.csv --from-frame --frame-columns "$frame" \
  --alpha 0.05 --tolerance-count 3 --design-out build/cold-design.csv
lotbound draw examples/cold-stock.csv build/cold-design.csv --frame-columns "$frame" --seed 53 \
  --keep-column 'Item number' --keep-column 'Batch number' --keep-column 'Best before date' \
  --keep-column Location --output build/cold-checklist.csv
lotbound tally build/cold-checklist.csv examples/label-checks.csv --design build/cold-design.csv \
  --result-columns "$results" --pass-fail --include-lot-id --output build/cold-observations.csv
lotbound tally build/cold-checklist.csv examples/label-checks.csv --design build/cold-design.csv \
  --result-columns "$results" --pass-fail --exceptions-only --keep-column 'Item number' \
  --keep-column 'Batch number' --keep-column 'Best before date' --keep-column Location \
  --output build/cold-follow-up.csv
cat build/cold-follow-up.csv
```

```text
Exceptions found. Follow your inspection procedure.
Inspection reconciled for lot CHILL-W50: 8 units checked, 2 exceptions.
Inspection exceptions written to build/cold-follow-up.csv.
lot_id,stratum,unit_id,Item number,Batch number,Best before date,Location
CHILL-W50,Chill-A,00000006,000618,DIP-261205-B,2026-12-17,Chill-A-03
CHILL-W50,Chill-B,00000011,000472,YOG-261204-A,2026-12-15,Chill-B-06
```

### Audit the checklist counts

```sh
lotbound audit build/observations.csv --design examples/design.csv --alpha 0.05 --tolerance-count 4
```

```text
Zero findings support the exception limit.
Upper bound: 4 (40%) at 95% nominal confidence | Limit: 4
Inspected: 5 of 10 units
One worst-case placement puts 4 exceptions in Back, where 1 of 5 units were inspected.
Review the inspection counts in build/observations.csv.
```

## Archive a receiving inspection

Follow the [receiving case](case-receiving.md) to prepare the checklist, [archive the inspection](case-receiving.md#archive-a-receiving-inspection), and verify its certificate.

## Hand off a week of receipts

Use one inspection record per receipt and one reconciled count row per pallet. The [inspection records](../examples/receiving-week-records.csv) and [pallet counts](../examples/receiving-week-counts.csv) below are synthetic.

```sh
lotbound weekly examples/receiving-week-records.csv examples/receiving-week-counts.csv \
  --alpha 0.05 --output build/receiving-week.csv
```

```text
2 of 3 receipts need follow-up.
Weekly handoff written to build/receiving-week.csv.
```

The CSV starts with the table header. Counts are in units (ea).

```csv
Receipt No,Part No,Inspection Item,Decision,Inspected,Exceptions,Exception Limit (ea),Upper Bound (ea)
DEMO-RCV-102,DEMO-CON-02,Connector pin height,Follow inspection procedure,6,2,3,
DEMO-RCV-103,DEMO-CON-03,Connector pin height,Insufficient evidence for the exception limit,2,0,3,9
DEMO-RCV-101,DEMO-CON-01,Connector pin height,Supports the exception limit,6,0,3,3
```

Use a fresh `.html` output path for a report with the source file names, inspection dates, and nominal confidence. In Excel, import numeric-only IDs as Text to keep leading zeros.

- **Records** use `GRN` (or `Receipt No` or `Receipt Number`), `SKU` (or `Part No` or `Item Number`), `Inspection Item`, `Inspection Date`, `Measurement Unit`, and the preset `Exception Limit (ea)` (or `Exception Limit (units)`).
- **Counts** use `GRN` (or `Receipt No` or `lot_id`), `LPN` (or `Pallet ID` or `stratum`), `population`, `sample`, and `exceptions`. Copy the rows from each receipt's `tally` output into this file. Fill in the original receipt ID on each row. Include every pallet, even if you sampled no units from it.
- Header case and extra spaces are ignored. Use the [receiving export date formats](#reconcile-the-pallet-counts-separately) and whole counts, such as `1250` or quoted `"1,250.00"`.

Use the same preset `--alpha` for all receipts. The command checks the counts and assumes the inspections were reconciled against their fixed designs. It lists exceptions first, followed by insufficient evidence and inspections with no units checked. The basic handoff always includes `Upper Bound (ea)`. It leaves the cell blank for inspections with exceptions or inspections still pending. A written handoff exits 0 with or without findings.

Use `--receiving-details` to show the lot size and inspection date on each row. With these details on, `weekly` leaves out `Upper Bound (ea)` if none of the inspections has a bound.

Use `weekly --day-first` when the inspection records use `D/M/YYYY` throughout their year-last dates. Year-first dates remain valid, and the handoff displays ISO dates.

```sh
lotbound weekly examples/receiving-week-records-day-first.csv examples/receiving-week-counts.csv \
  --day-first --receiving-details --output build/receiving-week-day-first.csv
```

## Reconcile weekly receiving exports

### Check the frozen sample in the weekly handoff

Use `weekly-exports` with `--frozen-samples` to check the selected serials before sign-off. This example uses the synthetic [inspection records](../examples/receiving-export-records.csv), [WMS quantities](../examples/receiving-export-wms.csv), [station results](../examples/receiving-export-station.csv), [preset plan](../examples/receiving-export-plan.csv), and [frozen list](../examples/receiving-export-sample-list.csv).

```sh
lotbound weekly-exports examples/receiving-export-records.csv examples/receiving-export-wms.csv \
  examples/receiving-export-station.csv examples/receiving-export-plan.csv \
  --frozen-samples examples/receiving-export-sample-list.csv \
  --alpha 0.05 --output build/receiving-signoff.html
```

```text
4 of 4 inspections need follow-up. 1 needs frozen sample review.
Weekly handoff written to build/receiving-signoff.html.
```

Order line `020` on receipt `00047107` shows `Review frozen sample` with six results for six planned units and a blank upper bound. Its details point to `DEMO-009` outside the sample and `DEMO-013` missing on pallet `000703`. Receipt `00047108` shows `Inspection pending` with no results for its 12 planned units. The failed units for line `010` include serial `DEMO-002` on pallet `000701` with `Pin Height (mm)` of `2.197`.

Keep the original `GRN`, `LPN`, and `Serial Number` in the frozen list and station results. Include `Order Line` and `Inspection Item` in both when the other exports use those keys. Keep measurement headers with units, such as `Pin Height (mm)`, in the station file.

Frozen sample review flags results for serials outside the sample for their pallet, frozen serials on unplanned pallets, and frozen counts that differ from the plan. With matching serials and no failures, an unfinished inspection shows `Inspection pending` or `Inspection in progress`. The upper bound stays blank while the inspection is unfinished or needs frozen sample review. Follow the inspection procedure when the station reports a failure.

Each run writes one file. Use `.html` to open serial differences and failed units from the inspection row. The report shows the source file names, count unit, risk threshold, confidence, and version above the summary. Use `.csv` for a spreadsheet and read `Unit Details` in the same row. In Excel, import numeric-only IDs as Text to keep leading zeros. Use `--include-failures` to include failed units when running without a frozen list.

### Reconcile the pallet counts separately

Save three local CSVs for the same reporting period. The [WMS export](../examples/receiving-export-wms.csv), [station export](../examples/receiving-export-station.csv), [preset plan](../examples/receiving-export-plan.csv), and [inspection records](../examples/receiving-export-records.csv) below are synthetic.

| File | Columns to keep |
| --- | --- |
| WMS | `GRN`, `LPN`, `SKU`, `Qty (ea)`, and `Supplier Lot` if available. Use one quantity row per pallet. |
| Station | `GRN`, `LPN`, `Serial Number`, and `Result`. Use one row per inspected serial with `PASS` or `FAIL`. You can also keep `Inspection Date` and the original measurements. |
| Preset plan | `GRN`, `LPN`, and `sample`. Include a row for every pallet, including pallets with a planned sample of zero. Add `population` if the plan records it. |

Match all three by the original `GRN` and `LPN` when each receipt has one inspection. For multiple order lines or inspection items, include `Order Line` and `Inspection Item` in the station, preset plan, and inspection records. Include `Order Line` in WMS. If WMS has no inspection item, its pallet quantities apply to each item on that order line. Include `Inspection Item` in WMS to link each quantity to a specific item. The handoff preserves receipt, order line, part, and inspection item.

`Receipt Number` and `Pallet Number` also work for `GRN` and `LPN`. In WMS, `Item Number` and `Quantity (ea)` work for `SKU` and `Qty (ea)`. In station results, `Inspection Result` works for `Result`.

Header case and extra spaces are ignored. Save as UTF-8 CSV, with or without a BOM. Counts are whole units, such as `1250` or quoted `"1,250"`. Use a point for decimals. Use `YYYY-MM-DD` or `YYYY/MM/DD` for dates. Slash dates with the year last are read month first (`M/D/YYYY`). For day-first exports, convert the entire date column to `YYYY-MM-DD` (for example, `10/12/2026` becomes `2026-12-10`). In Excel, import numeric IDs as Text to preserve leading zeros.

```sh
lotbound reconcile examples/receiving-export-wms.csv examples/receiving-export-station.csv \
  examples/receiving-export-plan.csv --output build/receiving-export-counts.csv
lotbound weekly examples/receiving-export-records.csv build/receiving-export-counts.csv \
  --alpha 0.05 --output build/receiving-export-week.csv
```

```text
0 of 7 pallet rows need reconciliation. 1 pending.
Reconciliation written to build/receiving-export-counts.csv.
3 of 4 inspections need follow-up.
Weekly handoff written to build/receiving-export-week.csv.
```

The first lines in the counts file show a pending pallet and a matched pallet with a failure.

```csv
GRN,LPN,SKU,Order Line,Inspection Item,Supplier Lot,Lot Size (ea),Planned Sample (ea),Inspected (ea),Exceptions (ea),Reconciliation
00047108,000705,DEMO-CON-C,010,Pin height at front,DEMO-LOT-D,1250,12,0,0,Pending
00047107,000701,DEMO-CON-A,010,Pin height at front,DEMO-LOT-A,6,3,3,1,Matched
```

Reconciliation counts the station's recorded results and compares them with the preset sample on each pallet. It lists unmatched or conflicting rows first and gives a source location and a fix. Correct the source exports and rerun with a fresh output path until every row is matched or pending. If there are no results for an entire inspection with a positive preset sample, the affected pallets are marked `Pending`. A partially inspected group needs reconciliation when a pallet's count differs from its plan.

`weekly` sums the pallet quantities for each inspection and takes the inspection date from its record. It carries supplier lot IDs forward when available. The handoff shows six of twelve units inspected for the front pins and two of twelve for the rear pins on the same order line.

```csv
Receipt No,Order Line,Part No,Inspection Item,Supplier Lot,Inspection Date,Decision,Inspected (ea),Lot Size (ea),Exceptions (ea),Exception Limit (ea),Upper Bound (ea)
00047107,010,DEMO-CON-A,Pin height at front,DEMO-LOT-A; DEMO-LOT-B,2026-12-08,Follow inspection procedure,6,12,2,3,
00047107,010,DEMO-CON-A,Pin height at rear,DEMO-LOT-A; DEMO-LOT-B,2026-12-08,Insufficient evidence for the exception limit,2,12,0,3,9
```

Keep the station export and preset plan with the handoff. Use the [frozen serial check](#check-the-frozen-list-of-serials) to match inspected serials across the week.

Choose `.csv` for Excel or to pass counts to `weekly`. For a report with file names, units, and version above the table, choose `.html` as the output path. The weekly report also shows the shared nominal confidence above the table.

### Keep inspections in progress at the weekly cutoff

Run `weekly-exports` with the inspection records, WMS quantities, station results, and preset plan saved for the same cutoff. This example uses the synthetic receiving files above and a [station export taken during inspection](../examples/receiving-export-station-cutoff.csv).

```sh
lotbound weekly-exports examples/receiving-export-records.csv examples/receiving-export-wms.csv \
  examples/receiving-export-station-cutoff.csv examples/receiving-export-plan.csv \
  --alpha 0.05 --output build/receiving-cutoff-week.csv
```

```text
4 of 4 inspections need follow-up. 1 in progress.
Weekly handoff written to build/receiving-cutoff-week.csv.
```

Order line `020` has four of six results. The rear pins on order line `010` have both planned results and an upper bound of nine units. These are two lines from the same CSV.

```csv
Receipt No,Order Line,Part No,Inspection Item,Pallet IDs,Supplier Lot,Inspection Date,Decision,Inspected (ea),Planned Sample (ea),Lot Size (ea),Exceptions (ea),Exception Limit (ea),Upper Bound (ea)
00047107,020,DEMO-CON-B,Pin height at front,000703; 000704,DEMO-LOT-C,2026-12-09,Inspection in progress,4,6,12,0,3,
00047107,010,DEMO-CON-A,Pin height at rear,000701; 000702,DEMO-LOT-A; DEMO-LOT-B,2026-12-08,Insufficient evidence for the exception limit,2,2,12,0,3,9
```

An inspection stays pending until the first result arrives. As soon as an exception is recorded, the decision is `Follow inspection procedure`. If inspection has started and there are no exceptions, the decision is `Inspection in progress` until the planned counts are reached. The row shows the actual and planned counts. An upper bound is calculated after all planned results arrive with zero exceptions. Extra results, unmatched keys, and conflicting quantities require a source correction before a handoff can be written.

Choose `.html` for a handoff with source file names, count units, nominal confidence, and the LotBound version above the table. Add `--include-failures` to include the failed serials and their station measurements. Choose `.csv` for Excel and import numeric IDs as Text. The upper-bound column is omitted when every row has a blank bound.

### Check the frozen list of serials

Save one row per selected serial in the frozen list with `GRN`, `LPN`, and `Serial Number`. Keep `Order Line` and `Inspection Item` in both files when an inspection uses those keys. For a list from `draw`, `lot_id`, `stratum`, and `unit_id` are also accepted. Compare the [synthetic frozen list](../examples/receiving-export-sample-list.csv) with the station export before signing off.

```sh
lotbound reconcile-serials examples/receiving-export-sample-list.csv examples/receiving-export-station.csv \
  --output build/receiving-serials.csv
```

```text
2 of 4 inspections need serial review. 13 matched, 13 not inspected, 1 outside the sample.
Reconciliation written to build/receiving-serials.csv.
```

The report groups serials by inspection. Two rows show a substitution even though the pallet has the planned count.

```csv
GRN,LPN,Order Line,Inspection Item,Serial Number,Status
00047107,000703,020,Pin height at front,DEMO-009,Outside sample
00047107,000703,020,Pin height at front,DEMO-013,Not inspected
```

PASS and FAIL results both count as matched when their keys agree. A serial recorded on a different pallet appears at the two pallet keys with the corresponding statuses. Use a fresh `.html` output path for a report with the source names and totals above the table.

## Installation and tests

From a Git checkout, install the locked development dependencies and run the tests.

```sh
uv sync --locked
uv run --locked pytest -q
```

LotBound and its synthetic demo have no runtime dependencies and run offline. See the [installation instructions](../README.md#install) and the [CI script](../scripts/ci.sh).

When you hand off results, record the commit ID and the package version. The same version can appear in different commits.

## Use your own inspection

1. Before inspecting, set the maximum acceptable exception count `T` and the risk threshold `alpha`.
2. List every unit in the lot and put it in exactly one group. Include groups you do not sample. Sample each group independently. At each pick, give every remaining unit in that group the same chance and select each unit at most once. Check that the inspection marks each sampled unit correctly. `audit` checks the counts. You check the draw and the inspection.
3. After zero findings, pass the preset `--design` CSV, `--alpha`, and `--tolerance-count` to `audit`. The named strata, populations, and sample sizes must agree with the design. Row order may differ. If the inputs disagree, reconcile the records first. A sampling deviation requires evaluating what was actually done before applying the preset decision rule. If `upper <= T`, the result supports the tolerance at the stated nominal confidence level under that design. If `upper > T`, the zero findings are insufficient to establish the tolerance.

The quickstart supports a limit of four exceptions at 5% risk, with an upper bound of four. With a preset risk threshold of 1%, the same observations give an upper bound of five and insufficient evidence for the limit.

```sh
lotbound audit examples/plan.csv --design examples/design.csv --alpha 0.01 --tolerance-count 4
```

`--tolerance-count` accepts any integer from zero through the lot size. Keep the preset tolerance in your inspection record. Verification uses the tolerance from the certificate when present. Pass `--tolerance-count` to check it against the inspection record or to supply a value for a certificate without one. Use `--plan` and `--alpha` to require a match with the agreed plan and threshold. Verification checks that the saved bound follows from the inspection counts and risk threshold. [Certificate fields and verification](certificate.md).

### Compare two plans

Pass two zero-finding CSVs with the same stratum names and population sizes. Sample sizes and row order can differ. For each plan, the command prints the sample size and the upper bound you would get if the sample found no exceptions. Both plans use the same risk threshold. Add `--report` for a side-by-side report. `--primary-label` and `--comparison-label` accept shareable labels of up to 64 printable characters and display them alongside Plan A and Plan B identifiers.

```sh
lotbound compare src/lotbound/data/warehouse-uneven.csv \
  src/lotbound/data/warehouse-balanced.csv --alpha 0.05 --tolerance-count 200 \
  --primary-label Uneven --comparison-label Proportional --report build/comparison.html
```

```text
Plan A: Uneven sample allocation
Zero findings provide insufficient evidence for the exception limit.
Upper bound: 776 (7.76%) at 95% nominal confidence | Limit: 200
Inspected: 200 of 10,000 units
One worst-case placement puts 776 exceptions in Returns, where 2 of 1,000 units were inspected.

Plan B: Proportional sample allocation
Zero findings support the exception limit.
Upper bound: 147 (1.47%) at 95% nominal confidence | Limit: 200
Inspected: 200 of 10,000 units
One worst-case placement puts 59 exceptions in Receiving, where 80 of 4,000 units were inspected.
Open build/comparison.html.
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

## Input files

Use UTF-8 CSV. Population, design, and observation files can be up to 128 KiB. Use one row per stratum in these files.

- For `plan`, use `stratum,population`.
- For `assess`, use `stratum,population,sample`. Remove the `exceptions` column from design files.
- For `audit` and `compare`, use `stratum,population,sample,exceptions`.
- For the frame and checklist, use `lot_id,stratum,unit_id`. Use `unit_id,result` for checklist results, with `ok` or `exception` by default. If the results include `lot_id`, it must match the checklist in every row.

Fill in each required field. Header order, case, and surrounding whitespace can vary. With `audit --design`, an optional `lot_id` must be consistent in every row. When both files include it, their IDs must match. Other extra named columns are ignored. Use whole counts. In quoted numbers such as `"1,200.00"`, commas mark thousands and a period marks the decimal point.

LotBound trims leading and trailing whitespace from stratum names before checking uniqueness. Enter zero in `exceptions` after a zero-finding inspection. Include each unsampled stratum with `sample` set to zero.

### Audit a WMS export

`audit` and `verify --plan` recognize `Zone`, `On Hand Units`, `Counted Units`, and `Discrepancies` when the corresponding standard headers are absent. Use `--columns` to specify other headers for missing fields and pass the same mapping when verifying a certificate against that export. When a mapping is used, the output lists the selected headers in `Input columns` or in `input_columns` with `--json`.

Use a separate source column for each field. If a header contains a comma, put double quotes around the entire mapping pair, as in `--columns 'stratum=Area,"sample=Count, checked"'`.

```sh
cat > wms-zero.csv <<'CSV'
Zone,On Hand Units,Counted Units,Discrepancies
Zone A,1200,19,0
Zone B,1600,28,0
Zone C,2050,48,0
CSV
lotbound audit wms-zero.csv --columns 'stratum=Zone,population=On Hand Units,sample=Counted Units,exceptions=Discrepancies'
```

```text
Zero exceptions found.
Upper bound: 174 (3.587629%) at 95% nominal confidence
Inspected: 95 of 4,850 units
One worst-case placement puts 139 exceptions in Zone A, where 19 of 1,200 units were inspected.
Review the inspection counts in wms-zero.csv.
Input columns: stratum='Zone', population='On Hand Units', sample='Counted Units', exceptions='Discrepancies'.
```

For an export with a recorded discrepancy, `audit` explains why the upper bound is unavailable and exits with status 1.

```sh
sed 's/Zone B,1600,28,0/Zone B,1600,28,1/' wms-zero.csv > wms-one.csv
lotbound audit wms-one.csv
```

```text
Exceptions found. Follow your inspection procedure.
No upper bound was computed. The exact method requires zero observed exceptions.
Inspected: 95 of 4,850 units
Recorded exceptions: 1. Review wms-one.csv with the inspection record.
Input columns: stratum='Zone', population='On Hand Units', sample='Counted Units', exceptions='Discrepancies'.
```

## Assumptions and limits

- Set `--tolerance-count` and `--alpha` before inspection. The default alpha is 0.05.
- Sample randomly without replacement within each stratum and independently across strata. Classify each sampled unit correctly.
- Include 1 to 128 strata and up to 1,000,000 units. Include unsampled strata with `sample` set to zero.
- A completed zero-finding audit exits 0 even if the evidence is insufficient. If the sample finds any exceptions, `audit` and `archive` exit with status 1 and write no result files. Follow your inspection procedure. Invalid input exits 2.
- The upper bound includes the count shown. At 95% nominal confidence, any higher count would lead to a finding in at least 95% of repeated samples under the plan. LotBound gives an upper bound only when the sample finds no exceptions.
- Sequential stopping, unequal selection probabilities within a stratum, measurement error, and weighted severities require different methods.
- Use unique, printable stratum names of up to 64 characters. For `--alpha`, use a decimal with up to 12 places, such as `0.05` for 5%. For verification, you can also use a fraction such as `1/20`. [Verify with a threshold file](certificate.md#verify-with-a-threshold-file).
- If several worst-case placements tie, the CSV row order can change which one the report shows. The bound and miss probability stay the same. LotBound rounds miss probabilities for display and shows whether the exact values are above, below, or equal to the risk threshold. The certificate keeps the exact fractions.

## Method and validation

The method notes describe the exact [bound calculation](method.md) and how to reproduce the [independent R checks](method.md#reference-checks).
