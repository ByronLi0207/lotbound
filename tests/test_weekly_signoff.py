import csv
import os
import re
import subprocess
import sys
from math import comb
from pathlib import Path

import pytest

from lotbound.cli import main


ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
KEY = ("GRN", "LPN", "Order Line", "Inspection Item")
SERIAL = (*KEY, "Serial Number")
STATION = (*SERIAL, "Result", "Inspection Date", "Pin Height (mm)", "Pull Force (N)")
HEADERS = {
    "records": ("GRN", "Order Line", "SKU", "Inspection Item", "Inspection Date",
                "Measurement Unit", "Exception Limit (ea)"),
    "wms": ("GRN", "LPN", "Order Line", "SKU", "Qty (ea)"),
    "station": STATION,
    "plan": (*KEY, "population", "sample"),
    "frozen": SERIAL,
}


def write_exports(folder, exports):
    for name, rows in exports.items():
        with (folder / f"{name}.csv").open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow([])
            columns = HEADERS[name]
            normalized = columns[:-2] if name == "station" else columns
            measurements = columns[-2:] if name == "station" else ()
            writer.writerow([*(f"  {column.swapcase().replace(' ', '  ')} " for column in normalized), *measurements])
            writer.writerow([""] * len(HEADERS[name]))
            writer.writerows(rows)


def weekly_args(folder, output):
    inputs = [str(folder / f"{name}.csv") for name in ("records", "wms", "station", "plan")]
    return ["weekly-exports", *inputs, "--alpha", "0.05", "--output", str(output)]


def handoff_rows(output):
    assert output.read_bytes().startswith(b"\xef\xbb\xbf")
    with output.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def summary_path(line):
    prefix = "Weekly handoff written to "
    assert line.startswith(prefix) and line.endswith(".")
    return Path(line[len(prefix):-1])


@pytest.mark.parametrize(("source", "header", "alias"), [
    ("wms", "GRN", "Receipt Number"),
    ("wms", "LPN", "Pallet Number"),
    ("wms", "SKU", "Item Number"),
    ("wms", "Qty (ea)", "Quantity (ea)"),
    ("station", "Result", "Inspection Result"),
    ("records", "GRN", "Receipt Number"),
    ("records", "SKU", "Item Number"),
])
def test_weekly_exports_accepts_spreadsheet_header_aliases(tmp_path, source, header, alias):
    exports = {
        "records": (
            ("GRN", "SKU", "Inspection Item", "Inspection Date", "Measurement Unit", "Exception Limit (ea)"),
            ("0007", "00482", "Seal seating", "2026-12-11", "mm", 1),
        ),
        "wms": (("GRN", "LPN", "SKU", "Qty (ea)", "Supplier Lot"), ("0007", "0001", "00482", "2.00", "")),
        "station": (("GRN", "LPN", "Serial Number", "Result"), ("0007", "0001", "B-001", "PASS")),
        "plan": (("GRN", "LPN", "sample"), ("0007", "0001", 1)),
    }
    for name, (columns, row) in exports.items():
        with (tmp_path / f"{name}.csv").open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow([*(alias if name == source and column == header else column for column in columns), ""])
            writer.writerow([*row, ""])

    output = tmp_path / "handoff.csv"
    assert main(weekly_args(tmp_path, output)) == 0
    row, = handoff_rows(output)
    assert (row["Receipt No"], row["Part No"], row["Pallet IDs"]) == ("0007", "00482", "0001")
    assert (row["Lot Size (ea)"], row["Inspected (ea)"], row["Upper Bound (ea)"]) == ("2", "1", "1")


