import csv
import json
from collections import Counter
from fractions import Fraction
from itertools import combinations, product

import pytest

from lotbound.cli import main


def write_csv(folder, name, content):
    path = folder / name
    path.write_bytes(content.encode("utf-8"))
    return path


def csv_records(path):
    with path.open(encoding="utf-8", newline="") as source:
        reader = csv.DictReader(source)
        return reader.fieldnames, list(reader)


def draw(frame, design, output, seed=54, *options):
    return main(["draw", str(frame), str(design), "--seed", str(seed), "--output", str(output), *options])


def tally(checklist, results, design, output, *options):
    return main(["tally", str(checklist), str(results), "--design", str(design), "--output", str(output), *options])


def test_plan_from_frame_uses_one_unit_per_row_and_feeds_draw(tmp_path):
    frame = write_csv(
        tmp_path, "migration-frame.csv", "lot_id,stratum,unit_id,population,Collection\n"
        + "".join(f"DIG-W50,{group},{group[0]}-{number},99,Legacy collection\n"
                  for group in ("Maps", "Posters") for number in range(1, 5)),
    )
    design = tmp_path / "design.csv"
    checklist = tmp_path / "checklist.csv"
    assert main([
        "plan", str(frame), "--from-frame", "--tolerance-count", "3", "--design-out", str(design),
    ]) == 0
    assert design.read_text(encoding="utf-8").splitlines() == [
        "stratum,population,sample", "Maps,4,2", "Posters,4,2",
    ]
    assert draw(frame, design, checklist) == 0
    assert Counter(row["stratum"] for row in csv_records(checklist)[1]) == {"Maps": 2, "Posters": 2}


@pytest.mark.parametrize("has_standard_stratum", [False, True])
def test_plan_and_draw_use_mapped_bindery_frame_columns(tmp_path, has_standard_stratum):
    header = ["Job Number", "Production Line", "Bundle Barcode", "Staging Bay"]
    if has_standard_stratum:
        header.append("stratum")
    frame = tmp_path / "bindery-export.csv"
    staging = {}
    with frame.open("w", encoding="utf-8", newline="") as destination:
        writer = csv.writer(destination)
        writer.writerow(header)
        for index, line in enumerate(("Saddle",) * 4 + ("Perfect",) * 4, 1):
            barcode = f"{index:05}"
            bay = f" Bay {index}, west "
            staging[barcode] = (line, bay)
            row = ["JOB-51", "Legacy line" if has_standard_stratum else line, barcode, bay]
            if has_standard_stratum:
                row.append(line)
            writer.writerow(row)

    design = tmp_path / "design.csv"
    checklist = tmp_path / "checklist.csv"
    mapping = ("--frame-columns", "lot_id=Job Number,stratum=Production Line,unit_id=Bundle Barcode")
    assert main([
        "plan", str(frame), "--from-frame", *mapping, "--tolerance-count", "3", "--design-out", str(design),
    ]) == 0
    assert {tuple(row.values()) for row in csv_records(design)[1]} == {
        ("Saddle", "4", "2"), ("Perfect", "4", "2"),
    }

    assert draw(frame, design, checklist, 54, *mapping, "--keep-column", "Staging Bay") == 0
    output_header, rows = csv_records(checklist)
    assert output_header == ["lot_id", "stratum", "unit_id", "Staging Bay"]
    assert Counter(row["stratum"] for row in rows) == {"Saddle": 2, "Perfect": 2}
    assert {row["lot_id"] for row in rows} == {"JOB-51"}
    assert all((row["stratum"], row["Staging Bay"]) == staging[row["unit_id"]] for row in rows)


def test_mapped_frame_preserves_one_bom_crlf_record_and_barcode_text(tmp_path):
    frame = write_csv(
        tmp_path, "frame.csv", '\ufeffJob Number,"Line, cell",Bundle Barcode,Staging Bay\r\n'
        'JOB-51,Finishing \u2014 Cell,"001.234,00",Rack 3\r\n',
    )
    design = tmp_path / "design.csv"
    checklist = tmp_path / "checklist.csv"
    mapping = ("--frame-columns", 'lot_id=Job Number,"stratum=Line, cell",unit_id=Bundle Barcode')
    assert main([
        "plan", str(frame), "--from-frame", *mapping, "--tolerance-count", "0", "--design-out", str(design),
    ]) == 0
    assert csv_records(design)[1] == [{"stratum": "Finishing \u2014 Cell", "population": "1", "sample": "1"}]
    assert draw(frame, design, checklist, 54, *mapping, "--keep-column", "Staging Bay") == 0
    assert csv_records(checklist)[1] == [{
        "lot_id": "JOB-51", "stratum": "Finishing \u2014 Cell", "unit_id": "001.234,00", "Staging Bay": "Rack 3",
    }]


