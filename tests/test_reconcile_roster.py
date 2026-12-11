import csv
import os
import subprocess
import sys
from pathlib import Path

import pytest

from lotbound.cli import main


ROOT = Path(__file__).resolve().parents[1]
SAMPLE = "GRN,LPN,Order Line,Inspection Item,Serial Number\n"
STATION = SAMPLE.rstrip() + ",Result,Inspection Date\n"


def _inputs(folder, sample, station, *, name="serials.csv"):
    sample_path, station_path = folder / "sample.csv", folder / "station.csv"
    for path, content in ((sample_path, sample), (station_path, station)):
        path.write_text(content, encoding="utf-8-sig")
    output = folder / name
    return ["reconcile-serials", str(sample_path), str(station_path), "--output", str(output)], output


def test_reconcile_serials_preserves_original_keys_and_checks_the_pallet(tmp_path):
    args, output = _inputs(
        tmp_path,
        "\n receipt NO , pallet ID , Order   Line , INSPECTION item , Serial  Number \n"
        "00007,00010,010,Front,0001\n,,,,\n00007,00010,010,Front,0002\n"
        "00007,00010,010,Rear,0001\n00007,00010,020,Front,0002\n00008,00030,010,Height,TÉ-01\n",
        STATION + "00007,00010,010,Front,0001,FAIL,12/10/2026\n"
        "00007,00020,010,Front,0002,PASS,2026-12-10\n"
        "\n00007,00010,010,Rear,0001,pass,2026/12/10\n"
        "00007,00010,020,Front,0003,PASS,2026-12-10\n"
        "00009,00040,010,Height,0004,PASS,2026-12-10\n",
    )
    env = dict(os.environ, LC_ALL="C", PYTHONUTF8="0", PYTHONCOERCECLOCALE="0",
               PYTHONIOENCODING="utf-8:surrogateescape", PYTHONPATH=str(ROOT / "src"))
    result = subprocess.run([sys.executable, "-m", "lotbound", *args], env=env,
                            capture_output=True, encoding="utf-8")
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        "4 of 5 inspections need serial review. 2 matched, 3 not inspected, 3 outside the sample.",
        f"Reconciliation written to {output}.",
    ]
    assert output.read_bytes().startswith(b"\xef\xbb\xbf")
    with output.open(encoding="utf-8-sig", newline="") as stream:
        header, *rows = csv.reader(stream)
    assert header == ["GRN", "LPN", "Order Line", "Inspection Item", "Serial Number", "Status"]
    # Check the pairs by hand. Moving 0002 to another pallet gives two review rows.
    assert rows == [
        ["00007", "00020", "010", "Front", "0002", "Outside sample"],
        ["00007", "00010", "010", "Front", "0002", "Not inspected"],
        ["00007", "00010", "010", "Front", "0001", "Matched"],
        ["00007", "00010", "010", "Rear", "0001", "Matched"],
        ["00007", "00010", "020", "Front", "0003", "Outside sample"],
        ["00007", "00010", "020", "Front", "0002", "Not inspected"],
        ["00008", "00030", "010", "Height", "TÉ-01", "Not inspected"],
        ["00009", "00040", "010", "Height", "0004", "Outside sample"],
    ]


def test_reconcile_serials_writes_one_html_report_for_a_legacy_receipt(tmp_path):
    args, output = _inputs(
        tmp_path, "lot_id,stratum,unit_id\n07,P1,S<&\n", "GRN,LPN,Serial Number,Result\n",
        name="serials.html",
    )
    assert main(args) == 0
    assert sorted(path.name for path in tmp_path.iterdir()) == ["sample.csv", "serials.html", "station.csv"]
    html = output.read_text(encoding="utf-8")
    for value in ("Count unit", "ea", "LotBound version", "sample.csv", "station.csv", "S&lt;&amp;"):
        assert value in html
    assert "1 of 1 inspection needs serial review. 0 matched, 1 not inspected, 0 outside the sample." in html
    assert "Order Line" not in html


@pytest.mark.parametrize(("sample", "station", "location", "fix"), [
    (SAMPLE + "07,P1,010,Front,S1\n07,P2,010,Front,S1\n", STATION,
     "sample.csv: CSV line 3, column 5", "Keep one row per serial and inspection"),
    (SAMPLE, STATION + "07,P1,010,Front,S1,PASS,2026-12-10\n07,P2,010,Front,S1,PASS,2026-12-10\n",
     "station.csv: CSV line 3, column 5", "Keep one row per serial and inspection"),
    (SAMPLE, STATION + "07,P1,010,Front,S1,Open,2026-12-10\n", "station.csv: CSV line 2, column 6",
     "Enter PASS or FAIL"),
    (SAMPLE, STATION + "07,P1,010,Front,S1,FAIL,2026-10-99\n", "station.csv: CSV line 2, column 7",
     "Enter a valid date"),
    ("GRN,LPN,Order Line,Serial Number\n", STATION, "sample.csv: CSV header at line 1, column 'inspection item'",
     "Add Inspection Item"),
    (SAMPLE, STATION, "sample.csv:", "Add at least one frozen serial or supply station results"),
])
def test_reconcile_serials_rejects_invalid_exports(tmp_path, capsys, sample, station, location, fix):
    args, output = _inputs(tmp_path, sample, station)
    with pytest.raises(SystemExit) as error:
        main(args)
    assert error.value.code == 2
    stderr = capsys.readouterr().err
    assert location in stderr and fix in stderr
    assert not output.exists()


def test_reconcile_still_accepts_options_between_pallet_count_inputs(tmp_path, capsys):
    examples = ROOT / "examples"
    output = tmp_path / "counts.csv"
    assert main([
        "reconcile", str(examples / "receiving-export-wms.csv"), "--output", str(output),
        str(examples / "receiving-export-station.csv"), str(examples / "receiving-export-plan.csv"),
    ]) == 0
    assert capsys.readouterr().out.splitlines()[0] == "0 of 7 pallet rows need reconciliation. 1 pending."
    assert output.is_file()