def electronics_week(folder):
    """Synthetic receiving exports for a Friday cutoff."""
    exports = {name: [] for name in HEADERS}
    for index in range(1, 25):
        grn, order, sku, item = f"{48900 + index:08d}", "020", f"{482 + index:05d}", "Connector pin height"
        exports["records"].append((grn, order, sku, item, "12/11/2026", "mm", 12))
        for pallet in range(1, 4):
            lpn = f"{index:03d}{pallet:03d}"
            key = (grn, lpn, order, item)
            sample = 3 if index == 3 else 14
            exports["wms"].append((grn, lpn, order, sku, "60.00"))
            exports["plan"].append((*key, 60, sample))
            for number in range(3, sample + 3):
                serial = f"S26-{index:02d}-{pallet}-{number:03d}"
                exports["frozen"].append((*key, serial))
                if index == 4 or (index == 5 and (pallet != 1 or number > 10)):
                    continue
                if (index, pallet, number) == (6, 2, 16):
                    serial = "S26-06-2-001"
                failed = (index, pallet, number) == (2, 1, 16)
                exports["station"].append((
                    *key, serial, " fail " if failed else "Pass", "2026-12-11",
                    "2.197" if failed else "2.050", "1,250.00" if failed else "90.25",
                ))
    assert [len(rows) for rows in exports.values()] == [24, 72, 899, 72, 975]
    write_exports(folder, exports)


def exact_bound_for_three_equal_pallets(sample):
    # Enumerate all possible splits of exceptions. For each split, the ratio
    # of ways to draw three clean samples to ways to draw any three samples
    # is the zero-finding chance. Compare to 1/20 using exact integers.
    ways = [comb(60 - exceptions, sample) for exceptions in range(61)]
    denominator = comb(60, sample) ** 3
    largest_accepted_total = 0
    for left, left_ways in enumerate(ways):
        for middle, middle_ways in enumerate(ways):
            for right, right_ways in enumerate(ways):
                if 20 * left_ways * middle_ways * right_ways > denominator:
                    largest_accepted_total = max(largest_accepted_total, left + middle + right)
    return largest_accepted_total


def test_weekly_exports_signoff_in_c_locale(tmp_path, monkeypatch):
    electronics_week(tmp_path)
    output = tmp_path / "handoff-caf\u00e9.csv"
    monkeypatch.setenv("PYTHONIOENCODING", "cp1252:strict")
    command = [*weekly_args(tmp_path, output), "--frozen-samples", str(tmp_path / "frozen.csv")]
    env = dict(os.environ, LC_ALL="C", PYTHONUTF8="0", PYTHONCOERCECLOCALE="0",
               PYTHONIOENCODING="utf-8:surrogateescape", PYTHONPATH=str(ROOT / "src"))
    result = subprocess.run([sys.executable, "-m", "lotbound", *command], env=env,
                            capture_output=True, encoding="utf-8")
    assert result.returncode == 0, result.stderr
    conclusion, written = result.stdout.splitlines()
    assert conclusion == "5 of 24 inspections need follow-up. 1 in progress. 1 needs frozen sample review."
    assert summary_path(written) == output
    assert sorted(path.name for path in tmp_path.iterdir()) == [
        "frozen.csv", output.name, "plan.csv", "records.csv", "station.csv", "wms.csv",
    ]

    rows = handoff_rows(output)
    assert len(rows) == 24
    assert all(any(row[column] for row in rows) for column in rows[0])
    by_receipt = {row["Receipt No"]: row for row in rows}
    first, failed, small, pending, in_progress, switched = (
        by_receipt[f"{number:08d}"] for number in range(48901, 48907)
    )
    assert int(first["Upper Bound (ea)"]) == exact_bound_for_three_equal_pallets(14) == 10
    assert int(small["Upper Bound (ea)"]) == exact_bound_for_three_equal_pallets(3) == 50
    assert first["Decision"] == "Supports the exception limit"
    assert small["Decision"] == "Insufficient evidence for the exception limit"
    assert first["Unit Details"] == ""
    assert pending["Decision"] == "Inspection pending"
    assert in_progress["Decision"] == "Inspection in progress"
    for unfinished in (pending, in_progress):
        assert unfinished["Upper Bound (ea)"] == ""
        assert unfinished["Unit Details"] == ""
    assert switched["Decision"] == "Review frozen sample"
    assert (switched["Order Line"], switched["Part No"], switched["Inspection Item"]) == (
        "020", "00488", "Connector pin height",
    )
    assert (switched["Inspected (ea)"], switched["Planned Sample (ea)"], switched["Upper Bound (ea)"]) == (
        "42", "42", "",
    )
    for value in ("006002", "S26-06-2-001", "Outside sample", "S26-06-2-016", "Not inspected"):
        assert value in switched["Unit Details"]
    assert failed["Decision"] == "Follow inspection procedure"
    for value in ("002001", "S26-02-1-016", "Pin Height (mm)", "2.197", "Pull Force (N)", "1,250.00"):
        assert value in failed["Unit Details"]
    assert "S26-02-1-015" not in failed["Unit Details"]