@pytest.mark.parametrize(("content", "mapping", "message"), [
    (
        "lot_id,Production Line,unit_id,Bundle Barcode\nJOB-51,Saddle,,00008\n",
        "stratum=Production Line,unit_id=Bundle Barcode",
        "column 3 ('unit_id'): missing field",
    ),
    (
        "Job Number,Production Line,Bundle Barcode\nJOB-51,Saddle,00008\n",
        "lot_id=Job Number,stratum=Production Line,unit_id=Job Number",
        "already used for 'lot_id'",
    ),
    (
        "lot_id,Production Line,Bundle Barcode\nJOB-51,Saddle,00008\n",
        "stratum=Production Line,unit_id=lot_id",
        "already used for 'lot_id'",
    ),
    (
        "lot_id,Production Line,Bundle Barcode\nJOB-51,Saddle,00008\n",
        "stratum=Production Line,unit_id=Missing Barcode",
        "mapped header 'Missing Barcode' for 'unit_id' was not found",
    ),
])
def test_frame_mapping_rejects_unusable_sources_without_output(tmp_path, capsys, content, mapping, message):
    frame = write_csv(tmp_path, "frame.csv", content)
    design = write_csv(tmp_path, "design.csv", "stratum,population,sample\nSaddle,1,1\n")
    options = ("--frame-columns", mapping)
    planned = tmp_path / "planned.csv"
    checklist = tmp_path / "checklist.csv"
    with pytest.raises(SystemExit) as error:
        main(["plan", str(frame), "--from-frame", *options, "--tolerance-count", "0", "--design-out", str(planned)])
    assert error.value.code == 2
    assert message in capsys.readouterr().err
    with pytest.raises(SystemExit) as error:
        draw(frame, design, checklist, 54, *options)
    assert error.value.code == 2
    assert message in capsys.readouterr().err
    assert not planned.exists() and not checklist.exists()


@pytest.mark.parametrize(("keeper", "expected"), [
    ("Bundle Barcode", "00008"),
    ("Staging Bay", "Rack 2\rShelf 1"),
])
def test_draw_preserves_requested_frame_columns_with_mapping(tmp_path, keeper, expected):
    frame = write_csv(
        tmp_path, "frame.csv", 'lot_id,stratum,Bundle Barcode,Staging Bay\r\n'
        'JOB-51,Saddle,00008,"Rack 2\rShelf 1"\r\n',
    )
    design = write_csv(tmp_path, "design.csv", "stratum,population,sample\nSaddle,1,1\n")
    checklist = tmp_path / "checklist.csv"
    assert draw(frame, design, checklist, 54, "--frame-columns", "unit_id=Bundle Barcode",
                "--keep-column", keeper) == 0
    assert csv_records(checklist) == (["lot_id", "stratum", "unit_id", keeper], [{
        "lot_id": "JOB-51", "stratum": "Saddle", "unit_id": "00008", keeper: expected,
    }])


def test_draw_keeps_requested_columns_with_the_correct_units_and_tallies(tmp_path):
    frame = write_csv(
        tmp_path, "migration-frame.csv",
        'lot_id,stratum,unit_id,source_path,destination_path,media_type\n'
        'DIG-W50,Maps,M-1," capture/map, master.tif ",repository/m-1.tif,image/tiff\n'
        'DIG-W50,Maps,M-2,capture/map-2.tif,,image/tiff\n'
        'DIG-W50,Maps,M-3,capture/map-3.tif,repository/m-3.tif,image/tiff\n',
    )
    design = write_csv(tmp_path, "design.csv", "stratum,population,sample\nMaps,3,2\n")
    plain, enriched = (tmp_path / f"{name}.csv" for name in ("checklist", "checklist-with-paths"))
    assert draw(frame, design, plain) == 0
    assert draw(frame, design, enriched, 54, "--keep-column", "destination_path",
                "--keep-column", "source_path") == 0
    plain_header, plain_rows = csv_records(plain)
    header, rows = csv_records(enriched)
    assert header == [*plain_header, "destination_path", "source_path"]
    assert [{name: row[name] for name in plain_header} for row in rows] == plain_rows
    assert {row["unit_id"]: (row["source_path"], row["destination_path"]) for row in rows} == {
        "M-1": (" capture/map, master.tif ", "repository/m-1.tif"),
        "M-2": ("capture/map-2.tif", ""),
    }
    results = write_csv(tmp_path, "results.csv", "unit_id,result\nM-1,ok\nM-2,exception\n")
    observations = tmp_path / "observations.csv"
    assert tally(enriched, results, design, observations) == 0
    assert observations.read_text(encoding="utf-8").splitlines() == [
        "stratum,population,sample,exceptions", "Maps,3,2,1",
    ]


def test_tally_can_carry_checklist_lot_into_the_audit_report(tmp_path):
    design = write_csv(tmp_path, "design.csv", "stratum,population,sample\nEnsemble,4,3\nPrincipals,3,2\n")
    checklist = write_csv(
        tmp_path, "checklist.csv",
        "lot_id,stratum,unit_id\nTOUR-W52,Ensemble,00001\nTOUR-W52,Ensemble,00002\n"
        "TOUR-W52,Ensemble,00003\nTOUR-W52,Principals,00004\nTOUR-W52,Principals,00005\n",
    )
    results = write_csv(
        tmp_path, "results.csv", "unit_id,result\n00005,ok\n00004,ok\n00003,ok\n00002,ok\n00001,ok\n",
    )
    plain = tmp_path / "plain.csv"
    observations = tmp_path / "observations.csv"
    assert tally(checklist, results, design, plain) == 0
    assert tally(checklist, results, design, observations, "--include-lot-id") == 0
    header, rows = csv_records(observations)
    assert header == ["lot_id", "stratum", "population", "sample", "exceptions"]
    assert [row.pop("lot_id") for row in rows] == ["TOUR-W52", "TOUR-W52"]
    assert rows == csv_records(plain)[1]
    report = tmp_path / "report.html"
    assert main(["audit", str(observations), "--design", str(design), "--report", str(report)]) == 0
    assert "<p>Lot ID: <bdi>TOUR-W52</bdi></p>" in report.read_text(encoding="utf-8")


