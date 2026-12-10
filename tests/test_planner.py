import re
from fractions import Fraction
from itertools import combinations, product
from math import prod

import pytest

from lotbound import Stratum
from lotbound import planner
from lotbound.cli import main


def brute_risk(populations, samples, defects):
    lots = [set(range(size)) for size in populations]
    draws = [list(combinations(lot, size)) for lot, size in zip(lots, samples)]
    total_draws = prod(map(len, draws))
    units = [(index, unit) for index, lot in enumerate(lots) for unit in lot]
    worst = 0
    for placement in combinations(units, defects):
        bad = set(placement)
        misses = prod(
            sum(all((index, unit) not in bad for unit in draw) for draw in options)
            for index, options in enumerate(draws)
        )
        worst = max(worst, misses)
    return Fraction(worst, total_draws)


@pytest.mark.parametrize("populations", [(5,), (2, 3), (1, 5, 5), (2, 3, 3)])
def test_plan_matches_exhaustive_designs_and_defect_placements(tmp_path, capsys, populations):
    source = tmp_path / "populations.csv"
    source.write_text(
        "stratum,population\n"
        + "".join(f"Zone {index},{size}\n" for index, size in enumerate(populations)),
        encoding="utf-8",
    )
    output = tmp_path / "design.csv"
    designs = sorted(product(*(range(size + 1) for size in populations)), key=sum)

    for defects in range(1, sum(populations) + 1):
        frontier = [(sum(design), brute_risk(populations, design, defects)) for design in designs]
        for alpha in (".05", ".2", ".24", ".36", ".8"):
            assert main([
                "plan", str(source), "--tolerance-count", str(defects - 1),
                "--alpha", alpha, "--design-out", str(output), "--details",
            ]) == 0
            stdout = capsys.readouterr().out
            lines = output.read_text(encoding="utf-8").splitlines()
            samples = tuple(int(row.rsplit(",", 1)[1]) for row in lines[1:])
            minimum = next(size for size, risk in frontier if risk <= Fraction(alpha))
            assert sum(samples) == minimum, (populations, defects, alpha, samples)
            assert stdout.startswith(f"Minimum sample: {minimum} of ")
            assert stdout.splitlines()[1:3] == [
                f"Review the planned sample counts in {output}.", "Sample by stratum:",
            ]
            risk = brute_risk(populations, samples, defects)
            assert risk <= Fraction(alpha)
            shown_risk = re.search(r"Maximum miss probability at .*: (?:about )?([0-9.]+)%", stdout)[1]
            assert abs(Fraction(shown_risk) - 100 * risk) <= Fraction(".0000005")
            relation = "equals alpha" if risk == Fraction(alpha) else "below alpha"
            assert f"({relation})." in stdout


def test_plan_handles_full_lot_tolerance(tmp_path, capsys):
    source = tmp_path / "populations.csv"
    source.write_text("stratum,population\nReserve,5\n", encoding="utf-8")
    assert main(["plan", str(source), "--tolerance-count", "5", "--details"]) == 0
    stdout = capsys.readouterr().out
    assert "Minimum sample: 0" in stdout
    assert "No unacceptable total exists" in stdout
    assert "Reserve: 0" in stdout


def test_threshold_reuses_draw_gains_and_breaks_ties_in_input_order(monkeypatch):
    strata = tuple(Stratum(name, 8, 0) for name in ("Receiving", "Reserve", "Returns"))
    calls = []
    gain_parts = planner._gain_parts

    def record_gain(population, sample, threshold):
        calls.append((population, sample))
        return gain_parts(population, sample, threshold)

    monkeypatch.setattr(planner, "_gain_parts", record_gain)
    design = planner._minimum_at_threshold(strata, (0, 0, 0), (1, 1, 1), 2, Fraction(9, 10))

    assert tuple(item.sample for item in design) == (1, 1, 0)
    assert calls == [(8, 0)]


def test_plan_exports_a_reusable_design_and_protects_input(tmp_path, capsys):
    source = tmp_path / "populations.csv"
    original = 'stratum,population\n"Dock, west",8\nReserve,4\n'
    source.write_text(original, encoding="utf-8")
    design = tmp_path / "design.csv"
    args = ["plan", str(source), "--tolerance-count", "3", "--design-out"]
    assert main([*args, str(design)]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "Minimum sample: 6 of 12 units for a limit of 3 exceptions.",
        f"Review the planned sample counts in {design}.",
    ]
    assert design.read_text(encoding="utf-8").startswith('stratum,population,sample\n"Dock, west",8,')
    assert main(["assess", str(design), "--tolerance-count", "3"]) == 0
    assert "Zero findings would support the exception limit." in capsys.readouterr().out
    with pytest.raises(SystemExit) as error:
        main([*args, str(source)])
    assert error.value.code == 2
    captured = capsys.readouterr()
    assert not captured.out
    assert "distinct files" in captured.err
    assert source.read_text(encoding="utf-8") == original
