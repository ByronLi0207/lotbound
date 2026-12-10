import csv
import io
import os
import subprocess
import sys
from pathlib import Path

import pytest

from lotbound.cli import main


ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
RECORDS = "GRN,SKU,Inspection Item,Inspection Date,Measurement Unit,Exception Limit (ea)\n"
COUNTS = "GRN,LPN,population,sample,exceptions\n"
HEADER = ["Receipt No", "Part No", "Inspection Item", "Decision", "Inspected", "Exceptions", "Exception Limit"]


def read_handoff(path):
    raw = path.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline="")))
    split = rows.index([])
    assert rows[0] == ["Metadata", "Value"]
    return dict(rows[1:split]), rows[split + 1], rows[split + 2:]


def make_inputs(folder, records, counts, suffix=".csv"):
    records_file = folder / "records.csv"
    counts_file = folder / "counts.csv"
    records_file.write_text(records, encoding="utf-8-sig")
    counts_file.write_text(counts, encoding="utf-8-sig")
    output = folder / f"handoff{suffix}"
    return ["weekly", str(records_file), str(counts_file), "--output", str(output)], output


def test_weekly_puts_followups_first_and_keeps_positive_receipt(tmp_path, capsys):
    output = tmp_path / "weekly.csv"
    assert main([
        "weekly", str(EXAMPLES / "receiving-week-records.csv"), str(EXAMPLES / "receiving-week-counts.csv"),
        "--output", str(output),
    ]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "2 of 3 receipts need follow-up.",
        f"Weekly handoff written to {output}.",
    ]
    metadata, header, rows = read_handoff(output)
    assert metadata["Nominal confidence"] == "95%"
    assert metadata["Count unit"] == "ea"
    assert metadata["Measurement units"] == "mm"
    assert metadata["Inspection dates"] == "2026-12-08 to 2026-12-10"
    assert metadata["Inspection records"] == "receiving-week-records.csv"
    assert metadata["Reconciled counts"] == "receiving-week-counts.csv"
    assert metadata["LotBound version"]
    assert header == HEADER + ["Upper Bound"]
    # For two 6-unit pallets with 3 sampled each, the maximum miss chance
    # is 0.10 at 3 exceptions (1+2) and 0.04 at 4 (2+2). For one sampled per
    # pallet it is 2/36 at 9 (4+5) and 1/36 at 10 (5+5).
    assert [(row[0], row[1], *row[3:]) for row in rows] == [
        ("DEMO-RCV-102", "DEMO-CON-02", "Follow inspection procedure", "6", "2", "3", ""),
        ("DEMO-RCV-103", "DEMO-CON-03", "Insufficient evidence for the exception limit", "2", "0", "3", "9"),
        ("DEMO-RCV-101", "DEMO-CON-01", "Supports the exception limit", "6", "0", "3", "3"),
    ]


def test_weekly_accepts_export_format_in_c_locale(tmp_path):
    args, output = make_inputs(
        tmp_path,
        "\n  grn , SKU , Inspection   Item , inspection DATE , Measurement Unit , Exception Limit (EA)\n"
        ",,,,,\n0007,00482,Pin height,12/8/2026,mm,3.00\n",
        ' GRN , LPN , Population , Sample , Exceptions \n\n,,,,\n0007,Pallet A,"1,250.00","1,250",0\n',
    )
    env = dict(os.environ, LC_ALL="C", PYTHONUTF8="0", PYTHONCOERCECLOCALE="0", PYTHONPATH=str(ROOT / "src"))
    result = subprocess.run([sys.executable, "-m", "lotbound", *args], env=env, capture_output=True)
    assert result.returncode == 0, result.stderr
    metadata, header, rows = read_handoff(output)
    assert metadata["Inspection dates"] == "2026-12-08"
    assert header == HEADER + ["Upper Bound"]
    assert rows == [["0007", "00482", "Pin height", "Supports the exception limit", "1250", "0", "3", "0"]]


def test_weekly_applies_the_preset_risk_to_the_bound(tmp_path):
    args, output = make_inputs(
        tmp_path, RECORDS + "01,02,Pin height,2026-12-10,mm,3\n", COUNTS + "01,P1,6,3,0\n01,P2,6,3,0\n",
    )
    assert main([*args, "--alpha", "0.01"]) == 0
    metadata, _, rows = read_handoff(output)
    assert metadata["Nominal confidence"] == "99%"
    # At 4 exceptions the worst split (2+2) misses with chance 4/100.
    # At 5 the worst split (2+3) misses with chance 1/100, which is excluded.
    assert rows == [["01", "02", "Pin height", "Insufficient evidence for the exception limit", "6", "0", "3", "4"]]