def test_tally_writes_one_bom_crlf_checklist_lot_as_text(tmp_path):
    lot = "Costume rail — <cases>& 001.234,00"
    checklist = write_csv(
        tmp_path, "checklist.csv",
        f'\ufefflot_id,stratum,unit_id,Count Session\r\n"{lot}",Ensemble,"000.002,00",WRONG-BATCH\r\n',
    )
    results = write_csv(tmp_path, "results.csv", '\ufeffunit_id,result\r\n"000.002,00",OK\r\n')
    design = write_csv(tmp_path, "design.csv", "\ufeffstratum,population,sample\r\nEnsemble,1,1\r\n")
    observations = tmp_path / "observations.csv"
    assert tally(checklist, results, design, observations, "--include-lot-id") == 0
    assert csv_records(observations) == (["lot_id", "stratum", "population", "sample", "exceptions"], [{
        "lot_id": lot, "stratum": "Ensemble", "population": "1", "sample": "1", "exceptions": "0",
    }])
    report = tmp_path / "report.html"
    assert main(["audit", str(observations), "--design", str(design), "--report", str(report)]) == 0
    assert "<bdi>Costume rail — &lt;cases&gt;&amp; 001.234,00</bdi>" in report.read_text(encoding="utf-8")


def test_tally_requires_a_selected_unit_to_include_its_lot(tmp_path, capsys):
    design = write_csv(tmp_path, "design.csv", "stratum,population,sample\r\nEnsemble,1,0\r\n")
    checklist = write_csv(tmp_path, "checklist.csv", "\ufefflot_id,stratum,unit_id\r\n")
    results = write_csv(tmp_path, "results.csv", "\ufeffunit_id,result\r\n")
    plain = tmp_path / "plain.csv"
    observations = tmp_path / "observations.csv"
    assert tally(checklist, results, design, plain) == 0
    assert csv_records(plain)[1] == [{"stratum": "Ensemble", "population": "1", "sample": "0", "exceptions": "0"}]
    with pytest.raises(SystemExit) as error:
        tally(checklist, results, design, observations, "--include-lot-id")
    assert error.value.code == 2
    assert "Use a checklist with at least one selected unit to include its lot ID." in capsys.readouterr().err
    assert not observations.exists()


def test_tally_cannot_fill_a_blank_checklist_lot_from_another_header(tmp_path, capsys):
    checklist = write_csv(
        tmp_path, "checklist.csv", "\ufefflot_id,stratum,unit_id,Count Session\r\n,Ensemble,00001,TOUR-W52\r\n",
    )
    results = write_csv(tmp_path, "results.csv", "lot_id,unit_id,result\r\nTOUR-W52,00001,ok\r\n")
    design = write_csv(tmp_path, "design.csv", "stratum,population,sample\r\nEnsemble,1,1\r\n")
    observations = tmp_path / "observations.csv"
    with pytest.raises(SystemExit) as error:
        tally(checklist, results, design, observations, "--include-lot-id")
    assert error.value.code == 2
    assert "CSV line 2, column 1 ('lot_id'): missing field" in capsys.readouterr().err
    assert not observations.exists()


