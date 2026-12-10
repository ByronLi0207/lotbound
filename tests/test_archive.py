import csv
import hashlib
import json
from fractions import Fraction

import pytest

from lotbound.cli import main


def write_csv(path, text):
    path.write_bytes(text.encode("utf-8"))
    return path


def archive_args(folder, date="12/10/2026", receipt="RCV-0007", finding="ok"):
    checklist = write_csv(
        folder / "checklist.csv",
        "lot_id,stratum,unit_id\nRCV-0007,Front,F01\nRCV-0007,Front,F02\n"
        "RCV-0007,Front,F03\nRCV-0007,Front,F04\nRCV-0007,Back,B01\n",
    )
    results = write_csv(
        folder / "results.csv",
        " LOT_ID , UNIT_ID , RESULT \n\nRCV-0007,B01," + finding
        + "\nRCV-0007,F04,OK\nRCV-0007,F02,ok\nRCV-0007,F03,ok\nRCV-0007,F01,ok\n",
    )
    design = write_csv(
        folder / "design.csv", " STRATUM , Population , sample \nFront,5.00,4\n\nBack,5,1\n"
    )
    record = write_csv(
        folder / "record.csv",
        "\ufeff\n receipt  NO , PART NO , Inspection Item , Inspection Date , Measurement Unit \n"
        + receipt + ',000482,"Pin height, row A",' + date + ",mm\n\n",
    )
    return [
        "archive", str(checklist), str(results), "--design", str(design),
        "--inspection-record", str(record), "--seed", "20261210", "--alpha", "0.05",
        "--tolerance-count", "4", "--output-dir", str(folder / "archive"),
    ]


@pytest.mark.parametrize("date", ["12/10/2026", "2026/12/10", "2026-12-10"])
def test_archive_reconciles_and_writes_matching_files(tmp_path, capsys, date):
    assert main(archive_args(tmp_path, date=date)) == 0
    output = capsys.readouterr().out.splitlines()
    assert output[0] == "Zero findings support the exception limit."
    assert output[1] == "Upper bound: 4 (40%) at 95% nominal confidence | Limit: 4"
    assert output[-1].startswith(f"Archive written to {tmp_path / 'archive'}")
    archive = tmp_path / "archive"
    summary = archive / "summary.csv"
    report = archive / "report.html"
    certificate = archive / "certificate.json"
    assert sorted(path.name for path in archive.iterdir()) == [
        "certificate.json", "report.html", "summary.csv",
    ]
    summary_bytes = summary.read_bytes()
    assert summary_bytes.startswith(b"\xef\xbb\xbf") and summary_bytes.count(b"\r\n") == 2
    with summary.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        assert reader.fieldnames == [
            "Decision", "Receipt No", "Part No", "Inspection Item", "Inspection Date",
            "Measurement Unit", "Checklist File", "Checklist SHA-256", "Draw Seed",
            "Design File", "Results File", "Lot Size (units)", "Inspected (units)",
            "Exceptions Found (units)", "Upper Bound (units)", "Exception Limit (units)",
            "Risk Threshold (%)", "Nominal Confidence (%)",
        ]
        row, = reader
    checklist_hash = hashlib.sha256((tmp_path / "checklist.csv").read_bytes()).hexdigest()
    assert row["Receipt No"] == "RCV-0007"
    assert row["Part No"] == "000482"
    assert row["Inspection Item"] == "Pin height, row A"
    assert row["Inspection Date"] == "2026-12-10"
    assert row["Measurement Unit"] == "mm"
    assert row["Checklist File"] == "checklist.csv"
    assert row["Checklist SHA-256"] == checklist_hash
    assert row["Draw Seed"] == "20261210"
    assert row["Design File"] == "design.csv"
    assert row["Results File"] == "results.csv"
    assert row["Lot Size (units)"] == "10"
    assert row["Inspected (units)"] == "5"
    assert row["Exceptions Found (units)"] == "0"
    assert row["Upper Bound (units)"] == row["Exception Limit (units)"] == "4"
    assert row["Risk Threshold (%)"] == "5"
    assert row["Nominal Confidence (%)"] == "95"
    for label in ("Receipt No", "RCV-0007", "000482", "2026-12-10", "checklist.csv", "20261210"):
        assert label in report.read_text(encoding="utf-8")

    data = json.loads(certificate.read_text(encoding="utf-8"))
    assert data["schema_version"] == 3
    assert data["inspection"]["receipt_no"] == row["Receipt No"]
    assert data["inspection"]["checklist_sha256"] == checklist_hash
    # Four exceptions all in Back leave one good Back unit out of five to draw.
    # A miss at five is possible only at the split 1 Front, 4 Back, with a
    # miss chance of 1/5 in each stratum.
    assert sum(data["upper"]["defects"]) == 4
    assert sum(data["first_excluded"]["defects"]) == 5
    for key, expected in (("upper", Fraction(1, 5)), ("first_excluded", Fraction(1, 25))):
        risk = data[key]["probability"]
        assert Fraction(int(risk["numerator_hex"], 16), int(risk["denominator_hex"], 16)) == expected
    assert main(["verify", str(certificate), "--alpha", "0.05", "--tolerance-count", "4"]) == 0
    assert capsys.readouterr().out.startswith("Verified result.")


@pytest.mark.parametrize(("field", "value", "message"), [
    ("date", "02/30/2026", "column 4 ('inspection date')"),
    ("receipt", "ANOTHER-LOT", "column 1 ('receipt no')"),
])
def test_archive_rejects_bad_record_with_location(tmp_path, capsys, field, value, message):
    with pytest.raises(SystemExit) as exc:
        main(archive_args(tmp_path, **{field: value}))
    assert exc.value.code == 2
    stderr = capsys.readouterr().err
    assert "record.csv: CSV line 3" in stderr
    assert message in stderr
    assert not (tmp_path / "archive").exists()


def test_archive_accepts_a_grouped_population_count(tmp_path, capsys):
    args = archive_args(tmp_path)
    write_csv(tmp_path / "design.csv", 'stratum,population,sample\nFront,"1,250",1\n')
    write_csv(tmp_path / "checklist.csv", "lot_id,stratum,unit_id\nRCV-0007,Front,F01\n")
    write_csv(tmp_path / "results.csv", "unit_id,result\nF01,ok\n")
    assert main(args) == 0
    output = capsys.readouterr().out.splitlines()
    assert output[0] == "Zero findings provide insufficient evidence for the exception limit."
    # A single draw misses D defective units with probability (1250-D)/1250.
    assert output[1].startswith("Upper bound: 1,187 ")
    assert output[2] == "Inspected: 1 of 1,250 units"


def test_archive_leaves_existing_destination_and_reports_findings(tmp_path, capsys):
    args = archive_args(tmp_path, finding="exception")
    assert main(args) == 1
    output = capsys.readouterr().out.splitlines()
    assert output[0] == "Exceptions found. Follow your inspection procedure."
    assert "Inspected: 5 of 10 units" in output
    assert "Recorded exceptions: 1." in output[-1]
    archive = tmp_path / "archive"
    assert not archive.exists()

    args = archive_args(tmp_path)
    archive.mkdir()
    original = archive / "summary.csv"
    original.write_bytes(b"original")
    with pytest.raises(SystemExit) as exc:
        main(args)
    assert exc.value.code == 2
    assert "already exists" in capsys.readouterr().err
    assert list(archive.iterdir()) == [original]
    assert original.read_bytes() == b"original"
