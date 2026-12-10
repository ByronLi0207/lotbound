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

Convert the station export, then check it against the drawn IDs and design.

```sh
python3 examples/adapt-receiving.py result examples/receiving-station.csv --output build/receiving/results.csv
lotbound tally build/receiving/checklist.csv build/receiving/results.csv \
  --design build/receiving/design.csv --output build/receiving/observations.csv
```

```text
Mapped 6 results to LotBound statuses.
CSV written to build/receiving/results.csv.
Inspection reconciled for lot DEMO-RCV-001: 6 units checked, 0 exceptions.
Inspection counts written to build/receiving/observations.csv.
```