def test_planned_sample_reconciles_and_audit_agrees_with_exhaustive_bound(tmp_path, capsys):
    populations = write_csv(tmp_path, "population.csv", "stratum,population\nReceiving,4\nReturns,4\n")
    units = {
        "Receiving": tuple(f"R-{number:03}" for number in range(1, 5)),
        "Returns": tuple(f"Q-{number:03}" for number in range(1, 5)),
    }
    frame = write_csv(
        tmp_path, "frame.csv", "lot_id,stratum,unit_id\n"
        + "".join(f"LOT-2609,{stratum},{unit}\n" for stratum, ids in units.items() for unit in ids),
    )
    design = tmp_path / "design.csv"
    checklist = tmp_path / "checklist.csv"
    observations = tmp_path / "observations.csv"
    assert main(["plan", str(populations), "--tolerance-count", "3", "--design-out", str(design)]) == 0
    capsys.readouterr()

    assert draw(frame, design, checklist, 73) == 0
    assert "4" in capsys.readouterr().out.splitlines()[0]
    header, selected = csv_records(checklist)
    assert header == ["lot_id", "stratum", "unit_id"]
    assert {row["lot_id"] for row in selected} == {"LOT-2609"}
    assert len({row["unit_id"] for row in selected}) == len(selected) == 4
    assert all(row["unit_id"] in units[row["stratum"]] for row in selected)
    assert Counter(row["stratum"] for row in selected) == {"Receiving": 2, "Returns": 2}
    # Seed 73 gives 53-bit integers with remainders 2, 1, 0, 2 modulo
    # 4, 3, 4, 3. By hand, the swaps select original positions 3, 1 and 1, 4.
    assert [row["unit_id"] for row in selected] == ["R-003", "R-001", "Q-001", "Q-004"]

    results = write_csv(
        tmp_path, "results.csv", "unit_id,result\n"
        + "".join(f"{row['unit_id']},ok\n" for row in reversed(selected)),
    )
    assert tally(checklist, results, design, observations) == 0
    assert "4" in capsys.readouterr().out.splitlines()[0]
    header, rows = csv_records(observations)
    assert header == ["stratum", "population", "sample", "exceptions"]
    assert {row["stratum"]: (row["population"], row["sample"], row["exceptions"]) for row in rows} == {
        "Receiving": ("4", "2", "0"), "Returns": ("4", "2", "0"),
    }

    all_units = units["Receiving"] + units["Returns"]
    possible_samples = [
        set(first + second)
        for first, second in product(combinations(units["Receiving"], 2), combinations(units["Returns"], 2))
    ]
    miss_risks = {}
    for total in range(len(all_units) + 1):
        most_misses = max(
            sum(sample.isdisjoint(defects) for sample in possible_samples)
            for defects in combinations(all_units, total)
        )
        miss_risks[total] = Fraction(most_misses, len(possible_samples))
    expected_bound = max(total for total, risk in miss_risks.items() if risk > Fraction(1, 20))
    assert expected_bound == 3
    assert (miss_risks[3], miss_risks[4]) == (Fraction(1, 12), Fraction(1, 36))

    assert main([
        "audit", str(observations), "--design", str(design), "--tolerance-count", "3", "--json",
    ]) == 0
    audit = json.loads(capsys.readouterr().out)
    assert audit["upper_bound"] == expected_bound
    assert Fraction(audit["upper_miss_probability"]) == miss_risks[expected_bound]
    assert audit["first_excluded"] == expected_bound + 1
    assert Fraction(audit["first_excluded_miss_probability"]) == miss_risks[expected_bound + 1]
    assert audit["tolerance_met"] is True


def test_dirty_csv_exports_preserve_ids_and_roll_up_findings(tmp_path, capsys):
    design = write_csv(
        tmp_path, "design.csv",
        '\ufeff\r\n STRATUM , POpuLation , SAMPLE ,Comment\r\n'
        '"Bulk, aisle 4","1,250","1,000",Main pallet rack\r\n\r\n'
        'Réception,2,2,Inbound bench\r\nHold,1,0,Quarantine shelf\r\n',
    )
    frame = write_csv(
        tmp_path, "frame.csv",
        '\ufeff\r\n Unit_ID , STRATUM , LoT_ID , Notes\r\n'
        + "".join(f' BX-{number:05} ,"Bulk, aisle 4", L-042 ,{"Long export note " * 8}\r\n'
                  for number in range(1250))
        + '\r\n0002,Réception,L-042,Inbound bench\r\n"1,250",Réception,L-042,Inbound bench\r\n'
        'H-003,Hold,L-042,Quarantine shelf\r\n',
    )
    checklist = tmp_path / "checklist.csv"
    assert frame.stat().st_size > 128 * 1024
    assert draw(frame, design, checklist, 54, "--details") == 0
    summary = capsys.readouterr().out
    assert "1,002" in summary.splitlines()[0]
    assert "54" in summary and "Mersenne Twister" in summary
    _, selected = csv_records(checklist)
    assert {row["unit_id"] for row in selected if row["stratum"] == "Réception"} == {"0002", "1,250"}
    assert Counter(row["stratum"] for row in selected) == {"Bulk, aisle 4": 1000, "Réception": 2}

    with checklist.open("w", encoding="utf-8-sig", newline="") as destination:
        writer = csv.writer(destination)
        writer.writerow([" STRATUM ", "UNIT_ID ", " LoT_ID ", "Shift"])
        writer.writerow([])
        for row in selected:
            writer.writerow([row["stratum"], row["unit_id"], row["lot_id"], "Second"])
    results = tmp_path / "results.csv"
    with results.open("w", encoding="utf-8-sig", newline="") as destination:
        writer = csv.writer(destination)
        writer.writerow([" RESULT ", " UNIT_ID ", "Inspector note", " LoT_ID "])
        writer.writerow([])
        for row in reversed(selected):
            unit = row["unit_id"]
            result = " EXCEPTION " if unit == "0002" else " OK "
            writer.writerow([result, " " + unit + " ", "Visual inspection", " L-042 "])
    observations = tmp_path / "observations.csv"
    assert tally(checklist, results, design, observations, "--details") == 0
    assert "procedure" in capsys.readouterr().out.splitlines()[0].lower()
    _, totals = csv_records(observations)
    assert {row["stratum"]: (row["population"], row["sample"], row["exceptions"]) for row in totals} == {
        "Bulk, aisle 4": ("1250", "1000", "0"),
        "Réception": ("2", "2", "1"),
        "Hold": ("1", "0", "0"),
    }
    assert main(["audit", str(observations), "--design", str(design)]) == 1
    assert capsys.readouterr().out.startswith("Exceptions found.")


