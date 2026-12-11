# Plan a spot check for a nutrition catalog import

USDA FoodData Central's April 2021 Foundation Foods archive includes nutrient data for basic foods. Use the 195 `foundation_food` records in `food.csv` and group them by publication date. The ZIP is 1.9 MB. USDA publishes the data under CC0 1.0 and asks users to credit FoodData Central. [Archive](https://fdc.nal.usda.gov/download-datasets/) and [data use terms](https://fdc.nal.usda.gov/api-guide/).

A nutrition data steward moving this catalog to a new database can check imported protein values against the USDA originals. Treat the 195 records in the imported catalog as one lot. Count a record as an exception if the import changes its value, including when a blank becomes zero. Set an example limit of 10 exceptions. If the lot is over that limit, cap the chance of missing them all at 5%.

Follow the [installation instructions](../README.md#install) and run these commands in an empty directory. Plan A assigns 10 checks to each publication group. Plan B uses LotBound's smallest sample for the preset limit.

```sh
curl -fL https://fdc.nal.usda.gov/fdc-datasets/FoodData_Central_foundation_food_csv_2021-04-28.zip -o foundation.zip
unzip foundation.zip food.csv
python3 - <<'PY'
import csv
from collections import Counter
with open("food.csv", encoding="latin-1", newline="") as source:
    batches = Counter(row["publication_date"] for row in csv.DictReader(source)
                      if row["data_type"] == "foundation_food")
with open("population.csv", "w", newline="") as output:
    csv.writer(output, lineterminator="\n").writerows([("stratum", "population"), *sorted(batches.items())])
PY
awk '{print $0 "," (NR == 1 ? "sample" : 10)}' population.csv > equal.csv
lotbound plan population.csv --alpha 0.05 --tolerance-count 10 --design-out planned.csv
lotbound assess equal.csv planned.csv --alpha 0.05 --tolerance-count 10 --details
```

```text
Minimum sample: 47 of 195 units for a limit of 10 exceptions.
Review the planned sample counts in planned.csv.
Plan A
Zero findings would provide insufficient evidence for the exception limit.
Population: 195 | Planned sample: 50 | Tolerance: 10
Review the planned sample counts in equal.csv.
Risk threshold (alpha): 5%.
First unacceptable count: 11.
Maximum miss probability: about 26.050193% (above alpha).
Worst-case placement at this count:
  2019-04-01: 11
  2019-12-16: 0
  2020-04-01: 0
  2020-10-30: 0
  2021-04-28: 0

Plan B
Zero findings would support the exception limit.
Population: 195 | Planned sample: 47 | Tolerance: 10
Review the planned sample counts in planned.csv.
Risk threshold (alpha): 5%.
First unacceptable count: 11.
Maximum miss probability: about 4.66039% (below alpha).
Worst-case placement at this count:
  2019-04-01: 5
  2019-12-16: 3
  2020-04-01: 0
  2020-10-30: 2
  2021-04-28: 1
```

Plan A can miss all 11 exceptions about 26% of the time if they sit in the largest group. Plan B assigns 22, 14, 4, 4 and 3 checks to the groups in date order. Even the hardest placement to detect has a miss chance under 5%.

These commands assess the sample before any records are checked. LotBound cannot tell whether an import changed any values or whether the USDA values themselves are correct.
