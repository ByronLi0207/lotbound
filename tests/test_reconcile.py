import csv
import os
import subprocess
import sys
from pathlib import Path

import pytest

from lotbound.cli import main


ROOT = Path(__file__).resolve().parents[1]
WMS = "GRN,LPN,SKU,Supplier Lot,Qty (ea)\n"
STATION = "GRN,LPN,Serial Number,Inspection Date,Result\n"
PLAN = "GRN,LPN,population,sample\n"


def _inputs(folder, wms, station, plan, *, output_name="counts.csv"):
    paths = [folder / name for name in ("wms.csv", "station.csv", "plan.csv")]
    for path, content in zip(paths, (wms, station, plan)):
        path.write_text(content, encoding="utf-8-sig")
    output = folder / output_name
    return ["reconcile", *map(str, paths), "--output", str(output)], output


def _read_counts(path):
    assert path.read_bytes().startswith(b"\xef\xbb\xbf")
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def test_reconcile_tallies_real_export_shapes_in_c_locale(tmp_path):
    args, output = _inputs(
        tmp_path,
        "\n GRN , lpn , SKU , Supplier   Lot , qty (EA)\n"
        ',,,,\n00007,LP-01,PÍN-07,00021,"1,250.00"\n00007,LP-02,PÍN-07,00021,20\n'
        "00008,LP-03,SKU-08,00022,5\n00009,LP-04,SKU-09,00023,2\n",
        STATION + "00007,LP-01,S-01,2026-12-10,PASS\n00007,LP-01,S-02,12/10/2026,FAIL\n"
        "\n00007,LP-01,S-03,2026/12/10,fAiL\n00009,LP-04,S-04,2026-12-10,PASS\n",
        PLAN + '00007,LP-01,"1,250",3\n00007,LP-02,20,0\n00008,LP-03,5,2\n00009,LP-04,2,1\n',
    )
    env = dict(os.environ, LC_ALL="C", PYTHONUTF8="0", PYTHONCOERCECLOCALE="0",
               PYTHONIOENCODING="utf-8:surrogateescape", PYTHONPATH=str(ROOT / "src"))
    result = subprocess.run([sys.executable, "-m", "lotbound", *args], env=env,
                            capture_output=True, encoding="utf-8")
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines()[0] == "0 of 4 pallet rows need reconciliation. 1 pending."
    counts = _read_counts(output)
    assert list(counts[0]) == [
        "GRN", "LPN", "SKU", "Supplier Lot", "Lot Size (ea)", "Planned Sample (ea)",
        "Inspected (ea)", "Exceptions (ea)", "Reconciliation",
    ]
    assert counts[0]["GRN"] == "00008" and counts[0]["Reconciliation"] == "Pending"
    by_pallet = {row["LPN"]: row for row in counts}
    # LP-01 has one PASS and two FAIL rows; LP-02 has no selected units.
    assert [int(by_pallet[key]["Inspected (ea)"]) for key in ("LP-01", "LP-02")] == [1 + 2, 0]
    assert int(by_pallet["LP-01"]["Exceptions (ea)"]) == 2
    assert sum(int(by_pallet[key]["Lot Size (ea)"]) for key in ("LP-01", "LP-02")) == 1250 + 20
    assert by_pallet["LP-01"]["GRN"] == "00007" and by_pallet["LP-01"]["SKU"] == "PÍN-07"
    assert by_pallet["LP-01"]["Supplier Lot"] == "00021"