def test_tally_reads_mapped_library_tag_results(tmp_path):
    design = write_csv(tmp_path, "design.csv", "stratum,population,sample\nEast Annex,6,1\nWest Annex,8,1\n")
    checklist = write_csv(
        tmp_path, "checklist.csv", "lot_id,stratum,unit_id\nLIB-W52,East Annex,0000004\nLIB-W52,West Annex,0000011\n",
    )
    results = write_csv(
        tmp_path, "tag-checks.csv", "Migration Batch,Item Barcode,Tag Check,Checked At\n"
        "LIB-W52,0000011,EXCEPTION,2026-12-10T14:02:00-08:00\n"
        "LIB-W52,0000004,OK,2026-12-10T14:03:00-08:00\n",
    )
    observations = tmp_path / "observations.csv"

    assert tally(
        checklist, results, design, observations, "--result-columns",
        "lot_id=Migration Batch,unit_id=Item Barcode,result=Tag Check", "--include-lot-id",
    ) == 0
    assert observations.read_text(encoding="utf-8").splitlines() == [
        "lot_id,stratum,population,sample,exceptions", "LIB-W52,East Annex,6,1,0", "LIB-W52,West Annex,8,1,1",
    ]


@pytest.mark.parametrize("has_standard_headers", [False, True])
def test_tally_mapped_results_preserve_one_bom_crlf_identifier_and_prefer_standard_headers(
    tmp_path, has_standard_headers,
):
    design = write_csv(tmp_path, "design.csv", "stratum,population,sample\nStudy Annex \u2014 East,1,1\n")
    checklist = write_csv(
        tmp_path, "checklist.csv", '\ufefflot_id,stratum,unit_id\r\n'
        'LIB-\u00c9T,Study Annex \u2014 East,"001.234,00-\u00c9"\r\n',
    )
    mapping = 'lot_id=Migration Batch,"unit_id=Scanned, Barcode",result=Tag Check'
    header = '\ufeffMigration Batch,"Scanned, Barcode",Tag Check'
    if has_standard_headers:
        results_csv = header + ',lot_id,unit_id,result\r\nWRONG,001234,OK,LIB-\u00c9T,"001.234,00-\u00c9",EXCEPTION\r\n'
    else:
        results_csv = header + '\r\nLIB-\u00c9T,"001.234,00-\u00c9",EXCEPTION\r\n'
    results = write_csv(tmp_path, "scanner-export.csv", results_csv)
    observations = tmp_path / "observations.csv"

    assert tally(checklist, results, design, observations, "--result-columns", mapping) == 0
    assert csv_records(observations)[1] == [{
        "stratum": "Study Annex \u2014 East", "population": "1", "sample": "1", "exceptions": "1",
    }]


@pytest.mark.parametrize(("raw_csv", "mapping", "message"), [
    (
        "Item Barcode,Tag Check,unit_id\r\n00001,OK,\r\n",
        "unit_id=Item Barcode,result=Tag Check",
        "column 3 ('unit_id'): missing field",
    ),
    (
        'Item Barcode,Tag Check,result\r\n00001,ok,"1.234,00"\r\n',
        "unit_id=Item Barcode,result=Tag Check",
        "column 3 ('result'): Use 'ok' or 'exception', received '1.234,00'.",
    ),
    (
        "Item Barcode,Tag Check,Migration Batch\r\n00001,OK,LIB-OTHER\r\n",
        "unit_id=Item Barcode,result=Tag Check,lot_id=Migration Batch",
        "column 3 ('lot_id'): Found lot 'LIB-OTHER'",
    ),
    (
        "Item Barcode,Tag Check\r\n00001,OK\r\n",
        "unit_id=Item Barcode,result=Tag Check,lot_id=Item Barcode",
        "already used for 'unit_id'. Use a separate column for 'lot_id'.",
    ),
    (
        "Item Barcode,Tag Check\r\n00001,OK\r\n",
        "unit_id=Item Barcode,result=Tag Check,lot_id=Missing Batch",
        "mapped header 'Missing Batch' for 'lot_id' was not found",
    ),
])
def test_tally_mapped_results_reject_invalid_columns_without_output(tmp_path, capsys, raw_csv, mapping, message):
    design = write_csv(tmp_path, "design.csv", "stratum,population,sample\nEast Annex,1,1\n")
    checklist = write_csv(tmp_path, "checklist.csv", "lot_id,stratum,unit_id\nLIB-W52,East Annex,00001\n")
    results = write_csv(tmp_path, "scanner-export.csv", "\ufeff" + raw_csv)
    observations = tmp_path / "observations.csv"

    with pytest.raises(SystemExit) as error:
        tally(checklist, results, design, observations, "--result-columns", mapping)

    assert error.value.code == 2
    output = capsys.readouterr()
    assert output.out == ""
    assert str(results) in output.err and message in output.err
    assert not observations.exists()


