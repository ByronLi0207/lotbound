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
HEADER = [
    "Receipt No", "Part No", "Inspection Item", "Decision", "Inspected",
    "Exceptions", "Exception Limit (ea)", "Upper Bound (ea)",
]


def read_handoff(path, columns=HEADER):
    raw = path.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    header, *rows = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""))
    assert header == columns
    return rows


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
    rows = read_handoff(output)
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
    rows = read_handoff(output)
    assert rows == [["0007", "00482", "Pin height", "Supports the exception limit", "1250", "0", "3", "0"]]


def test_weekly_applies_the_preset_risk_to_the_bound(tmp_path):
    args, output = make_inputs(
        tmp_path, RECORDS + "01,02,Pin height,2026-12-10,mm,3\n", COUNTS + "01,P1,6,3,0\n01,P2,6,3,0\n",
    )
    assert main([*args, "--alpha", "0.01"]) == 0
    rows = read_handoff(output)
    # At 4 exceptions the worst split (2+2) misses with chance 4/100.
    # At 5 the worst split (2+3) misses with chance 1/100, which is excluded.
    assert rows == [["01", "02", "Pin height", "Insufficient evidence for the exception limit", "6", "0", "3", "4"]]


def test_weekly_keeps_a_bound_column_when_every_bound_is_blank(tmp_path):
    args, output = make_inputs(
        tmp_path,
        RECORDS + "PENDING,SKU-2,Pin height,2026-12-09,mm,3\nHOLD,SKU-1,Pin height,2026-12-10,mm,3\n",
        COUNTS + "PENDING,P1,9,0,0\nHOLD,P1,9,7,4\n",
    )
    assert main(args) == 0
    rows = read_handoff(output)
    assert [(row[0], *row[3:]) for row in rows] == [
        ("HOLD", "Follow inspection procedure", "7", "4", "3", ""),
        ("PENDING", "Inspection pending", "0", "0", "3", ""),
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
    assert "Inspection dates" in report and "2026-12-10" in report
    assert "Inspection records" in report and "records.csv" in report
    assert "Reconciled counts" in report and "counts.csv" in report
    assert "Count unit" in report
    assert "Measurement units" not in report
    assert "Supports the exception limit" in report
    assert "Exception Limit (ea)" in report
    assert "Upper Bound (ea)" in report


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


def test_weekly_date_error_explains_how_to_convert_a_day_first_export(tmp_path, capsys):
    records = RECORDS + "01,02,Seal seating,30/11/2026,mm,1\n02,03,Seal seating,10/12/2026,mm,1\n"
    args, output = make_inputs(tmp_path, records, COUNTS + "01,P1,2,2,0\n02,P2,2,2,0\n")
    with pytest.raises(SystemExit) as exc:
        main(args)
    assert exc.value.code == 2
    error = capsys.readouterr().err
    assert "records.csv: CSV line 2, column 4 ('inspection date')" in error
    assert "'30/11/2026'" in error
    assert "month-first M/D/YYYY" in error
    assert "convert the entire date column to YYYY-MM-DD" in error
    assert not output.exists()

    corrected = records.replace("30/11/2026", "2026-11-30").replace("10/12/2026", "2026-12-10")
    Path(args[1]).write_text(corrected, encoding="utf-8-sig")
    assert main([*args, "--receiving-details"]) == 0
    with output.open(encoding="utf-8-sig", newline="") as handle:
        dates = {row["Receipt No"]: row["Inspection Date"] for row in csv.DictReader(handle)}
    assert dates == {"01": "2026-11-30", "02": "2026-12-10"}


DETAIL_HEADER = [
    "Receipt No", "Part No", "Inspection Item", "Inspection Date", "Decision",
    "Inspected (ea)", "Lot Size (ea)", "Exceptions (ea)", "Exception Limit (ea)", "Upper Bound (ea)",
]
ORDER_RECORDS = RECORDS.replace("GRN,", "GRN,Order Line,")
ORDER_COUNTS = COUNTS.replace("LPN,", "LPN,Order Line,Inspection Item,")
RECONCILED = "GRN,LPN,SKU,Supplier Lot,Lot Size (ea),Planned Sample (ea),Inspected (ea),Exceptions (ea),Reconciliation\n"


def test_weekly_receiving_details_add_date_and_full_lot_size(tmp_path):
    args, output = make_inputs(
        tmp_path, RECORDS + "0007,00482,Pin height,2026/12/10,mm,4\n",
        COUNTS + "0007,A,8,3,0\n0007,B,2,2,0\n",
    )
    assert main([*args, "--receiving-details"]) == 0
    # Size is 8 + 2 and coverage is 3 + 2. The fully checked pallet
    # has no remaining exceptions. For the other pallet, the chance
    # of missing 4 is 4/56 > 5%; the chance of missing 5 is 1/56 < 5%.
    assert read_handoff(output, DETAIL_HEADER) == [
        ["0007", "00482", "Pin height", "2026-12-10", "Supports the exception limit", "5", "10", "0", "4", "4"],
    ]


def test_weekly_reads_day_first_inspection_dates_on_request(tmp_path):
    args, output = make_inputs(
        tmp_path,
        RECORDS + "01,02,Seal seating,30/11/2026,mm,1\n"
        "02,03,Seal seating,10/12/2026,mm,1\n"
        "03,04,Seal seating,2026/12/11,mm,1\n",
        COUNTS + "01,P1,2,2,0\n02,P2,2,2,0\n03,P3,2,2,0\n",
    )
    assert main([*args, "--day-first", "--receiving-details"]) == 0
    rows = read_handoff(output, DETAIL_HEADER)
    assert [(row[0], row[3]) for row in rows] == [
        ("01", "2026-11-30"), ("02", "2026-12-10"), ("03", "2026-12-11"),
    ]


@pytest.mark.parametrize(("date", "normalized"), [
    ("29/2/2024", "2024-02-29"),
    ("9/2/2024", "2024-02-09"),
])
def test_weekly_day_first_accepts_single_utf8_receipt_with_crlf(tmp_path, date, normalized):
    receipt = "R\u00c9-01"
    args, output = make_inputs(
        tmp_path,
        (RECORDS + f"{receipt},00482,Seal seating,{date},mm,1\n").replace("\n", "\r\n"),
        (COUNTS + f'{receipt},P1,"1,250.00","1,250",0\n').replace("\n", "\r\n"),
    )
    assert main([*args, "--day-first", "--receiving-details"]) == 0
    assert read_handoff(output, DETAIL_HEADER) == [
        [receipt, "00482", "Seal seating", normalized, "Supports the exception limit", "1250", "1250", "0", "1", "0"],
    ]


@pytest.mark.parametrize(("date", "population", "error"), [
    ("12/30/2026", "2", "day-first D/M/YYYY"),
    ("29/2/2026", "2", "day-first D/M/YYYY"),
    ("", "2", "missing field"),
    ("1\u0662/02/2026", "2", "day-first D/M/YYYY"),
    ("01/02/2\uff102\uff16", "2", "day-first D/M/YYYY"),
    ("2026/12/ 1", "2", "day-first D/M/YYYY"),
    ("9/2/2026", '"1.250,00"', "Use a point for decimals"),
])
def test_weekly_day_first_rejects_invalid_input_without_writing(tmp_path, capsys, date, population, error):
    args, output = make_inputs(
        tmp_path, RECORDS + f"01,02,Seal seating,{date},mm,1\n",
        COUNTS + f"01,P1,{population},2,0\n",
    )
    with pytest.raises(SystemExit) as exc:
        main([*args, "--day-first", "--receiving-details"])
    assert exc.value.code == 2
    assert error in capsys.readouterr().err
    assert not output.exists()


def test_weekly_joins_order_line_and_inspection_item_without_changing_ids(tmp_path, capsys):
    args, output = make_inputs(
        tmp_path,
        ORDER_RECORDS + "0007,001,00482,Pin height,2026/12/10,mm,0\n"
        "0007,002,00483,Pin height,12/09/2026,mm,1\n"
        "0007,001,00482,Pin width,12/08/2026,mm,0\n",
        ORDER_COUNTS + "0007,0012,001,Pin width,4,0,0\n"
        "0007,0012,002,Pin height,8,3,1\n0007,0012,001,Pin height,5,5,0\n",
    )
    assert main(args) == 0
    assert capsys.readouterr().out.splitlines()[0] == "2 of 3 inspections need follow-up."
    assert read_handoff(output, ["Receipt No", "Order Line", *DETAIL_HEADER[1:]]) == [
        ["0007", "002", "00483", "Pin height", "2026-12-09", "Follow inspection procedure", "3", "8", "1", "1", ""],
        ["0007", "001", "00482", "Pin width", "2026-12-08", "Inspection pending", "0", "4", "0", "0", ""],
        ["0007", "001", "00482", "Pin height", "2026-12-10", "Supports the exception limit", "5", "5", "0", "0", "0"],
    ]


def test_weekly_carries_supplier_lot_and_omits_all_empty_columns(tmp_path):
    args, output = make_inputs(
        tmp_path, RECORDS + "0007,00482,Pin height,12/10/2026,mm,1\n",
        RECONCILED + "0007,A,00482,DEMO-LOT-B,5,2,2,1,Matched\n"
        "0007,B,00482,DEMO-LOT-A,8,2,2,0,Matched\n"
        "0007,C,00482,DEMO-LOT-A,2,0,0,0,Matched\n",
    )
    assert main(args) == 0
    assert read_handoff(output, [*DETAIL_HEADER[:3], "Supplier Lot", *DETAIL_HEADER[3:-1]]) == [
        ["0007", "00482", "Pin height", "DEMO-LOT-B; DEMO-LOT-A", "2026-12-10",
         "Follow inspection procedure", "4", "15", "1", "1"],
    ]


def test_weekly_enriched_html_has_source_metadata_and_an_escaped_supplier_lot(tmp_path):
    args, output = make_inputs(
        tmp_path, RECORDS + "0007,00482,Pin height,12/10/2026,mm,1\n",
        RECONCILED + "0007,A,00482,DEMO-LOT<&>,5,2,0,0,Pending\n",
        suffix=".html",
    )
    assert main([*args, "--alpha", "0.10"]) == 0
    report = output.read_text(encoding="utf-8")
    assert "90%" in report and "Nominal confidence" in report
    assert "records.csv" in report and "counts.csv" in report
    assert "Lot Size (ea)" in report and "Inspection Date" in report
    assert "DEMO-LOT&lt;&amp;&gt;" in report and "Inspection pending" in report
    assert "Upper Bound (ea)" not in report


@pytest.mark.parametrize(("counts", "column", "fix"), [
    (COUNTS, 1, "Add an Order Line column"),
    (ORDER_COUNTS.replace("Inspection Item,", ""), 3, "Add an Inspection Item column"),
    (ORDER_COUNTS + "0007,A,,Pin height,4,0,0\n", 3, "Enter a value"),
    (ORDER_COUNTS + "0007,A,002,Pin height,4,0,0\n", 1, "order line '002', inspection item 'Pin height'"),
])
def test_weekly_rejects_incomplete_or_unmatched_composite_counts(tmp_path, capsys, counts, column, fix):
    args, output = make_inputs(
        tmp_path, ORDER_RECORDS + "0007,001,00482,Pin height,12/10/2026,mm,1\n", counts,
    )
    with pytest.raises(SystemExit) as exc:
        main(args)
    assert exc.value.code == 2
    line = 1 if counts.count("\n") == 1 else 2
    error = capsys.readouterr().err
    assert f"counts.csv: CSV line {line}, column {column} " in error
    assert fix in error
    assert not output.exists()


def test_weekly_rejects_duplicate_composite_record(tmp_path, capsys):
    row = "0007,001,00482,Pin height,12/10/2026,mm,1\n"
    args, output = make_inputs(tmp_path, ORDER_RECORDS + row + row, ORDER_COUNTS)
    with pytest.raises(SystemExit) as exc:
        main(args)
    assert exc.value.code == 2
    error = capsys.readouterr().err
    assert "records.csv: CSV line 3, column 1 " in error
    assert "Duplicate receipt '0007', order line '001', inspection item 'Pin height'" in error
    assert not output.exists()


@pytest.mark.parametrize(("row", "column", "fix"), [
    ("0007,A,00482,DEMO-LOT-A,5,2,1,0,Compared with wrong pallet\n", 9, "Correct the source exports"),
    ("0007,A,00483,DEMO-LOT-A,5,2,2,0,Matched\n", 3, "Check the WMS export and inspection record"),
    ("0007,A,00482,DEMO-LOT-A,5,2,1,0,Matched\n", 7, "Inspected count differs"),
    ("0007,A,00482,DEMO-LOT-A,5,2,1,0,Pending\n", 7, "A pending pallet has inspections"),
    ("0007,A,00482,DEMO-LOT-A,5,2,0,0,Pending\n0007,B,00482,DEMO-LOT-B,5,2,2,0,Matched\n",
     9, "Other pallets in this inspection have results"),
])
def test_weekly_refuses_unreconciled_counts(tmp_path, capsys, row, column, fix):
    args, output = make_inputs(tmp_path, RECORDS + "0007,00482,Pin height,12/10/2026,mm,1\n", RECONCILED + row)
    with pytest.raises(SystemExit) as exc:
        main(args)
    assert exc.value.code == 2
    error = capsys.readouterr().err
    assert f"counts.csv: CSV line 2, column {column} " in error
    assert fix in error
    assert not output.exists()


def test_weekly_exports_hands_off_mixed_inspections_in_c_locale(tmp_path):
    output = tmp_path / "cutoff.csv"
    paths = []
    for kind in ("records", "wms", "station-cutoff", "plan"):
        name = f"receiving-export-{kind}.csv"
        path = tmp_path / name
        path.write_text((EXAMPLES / name).read_text(encoding="utf-8-sig"), encoding="utf-8-sig")
        paths.append(str(path))
    args = ["weekly-exports", *paths, "--alpha", "0.05", "--output", str(output)]
    env = dict(os.environ, LC_ALL="C", PYTHONUTF8="0", PYTHONCOERCECLOCALE="0",
               PYTHONIOENCODING="utf-8:surrogateescape", PYTHONPATH=str(ROOT / "src"))
    result = subprocess.run([sys.executable, "-m", "lotbound", *args], env=env,
                            capture_output=True, encoding="utf-8")
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        "4 of 4 inspections need follow-up. 1 in progress.", f"Weekly handoff written to {output}.",
    ]
    columns = [
        "Receipt No", "Order Line", "Part No", "Inspection Item", "Pallet IDs", "Supplier Lot",
        "Inspection Date", "Decision", "Inspected (ea)", "Planned Sample (ea)", "Lot Size (ea)",
        "Exceptions (ea)", "Exception Limit (ea)", "Upper Bound (ea)",
    ]
    completed, progress, zero, pending = read_handoff(output, columns)
    assert progress == [
        "00047107", "020", "DEMO-CON-B", "Pin height at front", "000703; 000704", "DEMO-LOT-C",
        "2026-12-09", "Inspection in progress", "4", "6", "12", "0", "3", "",
    ]
    assert completed[7:] == ["Follow inspection procedure", "6", "6", "12", "2", "3", ""]
    assert pending[7:] == ["Inspection pending", "0", "12", "1250", "0", "19", ""]
    # One sample per 6-unit pallet. The best placement for 9 exceptions gives
    # 2 x 1 ways to miss out of 36 draws. At 10, only 1 of 36 draws can miss.
    assert zero[7:] == ["Insufficient evidence for the exception limit", "2", "2", "12", "0", "3", "9"]


