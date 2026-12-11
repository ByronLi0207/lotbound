import csv
import json
import os
import subprocess
import sys
from fractions import Fraction
from math import comb
from pathlib import Path

import pytest

from lotbound.cli import main


ADAPTER = Path(__file__).resolve().parents[1] / "examples" / "adapt-receiving.py"
WMS_HEADER = "Receipt No,Part No,Supplier Lot,Pallet ID,Tray,Tray Position,Serial Number,Qty (ea)\n"
CHECKLIST_HEADER = "lot_id,stratum,unit_id\n"


def run_adapter(*args):
    return subprocess.run(
        [sys.executable, str(ADAPTER), *map(str, args)],
        env=dict(os.environ, PYTHONIOENCODING="utf-8"), capture_output=True, encoding="utf-8",
    )


def save_csv(folder, name, content):
    path = folder / name
    path.write_bytes(content.encode("utf-8"))
    return path


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.reader(stream))


def test_receiving_exports_one_frame_unit_per_serial_and_counts_each_pallet(tmp_path):
    wms = save_csv(
        tmp_path, "wms.csv", '\ufeff\r\n SERIAL  NUMBER ,QTY (EA), Receipt No ,Part No,Supplier Lot, Pallet ID,Tray,Tray Position\r\n'
        '0002,1.00,DEMO-01,PCB-01,SUP-1,P-02,TRAY-3,001\r\n\r\n'
        '0001,1,DEMO-01,PCB-01,SUP-1,P-01,TRAY-1,002\r\n'
        '0003,1,DEMO-01,PCB-01,SUP-1,P-02,TRAY-3,003\r\n',
    )
    frame = tmp_path / "frame.csv"
    population = tmp_path / "population.csv"
    for command, target in (("frame", frame), ("population", population)):
        result = run_adapter(command, wms, "--output", target)
        assert result.returncode == 0, result.stderr
        assert "3 units" in result.stdout.splitlines()[0]
        assert str(target) in result.stdout.splitlines()[1]
    assert read_csv(frame) == [
        ["lot_id", "stratum", "unit_id"], ["DEMO-01", "P-02", "0002"],
        ["DEMO-01", "P-01", "0001"], ["DEMO-01", "P-02", "0003"],
    ]
    # A hand count of the three source rows gives one on P-01 and two on P-02.
    assert read_csv(population) == [["stratum", "population"], ["P-01", "1"], ["P-02", "2"]]