def test_tally_reads_pass_fail_label_checks_without_rewriting(tmp_path, capsys):
    design = write_csv(tmp_path, "design.csv", "stratum,population,sample\nChill-A,8,3\n")
    checklist = write_csv(
        tmp_path, "checklist.csv", "lot_id,stratum,unit_id\n"
        "CHILL-W50,Chill-A,00000001\nCHILL-W50,Chill-A,00000002\nCHILL-W50,Chill-A,00000006\n",
    )
    results = write_csv(
        tmp_path, "label-checks.csv", "\ufeffCount Journal,License Plate,Check status\r\n"
        "CHILL-W50,00000006,FAIL\r\nCHILL-W50,00000002,Pass\r\nCHILL-W50,00000001,ok\r\n",
    )
    observations = tmp_path / "observations.csv"
    mapping = ("--result-columns", "lot_id=Count Journal,unit_id=License Plate,result=Check status")

    with pytest.raises(SystemExit) as error:
        tally(checklist, results, design, observations, *mapping)
    assert error.value.code == 2
    assert "Use 'ok' or 'exception', received 'FAIL'." in capsys.readouterr().err
    assert not observations.exists()

    assert tally(checklist, results, design, observations, *mapping, "--pass-fail") == 0
    assert observations.read_text(encoding="utf-8").splitlines() == [
        "stratum,population,sample,exceptions", "Chill-A,8,3,1",
    ]
    exact = write_csv(
        tmp_path, "exact-header.csv", "Count Journal,License Plate,Check status,result\n"
        "CHILL-W50,00000006,PASS,Hold\nCHILL-W50,00000002,PASS,ok\nCHILL-W50,00000001,PASS,ok\n",
    )
    rejected = tmp_path / "rejected.csv"
    with pytest.raises(SystemExit) as error:
        tally(checklist, exact, design, rejected, *mapping, "--pass-fail")
    assert error.value.code == 2
    assert "column 4 ('result')" in capsys.readouterr().err
    assert not rejected.exists()


def test_tally_exports_reconciled_exception_units_with_checklist_columns(tmp_path, capsys):
    design = write_csv(tmp_path, "design.csv", "stratum,population,sample\nChill-A,8,2\nChill-B,8,1\n")
    checklist = write_csv(
        tmp_path, "checklist.csv",
        'lot_id,stratum,unit_id,Item number,Batch number,Best before date,Location\n'
        'CHILL-W50,Chill-A,00000006,000618,DIP-261205-B,2026-12-17,"Chill-A, 03"\n'
        'CHILL-W50,Chill-A,00000007,000618,DIP-261205-B,2026-12-17,Chill-A-04\n'
        'CHILL-W50,Chill-B,00000011,000472,YOG-261204-A,2026-12-15,Chill-B-06\n',
    )
    results = write_csv(
        tmp_path, "results.csv", "unit_id,result\n00000011,exception\n00000007,ok\n00000006,exception\n",
    )
    output = tmp_path / "follow-up.csv"
    options = (
        "--exceptions-only", "--keep-column", "Item number", "--keep-column", "Batch number",
        "--keep-column", "Best before date", "--keep-column", "Location",
    )

    assert tally(checklist, results, design, output, *options) == 0
    full_export = output.read_bytes()
    assert full_export.decode("utf-8").splitlines() == [
        "lot_id,stratum,unit_id,Item number,Batch number,Best before date,Location",
        'CHILL-W50,Chill-A,00000006,000618,DIP-261205-B,2026-12-17,"Chill-A, 03"',
        "CHILL-W50,Chill-B,00000011,000472,YOG-261204-A,2026-12-15,Chill-B-06",
    ]
    with pytest.raises(SystemExit) as error:
        tally(checklist, results, design, output, *options)
    assert error.value.code == 2
    assert output.read_bytes() == full_export

    incomplete = write_csv(tmp_path, "incomplete.csv", "unit_id,result\n00000006,exception\n")
    rejected = tmp_path / "rejected.csv"
    with pytest.raises(SystemExit) as error:
        tally(checklist, incomplete, design, rejected, *options)
    assert error.value.code == 2
    assert "Missing inspection result" in capsys.readouterr().err
    assert not rejected.exists()

    clear = write_csv(tmp_path, "clear.csv", "unit_id,result\n00000011,ok\n00000007,ok\n00000006,ok\n")
    empty = tmp_path / "empty.csv"
    assert tally(checklist, clear, design, empty, *options) == 0
    assert empty.read_bytes() == full_export.splitlines(keepends=True)[0]


def test_tally_uses_singular_exception_for_one_finding(tmp_path, capsys):
    design = write_csv(tmp_path, "design.csv", "stratum,population,sample\nFront,3,2\n")
    checklist = write_csv(
        tmp_path, "checklist.csv", "lot_id,stratum,unit_id\nLot,Front,A\nLot,Front,B\n",
    )
    results = write_csv(tmp_path, "results.csv", "unit_id,result\nA,exception\nB,ok\n")

    assert tally(checklist, results, design, tmp_path / "observations.csv", "--details") == 0
    lines = capsys.readouterr().out.splitlines()
    assert "Inspection reconciled for lot Lot: 2 units checked, 1 exception." in lines
    assert "  Front: 2 of 3 checked, 1 exception" in lines


