# Spot-check semiconductor line tests

SECOM records real pass or fail results from semiconductor line tests. A quality engineer can use this replay to ask how many archived records to check across test months before relying on zero failures.
Treat the published rows as one fixed review lot. Before the draw, set an example limit of 78 failures (5% of the lot, rounded down) and a risk threshold of 5%.
Download the labels file (40,638 bytes, retrieved 2026-12-10). The source lists the creators and citation. [SECOM source and credit](https://archive.ics.uci.edu/dataset/179/secom) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)
The prepared files group rows by test month, add IDs by source row number, and turn sampled pass or fail labels into `ok` or `exception`. [Population](../examples/secom-population.csv) · [Frame](../examples/secom-frame.csv) · [Sampled results](../examples/secom-results.csv)

## Plan from the supplied population

Install LotBound and run this from the repository root. The default risk threshold is 5%.

```sh
lotbound plan examples/secom-population.csv --tolerance-count 78
```

```text
Minimum sample: 58 of 1,567 units for a limit of 78 exceptions.
Sample by stratum:
  2008-07: 3
  2008-08: 20
  2008-09: 22
  2008-10: 13
```

## Replay from the source labels

Follow the [installation instructions](../README.md#install). In an empty directory, use the headerless labels file to build the input and draw a checklist.

```sh
curl -fL https://archive.ics.uci.edu/ml/machine-learning-databases/secom/secom_labels.data -o secom-labels.txt
awk 'BEGIN {print "lot_id,stratum,unit_id"} {split($2,d,"/"); printf "SECOM,%s-%s,row-%04d\n",d[3],d[2],NR}' secom-labels.txt > secom-frame.csv
{ printf 'stratum,population\n'; awk -F, 'NR > 1 {n[$2]++} END {for (m in n) print m "," n[m]}' secom-frame.csv | sort; } > secom-population.csv
lotbound plan secom-population.csv --alpha 0.05 --tolerance-count 78 --design-out design.csv --details
lotbound draw secom-frame.csv design.csv --seed 20261210 --output checklist.csv
```

```text
Minimum sample: 58 of 1,567 units for a limit of 78 exceptions.
Review the planned sample counts in design.csv.
Sample by stratum:
  2008-07: 3
  2008-08: 20
  2008-09: 22
  2008-10: 13
Risk threshold (alpha): 5% (exactly 1/20).
Maximum miss probability at 79 exceptions: about 4.907775% (below alpha).
Checklist ready for lot SECOM: 58 of 1,567 units.
Share checklist.csv with the inspection team.
```

Look up only the drawn rows in the archived labels. A label of `-1` means pass and `1` means fail.

```sh
awk -F, '
NR == FNR {split($0,a," "); status[sprintf("row-%04d",FNR)]=a[1]; next}
FNR == 1 {print "lot_id,unit_id,result"; next}
status[$3] == "-1" || status[$3] == "1" {print $1 "," $3 "," (status[$3] == "-1" ? "ok" : "exception"); next}
{print "Missing or invalid source label for " $3 > "/dev/stderr"; exit 1}
' secom-labels.txt checklist.csv > secom-results.csv
lotbound tally checklist.csv secom-results.csv --design design.csv --output observations.csv --details
lotbound audit observations.csv --design design.csv --alpha 0.05 --tolerance-count 78
```

```text
Exceptions found. Follow your inspection procedure.
Inspection reconciled for lot SECOM: 58 units checked, 2 exceptions.
Inspection counts written to observations.csv.
Results by stratum:
  2008-07: 3 of 63 checked, 0 exceptions
  2008-08: 20 of 555 checked, 1 exception
  2008-09: 22 of 590 checked, 0 exceptions
  2008-10: 13 of 359 checked, 1 exception
Exceptions found. Follow your inspection procedure.
Inspected: 58 of 1,567 units
Recorded exceptions: 2. Review observations.csv with the inspection record.
```

The planning risk is the worst-case chance of missing every failure at the first unacceptable count. This draw found failures. The audit exits with status 1 and gives no upper bound or tolerance decision. The replay cannot identify failure causes or describe units outside the published records.