def _cutoff_inputs(tmp_path, *, station, first_plan="2", suffix=".csv"):
    inputs = {
        "records": RECORDS + "0007,00482,Pin height,12/10/2026,mm,1\n",
        "wms": "GRN,LPN,SKU,Qty (ea)\n0007,0012,00482,4\n0007,0013,00482,5\n",
        "station": "GRN,LPN,Serial Number,Inspection Date,Result\n" + station,
        "plan": f"GRN,LPN,population,sample\n0007,0012,4,{first_plan}\n0007,0013,5,3\n",
    }
    paths = []
    for name, content in inputs.items():
        path = tmp_path / f"{name}.csv"
        path.write_text(content, encoding="utf-8-sig")
        paths.append(str(path))
    output = tmp_path / f"cutoff{suffix}"
    return ["weekly-exports", *paths, "--output", str(output)], output


def test_weekly_exports_keeps_known_failure_when_another_pallet_has_no_results(tmp_path, capsys):
    args, output = _cutoff_inputs(
        tmp_path, station="0007,0012,0005,2026-12-10,PASS\n\n0007,0012,0006,12/10/2026,FAIL\n",
    )
    assert main(args) == 0
    columns = [*DETAIL_HEADER[:3], "Pallet IDs", *DETAIL_HEADER[3:6], "Planned Sample (ea)", *DETAIL_HEADER[6:-1]]
    assert read_handoff(output, columns) == [[
        "0007", "00482", "Pin height", "0012; 0013", "2026-12-10", "Follow inspection procedure",
        "2", "5", "9", "1", "1",
    ]]
    assert capsys.readouterr().out.splitlines()[0] == "1 of 1 receipt needs follow-up."