def test_draw_is_reproducible_when_exports_are_reordered_and_seed_matters(tmp_path):
    header = "lot_id,stratum,unit_id\n"
    rows = [f"L-042,{group},{group}-{number:02}\n" for group in ("A", "B") for number in range(12)]
    frame = write_csv(tmp_path, "frame.csv", header + "".join(rows))
    reordered_frame = write_csv(tmp_path, "reordered-frame.csv", header + "".join(reversed(rows)))
    header = "stratum,population,sample\n"
    design = write_csv(tmp_path, "design.csv", header + "B,12,4\nA,12,4\n")
    reordered_design = write_csv(tmp_path, "reordered-design.csv", header + "A,12,4\nB,12,4\n")
    first, repeated, reordered, different = (tmp_path / f"{name}.csv" for name in (
        "first", "repeated", "reordered", "different",
    ))

    assert draw(frame, design, first) == 0
    assert draw(frame, design, repeated) == 0
    assert draw(reordered_frame, reordered_design, reordered) == 0
    assert draw(frame, design, different, 55) == 0
    assert first.read_bytes() == repeated.read_bytes() == reordered.read_bytes()
    _, original = csv_records(first)
    _, changed = csv_records(different)
    assert {row["unit_id"] for row in original} != {row["unit_id"] for row in changed}


def test_draw_refuses_to_overwrite_an_existing_checklist(tmp_path, capsys):
    frame = write_csv(
        tmp_path, "frame.csv", "lot_id,stratum,unit_id\nL-042,Receiving,R-001\nL-042,Receiving,R-002\n",
    )
    design = write_csv(tmp_path, "design.csv", "stratum,population,sample\nReceiving,2,1\n")
    checklist = tmp_path / "checklist.csv"
    assert draw(frame, design, checklist, 2026) == 0
    original = checklist.read_bytes()
    capsys.readouterr()

    with pytest.raises(SystemExit) as error:
        draw(frame, design, checklist, 2027)
    assert error.value.code == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert f"Checklist already exists: {checklist}. Choose a new --output path." in captured.err
    assert checklist.read_bytes() == original


def test_tally_refuses_to_overwrite_existing_inspection_counts(tmp_path, capsys):
    design = write_csv(tmp_path, "design.csv", "stratum,population,sample\nReceiving,1,1\n")
    checklist = write_csv(tmp_path, "checklist.csv", "lot_id,stratum,unit_id\nL-042,Receiving,R-001\n")
    findings = write_csv(tmp_path, "findings.csv", "unit_id,result\nR-001,exception\n")
    revised = write_csv(tmp_path, "revised.csv", "unit_id,result\nR-001,ok\n")
    observations = tmp_path / "observations.csv"
    audit = ["audit", str(observations), "--design", str(design), "--tolerance-count", "0"]

    assert tally(checklist, findings, design, observations) == 0
    assert main(audit) == 1
    original = observations.read_bytes()
    capsys.readouterr()

    with pytest.raises(SystemExit) as error:
        tally(checklist, revised, design, observations)
    assert error.value.code == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert f"Inspection counts file already exists: {observations}. Choose a new --output path." in captured.err
    assert observations.read_bytes() == original
    assert main(audit) == 1
    assert capsys.readouterr().out.startswith("Exceptions found.")


