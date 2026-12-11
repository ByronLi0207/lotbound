# Turn a receiving export into a floor checklist

The [WMS export](../examples/receiving-wms.csv) and [station export](../examples/receiving-station.csv) are synthetic. Receipt `DEMO-RCV-001` has 12 control boards of part `DEMO-PCB-01` on two pallets. The station checks connector pin height against limits of 1.85 to 2.15 mm. Set the lot limit to 3 exceptions at 5% risk before drawing the sample.

The [example script](../examples/adapt-receiving.py) uses these column mappings. Change the source names in the script for your own export.

| Export column | Use |
| --- | --- |
| `Receipt No` | Lot ID. On the station export it is optional. |
| `Pallet ID` | Stratum. Count one unit per WMS row within each pallet. |
| `Serial Number` | Unit ID. Use it to join the drawn checklist back to the WMS export. |
| `Part No`, `Supplier Lot`, `Tray`, `Tray Position` | Copy to the floor checklist alongside the receipt, pallet, and serial. |
| Station `Result` | Map `PASS` to `ok` and `FAIL` to `exception`. |

Use a WMS export for one receipt and part, with one unique serial per row and `Qty (ea)` equal to 1. Keep the original station export with the measured height, defect code, inspector ID, and date. The result mapping uses the station's recorded status.

## Build the sample and results

Run these commands from the repository root after [installing LotBound](../README.md#install). Use a fresh output path for each run.

```sh
python3 examples/adapt-receiving.py population examples/receiving-wms.csv --output build/receiving/population.csv
python3 examples/adapt-receiving.py frame examples/receiving-wms.csv --output build/receiving/frame.csv
lotbound plan build/receiving/population.csv --alpha 0.05 --tolerance-count 3 --design-out build/receiving/design.csv
lotbound draw build/receiving/frame.csv build/receiving/design.csv --seed 20261210 --output build/receiving/checklist.csv
python3 examples/adapt-receiving.py pick examples/receiving-wms.csv build/receiving/checklist.csv \
  --output build/receiving/floor-checklist.csv
```

The plan draws three boards from each pallet. Send `floor-checklist.csv` to the inspection team. Its first rows are shown below. In Excel, import the ID and location columns as Text to keep leading zeros.

```csv
Receipt No,Part No,Supplier Lot,Pallet ID,Tray,Tray Position,Serial Number
DEMO-RCV-001,DEMO-PCB-01,DEMO-SUP-07,PALLET-A,A-01,04,DEMO-004
DEMO-RCV-001,DEMO-PCB-01,DEMO-SUP-07,PALLET-A,A-01,03,DEMO-003
```

Convert the station export to unit results.

```sh
python3 examples/adapt-receiving.py result examples/receiving-station.csv --output build/receiving/results.csv
```

```text
Mapped 6 results to LotBound statuses.
CSV written to build/receiving/results.csv.
```

## Archive a receiving inspection

Run the commands in [Build the sample and results](#build-the-sample-and-results) to create the design, checklist, and unit results under `build/receiving/`. Use the same design, risk threshold, exception limit, and seed recorded for the draw. The [inspection record](../examples/receiving-inspection.csv) is synthetic. Choose an unused archive directory on a filesystem with [native no-replace rename support](certificate.md#publish-audit-files).

```sh
lotbound archive build/receiving/checklist.csv build/receiving/results.csv \
  --design build/receiving/design.csv --inspection-record examples/receiving-inspection.csv \
  --seed 20261210 --alpha 0.05 --tolerance-count 3 --output-dir build/receiving/archive
```

```text
Zero findings support the exception limit.
Archive written to build/receiving/archive (summary.csv, report.html, certificate.json).
Upper bound: 3 (25%) at 95% nominal confidence | Limit: 3
Inspected: 6 of 12 units
```

Use one CSV row with `Receipt No`, `Part No`, `Inspection Item`, `Inspection Date`, and `Measurement Unit`. Header case and extra spaces are ignored. Dates use `YYYY-MM-DD`, `YYYY/MM/DD`, or month-first `M/D/YYYY` and are saved as `YYYY-MM-DD`. The receipt must match the checklist's lot. Use a checklist with at least one selected unit and a result for every selected ID.

`archive` reconciles the checklist and results against the design. For zero findings, it writes three files together to a new directory. `summary.csv` has one row with the receipt details, decision, counts in units, and nominal confidence in percent. In Excel, import numeric-only identifiers as Text to keep leading zeros. `report.html` shows the upper bound and sample counts by group. `certificate.json` records the seed, checklist checksum, and source filenames.

```csv
Decision,Receipt No,Part No,Inspection Item,Inspection Date,Measurement Unit,Lot Size (units),Inspected (units),Upper Bound (units),Exception Limit (units),Nominal Confidence (%)
Zero findings support the exception limit.,DEMO-RCV-001,DEMO-PCB-01,Connector pin height,2026-12-10,mm,12,6,3,3,95
```

Keep the source frame, design, checklist, raw measurements, and inspection record with the archive. The checklist SHA-256 identifies the exact CSV used. Repeat `draw` with the saved frame, design, and seed to confirm the selection.

If `archive` reports exceptions and exits 1, follow your inspection procedure.

### Verify against the inspection counts

To verify with `--plan`, use `tally` to write the inspection counts from the checklist, unit results, and design. `archive` already reconciles those inputs when it files the result.

```sh
lotbound tally build/receiving/checklist.csv build/receiving/results.csv \
  --design build/receiving/design.csv --output build/receiving/observations.csv
lotbound verify build/receiving/archive/certificate.json --plan build/receiving/observations.csv \
  --alpha 0.05 --tolerance-count 3
```

```text
Inspection reconciled for lot DEMO-RCV-001: 6 units checked, 0 exceptions.
Inspection counts written to build/receiving/observations.csv.
Verified result. Zero findings support the exception limit.
Upper bound: 3 | Limit: 3
Inspection counts match build/receiving/observations.csv.
```
