import csv
from fractions import Fraction
from pathlib import Path

import pytest

from lotbound import Stratum, worst_case


def reference_rows():
    path = Path(__file__).parent / "fixtures" / "r_boundaries.csv"
    with path.open(newline="", encoding="utf-8") as stream:
        yield from csv.DictReader(stream)


@pytest.mark.parametrize(
    "row", list(reference_rows()), ids=lambda row: f"{row['case']}-{row['total']}"
)
def test_matches_base_r_maximum_over_all_integer_partitions(row):
    sizes = (int(value) for value in row["population"].split(";"))
    draws = (int(value) for value in row["sample"].split(";"))
    strata = tuple(
        Stratum(f"Stratum {index}", size, draw)
        for index, (size, draw) in enumerate(zip(sizes, draws), start=1)
    )
    result = worst_case(strata, int(row["total"]))
    if row["probability"] == "0":
        assert result.probability == Fraction(0)
        return
    assert float(result.probability) == pytest.approx(
        float(row["probability"]), rel=3e-13, abs=0
    )