def test_weekly_exports_html_names_source_files_and_uses_the_preset_risk(tmp_path):
    args, output = _cutoff_inputs(tmp_path, station="", suffix=".html")
    assert main([*args, "--alpha", "0.1"]) == 0
    html = output.read_text(encoding="utf-8")
    for field in ("records.csv", "wms.csv", "station.csv", "plan.csv", "LotBound version", "Count unit", "90%"):
        assert field in html
    assert "Inspection pending" in html and "Planned Sample (ea)" in html
    assert "Upper Bound (ea)" not in html


@pytest.mark.parametrize(("station", "file", "line", "column", "fix"), [
    ("0007,0012,0005,2026-12-10,PASS\n0007,0012,0006,2026-12-10,PASS\n", "station", 2, 2,
     "Found 2 station results, expected 1"),
    ("0007,0014,0005,2026-12-10,PASS\n", "station", 2, 2, "Missing WMS pallet"),
])
def test_weekly_exports_rejects_overfilled_or_unknown_pallet(tmp_path, capsys, station, file, line, column, fix):
    args, output = _cutoff_inputs(tmp_path, station=station, first_plan="1")
    with pytest.raises(SystemExit) as exc:
        main(args)
    assert exc.value.code == 2
    error = capsys.readouterr().err
    assert f"{file}.csv: CSV line {line}, column {column} " in error and fix in error
    assert not output.exists()


def test_weekly_exports_reports_the_wms_cell_for_a_sku_mismatch(tmp_path, capsys):
    args, output = _cutoff_inputs(tmp_path, station="")
    records = Path(args[1])
    records.write_text(RECORDS + "0007,00483,Pin height,12/10/2026,mm,1\n", encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        main(args)
    assert exc.value.code == 2
    error = capsys.readouterr().err
    assert "wms.csv: CSV line 2, column 3 " in error and "Check the WMS export and inspection record" in error
    assert not output.exists()