def test_reconcile_lists_unmatched_keys_and_deviations_first(tmp_path, capsys):
    args, output = _inputs(
        tmp_path,
        WMS + "00007,P1,A,S-07,8\n00007,P2,A,S-07,10\n00007,P3,A,S-08,9\n00010,P6,D,S-10,2\n",
        STATION + "00007,P1,001,2026-12-10,PASS\n00008,P4,002,2026-12-10,FAIL\n",
        PLAN + "00007,P1,7,2\n00007,P2,10,2\n00009,P5,8,0\n00010,P6,2,0\n",
    )
    assert main(args) == 0
    assert capsys.readouterr().out.splitlines()[0] == "5 of 6 pallet rows need reconciliation."
    rows = _read_counts(output)
    assert [row["LPN"] for row in rows] == ["P1", "P2", "P3", "P5", "P4", "P6"]
    issues = [row["Reconciliation"] for row in rows]
    assert all(str(tmp_path) not in issue for issue in issues)
    assert "plan.csv: CSV line 2, column 3" in issues[0] and "Preset quantity 7 differs from 8" in issues[0]
    assert "station.csv: CSV line 2, column 2" in issues[0] and "Found 1 station result, expected 2" in issues[0]
    assert "Found 0 station results, expected 2" in issues[1]
    assert "wms.csv: CSV line 4, column 2" in issues[2] and "Missing preset pallet" in issues[2]
    assert "plan.csv: CSV line 4, column 2" in issues[3] and "Missing WMS pallet" in issues[3]
    assert rows[3]["Lot Size (ea)"] == "Missing"
    assert "station.csv: CSV line 3, column 2" in issues[4] and "Missing WMS pallet" in issues[4]
    assert "Missing preset pallet" in issues[4] and rows[4]["Exceptions (ea)"] == "1"
    assert issues[5] == "Matched"
    records = tmp_path / "records.csv"
    records.write_text("GRN,SKU,Inspection Item,Inspection Date,Measurement Unit,Exception Limit (ea)\n"
                       "00007,A,Pin height,2026-12-10,mm,3\n", encoding="utf-8")
    handoff = tmp_path / "handoff.csv"
    with pytest.raises(SystemExit) as error:
        main(["weekly", str(records), str(output), "--output", str(handoff)])
    assert error.value.code == 2
    assert "Correct the source exports and reconcile again" in capsys.readouterr().err
    assert not handoff.exists()


def test_reconcile_can_report_orphan_rows_when_wms_export_is_empty(tmp_path):
    args, output = _inputs(tmp_path, WMS, STATION, PLAN + "07,P1,3,1\n")
    assert main(args) == 0
    row, = _read_counts(output)
    assert row["GRN"] == "07" and row["Lot Size (ea)"] == "Missing"
    assert "Missing WMS pallet" in row["Reconciliation"]


def test_reconcile_flags_plan_that_exceeds_stock_even_without_results(tmp_path):
    args, output = _inputs(tmp_path, WMS + "07,P1,A,S1,3\n", STATION, PLAN + "07,P1,3,4\n")
    assert main(args) == 0
    row, = _read_counts(output)
    assert "plan.csv: CSV line 2, column 4" in row["Reconciliation"]
    assert "Planned sample exceeds the pallet quantity 3" in row["Reconciliation"]


def test_reconcile_matches_by_order_line_and_item_and_reuses_physical_stock(tmp_path):
    args, output = _inputs(
        tmp_path,
        "Receipt No,Pallet ID,Order Line,Part No,Lot Size (ea)\n00007,P1,001,A,8\n00007,P2,001,A,7\n00007,P1,002,B,10\n",
        "GRN,LPN,Order Line,Inspection Item,Serial Number,Result\n"
        "00007,P1,001,Height,X1,FAIL\n00007,P1,001,Width,X1,PASS\n00007,P1,002,Height,X1,PASS\n",
        "GRN,LPN,Order Line,Inspection Item,Planned Sample (ea)\n"
        "00007,P1,001,Height,1\n00007,P2,001,Height,0\n00007,P1,001,Width,1\n00007,P1,002,Height,1\n",
    )
    assert main(args) == 0
    rows = _read_counts(output)
    assert len(rows) == 5
    assert rows[0]["LPN"] == "P2" and rows[0]["Inspection Item"] == "Width"
    assert rows[0]["Lot Size (ea)"] == "7" and "Missing preset pallet" in rows[0]["Reconciliation"]
    assert [(row["Order Line"], row["SKU"], row["Inspection Item"], row["Exceptions (ea)"]) for row in rows[1:]] == [
        ("001", "A", "Height", "1"), ("001", "A", "Width", "0"),
        ("001", "A", "Height", "0"), ("002", "B", "Height", "0"),
    ]
    assert all(row["GRN"] == "00007" for row in rows)
    assert "Supplier Lot" not in rows[0]


def test_reconcile_keeps_an_explicit_wms_item_and_reports_an_unplanned_line(tmp_path):
    args, output = _inputs(
        tmp_path,
        "GRN,LPN,Order Line,Inspection Item,SKU,Qty (ea)\n"
        "00007,P1,001,Height,A,8\n00007,P2,001,Width,A,7\n00007,P1,002,Height,B,10\n",
        "GRN,LPN,Order Line,Inspection Item,Serial Number,Result\n",
        "GRN,LPN,Order Line,Inspection Item,sample\n00007,P1,001,Height,1\n00007,P2,001,Width,1\n",
    )
    assert main(args) == 0
    first, *pending = _read_counts(output)
    assert first["Order Line"] == "002" and "Missing preset pallet" in first["Reconciliation"]
    assert [row["Reconciliation"] for row in pending] == ["Pending", "Pending"]