def test_zero_sample_lot_carries_population_into_tally(tmp_path, capsys):
    frame = write_csv(tmp_path, "frame.csv", "lot_id,stratum,unit_id\nL-042,Returns,Q-001\n")
    design = write_csv(tmp_path, "design.csv", "stratum,population,sample\nReturns,1,0\n")
    checklist = tmp_path / "checklist.csv"
    results = write_csv(tmp_path, "results.csv", "unit_id,result\n")
    observations = tmp_path / "observations.csv"

    assert draw(frame, design, checklist) == 0
    assert csv_records(checklist) == (["lot_id", "stratum", "unit_id"], [])
    assert tally(checklist, results, design, observations) == 0
    assert csv_records(observations) == (
        ["stratum", "population", "sample", "exceptions"],
        [{"stratum": "Returns", "population": "1", "sample": "0", "exceptions": "0"}],
    )
    capsys.readouterr()
    assert main(["audit", str(observations), "--design", str(design), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["upper_bound"] == 1


@pytest.mark.parametrize(
    ("row", "column", "reason"),
    [
        ("L-042,Receiving,\r\n", "unit_id", "missing"),
        ("L-042,Receiving,R-001\r\n", "unit_id", "duplicate"),
        ("L-999,Receiving,R-002\r\n", "lot_id", "lot"),
        ("L-042,Unplanned,R-002\r\n", "stratum", "design"),
    ],
)
def test_draw_locates_bad_roster_rows_and_keeps_existing_output(tmp_path, capsys, row, column, reason):
    design = write_csv(tmp_path, "design.csv", "stratum,population,sample\nReceiving,2,1\n")
    frame = write_csv(
        tmp_path, "frame.csv", "lot_id,stratum,unit_id\r\nL-042,Receiving,R-001\r\n\r\n" + row,
    )
    checklist = write_csv(tmp_path, "checklist.csv", "Existing checklist\n")

    with pytest.raises(SystemExit) as error:
        draw(frame, design, checklist)
    assert error.value.code == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert str(frame) in captured.err and "line 4" in captured.err
    assert "column" in captured.err and column in captured.err and reason in captured.err.lower()
    assert checklist.read_text(encoding="utf-8") == "Existing checklist\n"


def test_draw_rejects_an_incomplete_roster_with_the_design_location(tmp_path, capsys):
    design = write_csv(tmp_path, "design.csv", "stratum,population,sample\nReceiving,2,1\n")
    frame = write_csv(tmp_path, "frame.csv", "lot_id,stratum,unit_id\nL-042,Receiving,R-001\n")
    checklist = tmp_path / "checklist.csv"

    with pytest.raises(SystemExit) as error:
        draw(frame, design, checklist)
    assert error.value.code == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert str(frame) in captured.err and str(design) in captured.err
    assert "line 2" in captured.err and "column" in captured.err and "population" in captured.err
    assert not checklist.exists()


@pytest.mark.parametrize(
    ("rows", "bad_path", "line", "column", "reason"),
    [
        ("R-001,ok\n\nR-002,\n", "results.csv", 4, "result", "missing"),
        ("R-001,ok\n\nR-002,passed\n", "results.csv", 4, "result", "exception"),
        ("R-001,ok\n\nR-001,exception\n", "results.csv", 4, "unit_id", "duplicate"),
        ("R-001,ok\n\nR-003,exception\n", "results.csv", 4, "unit_id", "checklist"),
        ("R-001,ok\n", "checklist.csv", 3, "unit_id", "missing"),
    ],
)
def test_tally_locates_invalid_or_missing_results(tmp_path, capsys, rows, bad_path, line, column, reason):
    design = write_csv(tmp_path, "design.csv", "stratum,population,sample\nReceiving,2,2\n")
    checklist = write_csv(
        tmp_path, "checklist.csv", "lot_id,stratum,unit_id\nL-042,Receiving,R-001\nL-042,Receiving,R-002\n",
    )
    results = write_csv(tmp_path, "results.csv", "unit_id,result\n" + rows)
    observations = tmp_path / "observations.csv"

    with pytest.raises(SystemExit) as error:
        tally(checklist, results, design, observations)
    assert error.value.code == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert str(tmp_path / bad_path) in captured.err and f"line {line}" in captured.err
    assert "column" in captured.err and column in captured.err and reason in captured.err.lower()
    assert not observations.exists()


@pytest.mark.parametrize(
    ("lot", "reason"),
    [("L-999", "Use results from lot 'L-042'."), ("", "Enter a value in the 'lot_id' column.")],
)
def test_tally_rejects_bad_optional_result_lot_id_without_writing(tmp_path, capsys, lot, reason):
    design = write_csv(tmp_path, "design.csv", "stratum,population,sample\nReceiving,2,2\n")
    checklist = write_csv(
        tmp_path, "checklist.csv", "lot_id,stratum,unit_id\nL-042,Receiving,R-001\nL-042,Receiving,R-002\n",
    )
    results = write_csv(
        tmp_path, "results.csv", f"unit_id, LoT_ID ,result\nR-001,L-042,ok\n\nR-002,{lot},ok\n",
    )
    observations = tmp_path / "observations.csv"

    with pytest.raises(SystemExit) as error:
        tally(checklist, results, design, observations)

    assert error.value.code == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert f"{results}: CSV line 4, column 2 ('lot_id')" in captured.err
    assert reason in captured.err
    assert not observations.exists()


def test_tally_rejects_a_checklist_with_fewer_units_than_planned(tmp_path, capsys):
    design = write_csv(tmp_path, "design.csv", "stratum,population,sample\nReceiving,2,2\n")
    checklist = write_csv(tmp_path, "checklist.csv", "lot_id,stratum,unit_id\nL-042,Receiving,R-001\n")
    results = write_csv(tmp_path, "results.csv", "unit_id,result\nR-001,ok\n")
    observations = tmp_path / "observations.csv"

    with pytest.raises(SystemExit) as error:
        tally(checklist, results, design, observations)
    assert error.value.code == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert str(checklist) in captured.err and str(design) in captured.err
    assert "line 2" in captured.err and "column" in captured.err and "sample" in captured.err
    assert not observations.exists()


@pytest.mark.parametrize("overwrite", ["frame", "design", "checklist", "results"])
def test_unit_commands_cannot_overwrite_inputs(tmp_path, capsys, overwrite):
    frame = write_csv(tmp_path, "frame.csv", "lot_id,stratum,unit_id\nL-042,Receiving,R-001\n")
    design = write_csv(tmp_path, "design.csv", "stratum,population,sample\nReceiving,1,1\n")
    checklist = write_csv(tmp_path, "checklist.csv", "lot_id,stratum,unit_id\nL-042,Receiving,R-001\n")
    results = write_csv(tmp_path, "results.csv", "unit_id,result\nR-001,ok\n")
    target = {"frame": frame, "design": design, "checklist": checklist, "results": results}[overwrite]
    original = target.read_bytes()

    with pytest.raises(SystemExit) as error:
        if overwrite in ("frame", "design"):
            draw(frame, design, target)
        else:
            tally(checklist, results, design, target)
    assert error.value.code == 2
    assert capsys.readouterr().out == ""
    assert target.read_bytes() == original
