# Spot-check an earthquake catalog extract

The USGS earthquake catalog lists every magnitude 4.5 or larger event worldwide. A data analyst who builds a hazard model from the 2025 extract needs a horizontal location error on each record. Instead of reading every row, the analyst checks a random sample and wants an upper bound on how many records could lack that error.
Treat the 8,561 events of 2025 as one lot, grouped by quarter. Before the draw, set a limit of 171 records without a horizontal error (2% of the lot, rounded down) and a risk threshold of 5%. The extract (1.6 MB) was retrieved 2026-12-11. USGS catalog data are in the U.S. public domain; cite the USGS as the source. [Catalog search API](https://earthquake.usgs.gov/fdsnws/event/1/)
The bundled files hold the [population](../examples/usgs-population.csv), the [checklist](../examples/usgs-checklist.csv) drawn with seed 20261211, and the [sampled results](../examples/usgs-results.csv). A record with an empty `horizontalError` field is an `exception`.

## Audit the supplied sample

Install LotBound and run this from the repository root.

```sh
lotbound plan examples/usgs-population.csv --tolerance-count 171 --design-out build/usgs/design.csv
lotbound tally examples/usgs-checklist.csv examples/usgs-results.csv --design build/usgs/design.csv --output build/usgs/observations.csv
lotbound audit build/usgs/observations.csv --design build/usgs/design.csv --tolerance-count 171
```

```text
Minimum sample: 147 of 8,561 units for a limit of 171 exceptions.
Review the planned sample counts in build/usgs/design.csv.
Inspection reconciled for lot USGS-2025-M4.5: 147 units checked, 0 exceptions.
Inspection counts written to build/usgs/observations.csv.
Zero findings support the exception limit.
Upper bound: 171 (1.99743%) at 95% nominal confidence | Limit: 171
Inspected: 147 of 8,561 units
One worst-case placement puts 56 exceptions in 2025-Q4, where 33 of 1,940 units were inspected.
Review the inspection counts in build/usgs/observations.csv.
```

The plan samples 30, 30, 54 and 33 events from the four quarters. All 147 sampled records have a horizontal error. At 95% nominal confidence, at most 171 of the 8,561 records lack one, so the extract meets the 2% limit.

## Rebuild from the catalog

In an empty directory, download the extract and save this script as `make-frame.py`. It writes the frame and a status for every event. USGS revises the catalog, so a later download may give a different draw.

```python
import csv
rows = list(csv.DictReader(open("quakes.csv", newline="")))
with open("usgs-frame.csv", "w", newline="") as frame, open("usgs-status.csv", "w", newline="") as status:
    f, s = csv.writer(frame), csv.writer(status)
    f.writerow(["lot_id", "stratum", "unit_id"]); s.writerow(["unit_id", "result"])
    for row in rows:
        quarter = "2025-Q%d" % ((int(row["time"][5:7]) + 2) // 3)
        f.writerow(["USGS-2025-M4.5", quarter, row["id"]])
        s.writerow([row["id"], "exception" if row["horizontalError"] == "" else "ok"])
```

```sh
curl -fL 'https://earthquake.usgs.gov/fdsnws/event/1/query?format=csv&starttime=2025-01-01&endtime=2026-01-01&minmagnitude=4.5&orderby=time-asc' -o quakes.csv
python3 make-frame.py
{ printf 'stratum,population\n'; awk -F, 'NR > 1 {n[$2]++} END {for (q in n) print q "," n[q]}' usgs-frame.csv | sort; } > usgs-population.csv
lotbound plan usgs-population.csv --tolerance-count 171 --design-out design.csv
lotbound draw usgs-frame.csv design.csv --seed 20261211 --output checklist.csv
awk -F, 'NR == FNR {r[$1] = $2; next} FNR == 1 {print "lot_id,unit_id,result"; next} {print $1 "," $3 "," r[$3]}' usgs-status.csv checklist.csv > usgs-results.csv
lotbound tally checklist.csv usgs-results.csv --design design.csv --output observations.csv
lotbound audit observations.csv --design design.csv --tolerance-count 171
```

## What this cannot tell you

The full extract has 33 records without a horizontal error, well under the bound. The bound covers only this one field in this one extract. It does not say whether the recorded errors, locations or magnitudes are correct.