def test_reconcile_html_reports_sources_and_escapes_values(tmp_path):
    args, output = _inputs(
        tmp_path, WMS + "07,P1,A<&,,8\n", STATION, PLAN + "07,P1,8,0\n", output_name="counts.html",
    )
    assert main(args) == 0
    assert sorted(path.name for path in tmp_path.iterdir()) == ["counts.html", "plan.csv", "station.csv", "wms.csv"]
    html = output.read_text(encoding="utf-8")
    assert "A&lt;&amp;" in html and "Supplier Lot" not in html
    for label in ("wms.csv", "station.csv", "plan.csv", "LotBound version", "Count unit", "Matched"):
        assert label in html


def test_reconcile_reports_all_missing_headers_and_accepted_names(tmp_path, capsys):
    args, output = _inputs(tmp_path, "\nShipment,Handling Unit,SKU,On Hand\n07,P1,A,3\n", STATION, PLAN)

    with pytest.raises(SystemExit) as error:
        main(args)

    message = capsys.readouterr().err
    assert error.value.code == 2
    assert "wms.csv: CSV header at line 2" in message
    assert "Rename or add" in message
    for name in ("grn", "receipt no", "lpn", "pallet id", "qty (ea)", "population", "lot size (ea)"):
        assert repr(name) in message
    assert "'sku'" not in message
    assert not output.exists()


@pytest.mark.parametrize(("wms", "station", "plan", "location", "fix"), [
    (WMS + "07,P1,A,S1,3\n07,P1,A,S1,3\n", STATION, PLAN, "wms.csv: CSV line 3, column 2", "one row per pallet key"),
    (WMS + "07,P1,A,S1,3\n", STATION, PLAN + "07,P1,3,0\n07,P1,3,1\n",
     "plan.csv: CSV line 3, column 2", "one row per pallet key"),
    (WMS + "07,P1,A,S1,3\n", STATION + "07,P1,S01,12/10/2026,PASS\n07,P2,S01,12/10/2026,FAIL\n", PLAN,
     "station.csv: CSV line 3, column 3", "one result per serial and inspection"),
    (WMS + "07,P1,A,S1,3\n", STATION + "07,P1,S01,12/10/2026,Unknown\n", PLAN,
     "station.csv: CSV line 2, column 5", "Enter PASS or FAIL"),
    (WMS + "07,P1,A,S1,3\n", STATION + "07,P1,S01,02/29/2026,PASS\n", PLAN,
     "station.csv: CSV line 2, column 4", "Enter a valid date"),
    (WMS + '07,P1,A,S1,"1,25"\n', STATION, PLAN, "wms.csv: CSV line 2, column 5", "quote a grouped count"),
    (WMS + "07,P1,A,S1,0\n", STATION, PLAN, "wms.csv: CSV line 2, column 5", "above zero"),
    (WMS + "07,P1,A,S1,3\n", STATION, PLAN + "07,P1,3,0.5\n", "plan.csv: CSV line 2, column 4", "whole count"),
    ("GRN,LPN,Order Line,SKU,Qty (ea)\n07,P1,001,A,3\n", "GRN,LPN,Order Line,Serial Number,Result\n",
     "GRN,LPN,Order Line,Inspection Item,sample\n07,P1,001,Height,1\n",
     "station.csv: CSV header at line 1, column 'inspection item'", "Add Inspection Item"),
    (WMS + "07,P1,A,S1,3\n",
     "GRN,LPN,Inspection Item,Serial Number,Result\n07,P1,Height,S01,PASS\n07,P1,Width,S02,PASS\n",
     PLAN + "07,P1,3,2\n", "wms.csv: CSV header at line 1, column 'order line'", "Add Order Line"),
])
def test_reconcile_reports_input_location_without_writing_partial_csv(tmp_path, capsys, wms, station, plan, location, fix):
    args, output = _inputs(tmp_path, wms, station, plan)
    with pytest.raises(SystemExit) as error:
        main(args)
    assert error.value.code == 2
    message = capsys.readouterr().err
    assert location in message and fix in message
    assert not output.exists()