def compact_exports():
    front = ("0007", "0001", "010", "Front")
    front_second_pallet = ("0007", "0002", "010", "Front")
    rear = ("0007", "0001", "010", "Rear")
    front_second_line = ("0007", "0001", "020", "Front")
    return {
        "records": [
            ("0007", "010", "00482", "Front", "2026/12/11", "mm", 12),
            ("0007", "010", "00482", "Rear", "12/11/2026", "mm", 12),
            ("0007", "020", "00482", "Front", "2026-12-11", "mm", 12),
        ],
        "wms": [(*key[:3], "00482", population) for key, population in (
            (front, "1,250"), (front_second_pallet, 20), (front_second_line, 20),
        )],
        "plan": [
            (*front, "1,250", 2), (*front_second_pallet, 20, 2), (*rear, "1,250", 2),
            (*front_second_line, 20, 2), ("0007", "0002", "010", "Rear", 20, 0),
        ],
        "frozen": [
            (*front, "0001"), (*front, "0002"), (*front_second_pallet, "0003"), (*front_second_pallet, "0004"),
            (*rear, "0001"), (*rear, "0002"), (*front_second_line, "0001"), (*front_second_line, "0002"),
        ],
    }


def station_result(key, serial, result="PASS", height="2.050"):
    return (*key, serial, result, "2026-12-11", height, "")


def test_weekly_exports_hold_only_the_mismatched_inspection_with_an_extra_result(tmp_path):
    exports = compact_exports()
    first_pallet, second_pallet, rear, second_line, _ = [row[:4] for row in exports["plan"]]
    exports["station"] = [
        station_result(first_pallet, "0001"), station_result(first_pallet, "0003", "FAIL", "2.197"),
        station_result(first_pallet, "0005"), station_result(second_pallet, "0002"),
        station_result(second_pallet, "0004"), station_result(rear, "0001"), station_result(rear, "0002"),
        station_result(second_line, "0001"), station_result(second_line, "0002"),
    ]
    write_exports(tmp_path, exports)
    output = tmp_path / "signoff.csv"
    assert main([*weekly_args(tmp_path, output), "--frozen-samples", str(tmp_path / "frozen.csv")]) == 0

    rows = {(row["Order Line"], row["Inspection Item"]): row for row in handoff_rows(output)}
    mismatched = rows["010", "Front"]
    assert mismatched["Decision"] == "Review frozen sample (follow inspection procedure)"
    assert mismatched["Lot Size (ea)"] == "1270"
    assert (mismatched["Inspected (ea)"], mismatched["Planned Sample (ea)"], mismatched["Upper Bound (ea)"]) == (
        "5", "4", "",
    )
    details = mismatched["Unit Details"].splitlines()
    for status, pallet, serial in (
        ("Outside sample", "0001", "0003"), ("Outside sample", "0001", "0005"), ("Outside sample", "0002", "0002"),
        ("Not inspected", "0001", "0002"), ("Not inspected", "0002", "0003"), ("FAIL", "0001", "0003"),
    ):
        assert any(status in line and f"LPN {pallet}" in line and f"Serial Number {serial}" in line for line in details)
    assert "Pull Force (N)" not in mismatched["Unit Details"]
    for key in (("010", "Rear"), ("020", "Front")):
        assert rows[key]["Upper Bound (ea)"]
        assert rows[key]["Unit Details"] == ""


def test_weekly_exports_holds_when_roster_itself_differs_from_plan(tmp_path):
    exports = compact_exports()
    exports["frozen"].pop()
    exports["station"] = [station_result(row[:4], row[4]) for row in exports["frozen"]]
    write_exports(tmp_path, exports)
    output = tmp_path / "signoff.csv"
    assert main([*weekly_args(tmp_path, output), "--frozen-samples", str(tmp_path / "frozen.csv")]) == 0
    affected = next(row for row in handoff_rows(output) if row["Order Line"] == "020")
    assert affected["Decision"].startswith("Review frozen sample")
    assert affected["Upper Bound (ea)"] == ""
    assert "Frozen sample count differs from plan" in affected["Unit Details"]


