import csv
from fractions import Fraction
from pathlib import Path

import pytest

from lotbound import Stratum, audit, worst_case


def reference_rows():
    path = Path(__file__).parent / "fixtures" / "r_boundaries.csv"
    with path.open(newline="", encoding="utf-8") as stream:
        yield from csv.DictReader(stream)


def reference_strata(row):
    sizes = (int(value) for value in row["population"].split(";"))
    draws = (int(value) for value in row["sample"].split(";"))
    return tuple(
        Stratum(f"Stratum {index}", size, draw)
        for index, (size, draw) in enumerate(zip(sizes, draws), start=1)
    )


@pytest.mark.parametrize(
    "row", list(reference_rows()), ids=lambda row: f"{row['case']}-{row['total']}"
)
def test_matches_base_r_maximum_over_all_integer_partitions(row):
    result = worst_case(reference_strata(row), int(row["total"]))
    if row["probability"] == "0":
        assert result.probability == Fraction(0)
        return
    assert float(result.probability) == pytest.approx(
        float(row["probability"]), rel=3e-13, abs=0
    )


@pytest.mark.parametrize(
    "case, upper, first_excluded",
    [
        ("gross_frankel_proportional", 13, 14),
        ("gross_frankel_uneven", 28, 29),
    ],
)
def test_audit_inverts_exact_risk_for_published_plans(case, upper, first_excluded):
    row = next(row for row in reference_rows() if row["case"] == case)
    alpha = Fraction(1, 20)
    result = audit(reference_strata(row), alpha)

    assert result.upper.total == upper
    assert result.first_excluded is not None
    assert result.first_excluded.total == first_excluded
    assert result.upper.probability > alpha >= result.first_excluded.probability
