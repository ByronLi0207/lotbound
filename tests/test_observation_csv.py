import pytest

from lotbound.cli import main


HEADER = b"Zone,On Hand Units,Counted Units,Discrepancies"


@pytest.mark.parametrize(
    ("export_data", "location", "correction"),
    [
        (
            HEADER + b"\r\n\r\nR\xe9serve,20,4,0\r\n",
            "CSV line 3, column 1",
            "Save the file as UTF-8 CSV.",
        ),
        (
            HEADER + b',Shift\r\nDock,20,4,0,"Evening\r\nshift"\r\nReserve,30,"5"x,0,Morning\r\n',
            "CSV line 4, column 3",
            "use matching double quotes",
        ),
        (
            HEADER + b'\r\nDock,20,4,0\r\n\r\n""\r\nReserve,30,5,0\r\n',
            "CSV line 4, column 1 ('Zone')",
            "Enter a stratum name.",
        ),
    ],
    ids=["windows-1252", "bad-quotes-after-multiline-notes", "quoted-empty-record"],
)
@pytest.mark.parametrize("command", ["audit", "verify"])
def test_observation_csv_errors_locate_the_field_and_suggest_a_correction(
    tmp_path, capsys, export_data, location, correction, command,
):
    export = tmp_path / "observations.csv"
    export.write_bytes(export_data)
    if command == "verify":
        clean_export = tmp_path / "clean.csv"
        clean_export.write_bytes(HEADER + b"\r\nDock,20,4,0\r\nReserve,30,5,0\r\n")
        certificate = tmp_path / "certificate.json"
        assert main(["audit", str(clean_export), "--certificate", str(certificate)]) == 0
        capsys.readouterr()
        args = ["verify", str(certificate), "--plan", str(export)]
    else:
        args = ["audit", str(export)]

    with pytest.raises(SystemExit) as error:
        main(args)

    assert error.value.code == 2
    captured = capsys.readouterr()
    assert not captured.out
    assert f"{export}: {location}" in captured.err
    assert correction in captured.err


def test_mapped_design_uses_exact_headers_in_single_bom_crlf_row(tmp_path, capsys):
    observed = tmp_path / "observed.csv"
    observed.write_bytes((
        "lot_id,stratum,population,sample,exceptions\r\n"
        "FIBER-EDGE,Depot \u2013 North,1200,1000,0\r\n"
    ).encode("utf-8-sig"))
    design = tmp_path / "approved.csv"
    design.write_bytes((
        'lot_id,stratum,population,"Checks, Assigned",Old Depot,Old Stock\r\n'
        'FIBER-EDGE,Depot \u2013 North,"1,200.00","1,000.00",Unrelated,1\r\n'
    ).encode("utf-8-sig"))

    assert main([
        "audit", str(observed), "--design", str(design),
        "--design-columns", 'stratum=Old Depot,population=Old Stock,"sample=Checks, Assigned"',
    ]) == 0
    assert "Inspected: 1,000 of 1,200 units" in capsys.readouterr().out


@pytest.mark.parametrize(("approval_csv", "mapping", "error"), [
    (
        "lot_id,stratum,population,sample,Legacy Checks\r\nFIBER-EDGE,North,1200,,1000\r\n",
        "sample=Legacy Checks", "CSV line 2, column 4 ('sample'): missing field",
    ),
    (
        'lot_id,stratum,population,"Checks, Assigned"\r\nFIBER-EDGE,North,1200,"1.000,00"\r\n',
        '"sample=Checks, Assigned"', "CSV line 2, column 4 ('Checks, Assigned'): expected a nonnegative integer",
    ),
    (
        "lot_id,stratum,Checks Assigned\r\nFIBER-EDGE,North,1000\r\n",
        "population=Checks Assigned,sample=Checks Assigned", "already used for 'population'",
    ),
    (
        "lot_id,stratum,population\r\nFIBER-EDGE,North,1200\r\n",
        "sample=lot_id", "already used for 'lot_id'",
    ),
    (
        "lot_id,stratum,population,Checks Assigned\r\nFIBER-EDGE,North,1200,999\r\n",
        "sample=Checks Assigned", "column 'sample': 1000 in the first input, 999 in the second",
    ),
    (
        "lot_id,stratum,population,Checks Assigned\r\nOTHER-LOT,North,1200,1000\r\n",
        "sample=Checks Assigned", "Use the observations and design for the same lot.",
    ),
], ids=["blank-standard-sample", "mixed-number-format", "shared-source", "reserved-lot-id", "count-mismatch",
        "lot-mismatch"])
def test_invalid_mapped_design_never_publishes_audit(tmp_path, capsys, approval_csv, mapping, error):
    observed = tmp_path / "observed.csv"
    observed.write_text("lot_id,stratum,population,sample,exceptions\nFIBER-EDGE,North,1200,1000,0\n", encoding="utf-8")
    design = tmp_path / "approved.csv"
    design.write_bytes(approval_csv.encode("utf-8-sig"))
    output = tmp_path / "audit"
    with pytest.raises(SystemExit) as exit_info:
        main([
            "audit", str(observed), "--design", str(design), "--design-columns", mapping,
            "--output-dir", str(output),
        ])
    assert exit_info.value.code == 2
    assert error in capsys.readouterr().err
    assert not output.exists()


def test_audit_design_columns_requires_design_file(tmp_path, capsys):
    with pytest.raises(SystemExit) as exit_info:
        main(["audit", str(tmp_path / "observed.csv"), "--design-columns", "sample=Checks Assigned"])
    assert exit_info.value.code == 2
    assert "--design-columns requires --design." in capsys.readouterr().err