def test_receiving_adapter_reports_success_in_legacy_console_encoding(tmp_path):
    receipt = "LOT-\u6771"
    wms = save_csv(tmp_path, "wms.csv", WMS_HEADER + f"{receipt},PCB-01,SUP-1,P-01,TRAY-1,001,0001,1\n")
    frame = tmp_path / "frame.csv"
    result = subprocess.run(
        [sys.executable, str(ADAPTER), "frame", wms.name, "--output", frame.name],
        cwd=tmp_path, env=dict(os.environ, PYTHONIOENCODING="cp1252:strict"),
        capture_output=True, encoding="cp1252",
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [r"Frame ready for receipt LOT-\u6771: 1 units.", "CSV written to frame.csv."]
    assert read_csv(frame) == [["lot_id", "stratum", "unit_id"], [receipt, "P-01", "0001"]]


def test_floor_checklist_preserves_receipt_and_location_in_checklist_order(tmp_path):
    wms = save_csv(
        tmp_path, "wms.csv", WMS_HEADER
        + 'DEMO-01,PCB-01,SUP-1,P-01,Étage A,007,0001,1\n'
        + 'DEMO-01,PCB-01,SUP-2,P-02,TRAY-3,"1,250",0002,1\n'
        + 'DEMO-01,PCB-01,SUP-2,P-02,TRAY-3,002,0003,1\n',
    )
    checklist = save_csv(tmp_path, "checklist.csv", CHECKLIST_HEADER + 'DEMO-01,P-02,0002\nDEMO-01,P-01,0001\n')
    output = tmp_path / "floor.csv"
    result = run_adapter("pick", wms, checklist, "--output", output)
    assert result.returncode == 0, result.stderr
    assert "2 units" in result.stdout.splitlines()[0]
    assert read_csv(output) == [
        ["Receipt No", "Part No", "Supplier Lot", "Pallet ID", "Tray", "Tray Position", "Serial Number"],
        ["DEMO-01", "PCB-01", "SUP-2", "P-02", "TRAY-3", "1,250", "0002"],
        ["DEMO-01", "PCB-01", "SUP-1", "P-01", "Étage A", "007", "0001"],
    ]


def test_station_result_maps_pass_and_fail_without_coercing_serials(tmp_path):
    station = save_csv(
        tmp_path, "station.csv", '\ufeff Receipt No ,Serial Number, rESULT ,Pin Height (mm),Defect Code,Inspection Date\n'
        'DEMO-01,0001, Pass ,2.00,,2026-12-10\n\n'
        'DEMO-01,0002,FAIL,2.18,PIN-HIGH,12/10/2026\n',
    )
    output = tmp_path / "results.csv"
    result = run_adapter("result", station, "--output", output)
    assert result.returncode == 0, result.stderr
    assert "2 results" in result.stdout.splitlines()[0]
    assert read_csv(output) == [
        ["lot_id", "unit_id", "result"], ["DEMO-01", "0001", "ok"], ["DEMO-01", "0002", "exception"],
    ]


@pytest.mark.parametrize(
    ("command", "content", "column", "fix"),
    [
        ("frame", WMS_HEADER + '\nDEMO-01,PCB-01,SUP-1,P-01,TRAY-1,001,0001,"1,250"\n',
         "Qty (ea)", "one unit per row"),
        ("result", "Receipt No,Serial Number,Result\n\nDEMO-01,0001,HOLD\n", "Result", "PASS or FAIL"),
    ],
)
def test_adapter_locates_invalid_fields_without_writing(tmp_path, command, content, column, fix):
    source = save_csv(tmp_path, "export.csv", content)
    output = tmp_path / "output.csv"
    result = run_adapter(command, source, "--output", output)
    assert result.returncode == 2
    assert str(source) in result.stderr and "line 3" in result.stderr
    assert "column" in result.stderr and column.casefold() in result.stderr.casefold() and fix in result.stderr
    assert not output.exists()


def test_floor_checklist_rejects_a_pallet_that_disagrees_with_the_receipt(tmp_path):
    wms = save_csv(tmp_path, "wms.csv", WMS_HEADER + 'DEMO-01,PCB-01,SUP-1,P-02,TRAY-3,002,0001,1\n')
    checklist = save_csv(tmp_path, "checklist.csv", CHECKLIST_HEADER + '\nDEMO-01,P-01,0001\n')
    output = tmp_path / "floor.csv"
    result = run_adapter("pick", wms, checklist, "--output", output)
    assert result.returncode == 2
    assert str(checklist) in result.stderr and "line 3" in result.stderr
    assert "stratum" in result.stderr and "matching receipt" in result.stderr
    assert not output.exists()


def test_station_result_accepts_an_export_without_receipt_number(tmp_path):
    station = save_csv(tmp_path, "station.csv", "Serial Number,Result\n0001,PASS\n")
    output = tmp_path / "results.csv"
    result = run_adapter("result", station, "--output", output)
    assert result.returncode == 0, result.stderr
    assert read_csv(output) == [["unit_id", "result"], ["0001", "ok"]]


def test_synthetic_receiving_example_tallies_the_seeded_draw(tmp_path, capsys):
    wms = ADAPTER.with_name("receiving-wms.csv")
    station = ADAPTER.with_name("receiving-station.csv")
    population, frame, design, checklist, results, counts = (
        str(tmp_path / f"{name}.csv") for name in ("population", "frame", "design", "checklist", "results", "counts")
    )
    for command, source, output in (("population", wms, population), ("frame", wms, frame), ("result", station, results)):
        converted = run_adapter(command, source, "--output", output)
        assert converted.returncode == 0, converted.stderr
    assert main(["plan", population, "--alpha", "0.05", "--tolerance-count", "3", "--design-out", design]) == 0
    assert main(["draw", frame, design, "--seed", "20261210", "--output", checklist]) == 0
    assert main(["tally", checklist, results, "--design", design, "--output", counts]) == 0
    capsys.readouterr()
    assert main(["audit", counts, "--design", design, "--alpha", "0.05", "--tolerance-count", "3", "--json"]) == 0

    # For each split, count pairs of 3-unit samples that avoid the exceptions.
    risks = [
        max(Fraction(comb(7 - a, 3) * comb(5 - (total - a), 3), comb(7, 3) * comb(5, 3))
            for a in range(total + 1))
        for total in (3, 4)
    ]
    assert risks == [Fraction(4, 35), Fraction(8, 175)]
    result = json.loads(capsys.readouterr().out)
    assert result["upper_bound"] == 3 and result["first_excluded"] == 4
    assert [Fraction(result[field]) for field in ("upper_miss_probability", "first_excluded_miss_probability")] == risks
