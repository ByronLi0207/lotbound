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
