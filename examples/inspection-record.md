# Example inspection record

This synthetic record accompanies the small LotBound quickstart.

## Before selection

| Field | Entry |
| --- | --- |
| Lot identifier | Demo lot 01 |
| Preset recorded at | 2026-10-20 09:00 UTC |
| Maximum acceptable count | 4 exceptional units in the lot |
| Risk threshold | 0.05, exactly 1/20 |
| Sampling frame | Front contains F01 to F05. Back contains B01 to B05. Every unit appears once. |
| Fixed sample sizes | Draw four from Front and one from Back. [Preset design](design.csv) |
| Draw procedure | Independently shuffle each stratum's five identifiers uniformly. Take the first four from Front and the first one from Back, without replacement. |
| Exception criterion | The unit's label is absent or illegible on inspection. |

## After inspection

| Stratum | Drawn identifiers | Inspected | Exceptions |
| --- | --- | ---: | ---: |
| Front | F04, F01, F05, F02 | 4 | 0 |
| Back | B03 | 1 | 0 |

The results were recorded at 2026-10-20 09:30 UTC. The quickstart uses these counts in the [zero-finding CSV](plan.csv). Keep the preset and observed records with the exported certificate, report, and decision summary.