def test_weekly_omits_a_bound_column_when_every_bound_is_blank(tmp_path):
    args, output = make_inputs(
        tmp_path,
        RECORDS + "PENDING,SKU-2,Pin height,2026-12-09,mm,3\nHOLD,SKU-1,Pin height,2026-12-10,mm,3\n",
        COUNTS + "PENDING,P1,9,0,0\nHOLD,P1,9,7,4\n",
    )
    assert main(args) == 0
    _, header, rows = read_handoff(output)
    assert header == HEADER
    assert [(row[0], *row[3:]) for row in rows] == [
        ("HOLD", "Follow inspection procedure", "7", "4", "3"),
        ("PENDING", "Inspection pending", "0", "0", "3"),
    ]


def test_weekly_html_is_one_file_and_escapes_inspection_names(tmp_path):
    args, output = make_inputs(
        tmp_path, RECORDS + "01,02,Height <mark>&,2026-12-10,mm,1\n", COUNTS + "01,P1,2,2,0\n",
        suffix=".HTML",
    )
    assert main([*args, "--alpha", "0.10"]) == 0
    assert sorted(path.name for path in tmp_path.iterdir()) == ["counts.csv", "handoff.HTML", "records.csv"]
    report = output.read_text(encoding="utf-8")
    assert "Height &lt;mark&gt;&amp;" in report
    assert "90%" in report and "Nominal confidence" in report
    assert "Supports the exception limit" in report
    assert "Upper Bound" in report


@pytest.mark.parametrize(("record_lines", "count_lines", "file", "line", "column", "fix"), [
    ("R01,P,Height,02/29/2026,mm,1\n", "R01,P1,3,2,0\n", "records.csv", 2, 4, "Enter a valid date"),
    ("R01,P,Height,2026-12-10,mm,7\n", "R01,P1,3,2,0\n", "records.csv", 2, 6, "between zero and"),
    ("R01,P,Height,2026-12-10,mm,1\n", 'R01,P1,"12,50",2,0\n', "counts.csv", 2, 3, "quote a grouped count"),
    ("R01,P,Height,2026-12-10,mm,1\n", "R01,P1,3,2.5,0\n", "counts.csv", 2, 4, "whole count"),
    ("R01,P,Height,2026-12-10,mm,1\n", "R01,P1,3,4,0\n", "counts.csv", 2, 4, "Correct"),
    ("R01,P,Height,2026-12-10,mm,1\n", "R01,P1,3,2,3\n", "counts.csv", 2, 5, "cannot exceed"),
    ("R01,P,Height,2026-12-10,mm,1\n", "R02,P1,3,2,0\n", "counts.csv", 2, 1, "Add the matching"),
    ("R01,P,Height,2026-12-10,mm,1\n", "", "records.csv", 2, 1, "Add the reconciled"),
    ("R01,P,Height,2026-12-10,mm,1\nR01,Q,Height,2026-12-10,mm,1\n", "R01,P1,3,2,0\n",
     "records.csv", 3, 1, "one inspection record per receipt"),
    ("R01,P,Height,2026-12-10,mm,1\n", "R01,P1,3,2,0\nR01,P1,3,1,0\n", "counts.csv", 3, 2, "duplicate"),
])
def test_weekly_reports_csv_location_and_leaves_no_partial_file(
    tmp_path, capsys, record_lines, count_lines, file, line, column, fix,
):
    args, output = make_inputs(tmp_path, RECORDS + record_lines, COUNTS + count_lines)
    with pytest.raises(SystemExit) as exc:
        main(args)
    assert exc.value.code == 2
    error = capsys.readouterr().err
    assert f"{file}: CSV line {line}, column {column} " in error
    assert fix in error
    assert not output.exists()


def test_weekly_keeps_existing_output(tmp_path, capsys):
    args, output = make_inputs(
        tmp_path, RECORDS + "01,02,Height,2026-12-10,mm,1\n", COUNTS + "01,P1,2,2,0\n",
    )
    output.write_text("Keep this\n", encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        main(args)
    assert exc.value.code == 2
    assert "Choose a new --output path" in capsys.readouterr().err
    assert output.read_text(encoding="utf-8") == "Keep this\n"