@pytest.mark.parametrize("mismatch", ["outside sample", "unplanned pallet"])
def test_weekly_exports_reviews_real_frozen_differences_before_completion(tmp_path, capsys, mismatch):
    exports = compact_exports()
    pallet = exports["plan"][0][:4]
    if mismatch == "outside sample":
        exports["station"] = [station_result(pallet, "9999")]
        detail = "Outside sample | LPN 0001 | Serial Number 9999"
    else:
        exports["station"] = [station_result(pallet, "0001")]
        exports["frozen"].append((pallet[0], "9999", *pallet[2:], "9999"))
        detail = "Not inspected | LPN 9999 | Serial Number 9999"
    write_exports(tmp_path, exports)
    output = tmp_path / "signoff.csv"
    assert main([*weekly_args(tmp_path, output), "--frozen-samples", str(tmp_path / "frozen.csv")]) == 0

    conclusion = capsys.readouterr().out.splitlines()[0]
    assert conclusion == "3 of 3 inspections need follow-up. 1 in progress. 1 needs frozen sample review."
    affected = next(row for row in handoff_rows(output) if (row["Order Line"], row["Inspection Item"]) == ("010", "Front"))
    assert affected["Decision"] == "Review frozen sample (inspection in progress)"
    assert affected["Upper Bound (ea)"] == ""
    assert detail in affected["Unit Details"]


def test_weekly_exports_reports_duplicate_frozen_serial_cell(tmp_path, capsys):
    exports = compact_exports()
    exports["station"] = []
    exports["frozen"].append((*exports["frozen"][2][:4], exports["frozen"][0][4]))
    write_exports(tmp_path, exports)
    output = tmp_path / "signoff.csv"
    with pytest.raises(SystemExit) as failure:
        main([*weekly_args(tmp_path, output), "--frozen-samples", str(tmp_path / "frozen.csv")])
    assert failure.value.code == 2
    error = capsys.readouterr().err
    assert "frozen.csv: CSV line 12, column 5" in error
    assert "Keep one row per serial and inspection" in error
    assert not output.exists()


@pytest.mark.parametrize("suffix", [".csv", ".html"])
def test_weekly_exports_can_include_failures_without_a_roster(tmp_path, capsys, suffix):
    output = tmp_path / f"failures{suffix}"
    args = ["weekly-exports", *(
        str(EXAMPLES / f"receiving-export-{kind}.csv") for kind in ("records", "wms", "station", "plan")
    ), "--include-failures", "--output", str(output)]
    assert main(args) == 0
    conclusion, written = capsys.readouterr().out.splitlines()
    assert "frozen sample review" not in conclusion
    assert summary_path(written) == output
    assert list(tmp_path.iterdir()) == [output]
    contents = output.read_text(encoding="utf-8-sig")
    for value in ("00047107", "000701", "DEMO-002", "2.197", "Pin Height (mm)", "000702", "DEMO-004", "1.827"):
        assert value in contents
    assert "DEMO-003" not in contents


def test_weekly_exports_html_links_to_matching_inspection_details(tmp_path):
    output = tmp_path / "signoff.html"
    station = tmp_path / "station.csv"
    station.write_text(
        (EXAMPLES / "receiving-export-station.csv").read_text(encoding="utf-8-sig").replace("2.197", "<0.001"),
        encoding="utf-8-sig",
    )
    args = [
        "weekly-exports",
        str(EXAMPLES / "receiving-export-records.csv"), str(EXAMPLES / "receiving-export-wms.csv"),
        str(station), str(EXAMPLES / "receiving-export-plan.csv"),
        "--frozen-samples", str(EXAMPLES / "receiving-export-sample-list.csv"), "--output", str(output),
    ]
    assert main(args) == 0
    report = output.read_text(encoding="utf-8")
    for text in ("Review frozen sample", "Serial differences", "Failed units", "DEMO-009", "DEMO-013",
                 "Outside sample", "Not inspected", "receiving-export-sample-list.csv", "95%"):
        assert text in report
    links = re.findall(r'href="#([^"]+)"', report)
    assert links
    assert all(report.count(f'id="{link}"') == 1 for link in links)
    assert "&lt;0.001" in report and "<0.001" not in report
    assert set(tmp_path.iterdir()) == {station, output}
