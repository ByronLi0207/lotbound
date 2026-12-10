import os

import pytest

from lotbound import Stratum, cli
from lotbound.exchange import read_certificate, read_design_file, read_plan_file


DESIGN_HEADER = "stratum,population,sample\n"
PLAN_HEADER = "stratum,population,sample,exceptions\n"
DESIGN_ROWS = "Front,5,2\nBack,5,1\n"
PLAN_ROWS = "Front,5,2,0\nBack,5,1,0\n"


def write_csv(folder, name, header, rows):
    path = folder / name
    path.write_text(header + rows, encoding="utf-8")
    return path


@pytest.mark.parametrize("reader", [read_plan_file, read_design_file])
def test_file_readers_include_the_path_for_invalid_utf8_and_size(tmp_path, reader):
    path = tmp_path / "invalid-input.csv"
    path.write_bytes(b"\xff")
    with pytest.raises(UnicodeDecodeError) as decode_error:
        reader(path)
    assert str(path) in str(decode_error.value)
    assert "invalid start byte" in str(decode_error.value)

    path.write_bytes(b"x" * (128 * 1024 + 1))
    with pytest.raises(ValueError) as size_error:
        reader(path)
    assert str(path) in str(size_error.value)
    assert "131,072-byte limit" in str(size_error.value)


@pytest.mark.parametrize("command", ["compare", "assess"])
def test_second_input_errors_name_the_file_and_precede_output(tmp_path, capsys, command):
    if command == "compare":
        first = write_csv(tmp_path, "first-plan.csv", PLAN_HEADER, PLAN_ROWS)
        second = write_csv(tmp_path, "bad-second-plan.csv", PLAN_HEADER, "\nBack,5,6,0\n")
        output = tmp_path / "untouched-report.html"
        output.write_bytes(b"Existing report")
        options = ["--report", str(output)]
    else:
        first = write_csv(tmp_path, "first-design.csv", DESIGN_HEADER, DESIGN_ROWS)
        second = write_csv(tmp_path, "bad-second-design.csv", DESIGN_HEADER, "\nBack,5,6\n")
        options = ["--tolerance-count", "4"]

    with pytest.raises(SystemExit) as error:
        cli.main([command, str(first), str(second), *options])
    assert error.value.code == 2
    captured = capsys.readouterr()
    assert not captured.out
    assert str(second) in captured.err
    assert str(first) not in captured.err
    assert "CSV line 3" in captured.err and "sample" in captured.err
    if command == "compare":
        assert output.read_bytes() == b"Existing report"


def test_audit_design_matches_reordered_rows_and_keeps_observed_certificate_order(tmp_path, capsys):
    plan = write_csv(tmp_path, "observed.csv", PLAN_HEADER, PLAN_ROWS)
    design = write_csv(tmp_path, "preset.csv", DESIGN_HEADER, "Back,5,1\nFront,5,2\n")
    certificate = tmp_path / "certificate.json"
    assert cli.main(["audit", str(plan), "--design", str(design), "--certificate", str(certificate)]) == 0
    assert read_certificate(certificate).strata == (Stratum("Front", 5, 2), Stratum("Back", 5, 1))
    capsys.readouterr()

    reordered = write_csv(tmp_path, "reordered.csv", PLAN_HEADER, "Back,5,1,0\nFront,5,2,0\n")
    with pytest.raises(SystemExit) as error:
        cli.main(["verify", str(certificate), "--plan", str(reordered)])
    assert error.value.code == 2
    message = capsys.readouterr().err
    assert "strata differ" in message
    assert "Stratum order differs at data row 1" in message
    assert "'Front' in the first input, 'Back' in the second" in message


@pytest.mark.parametrize(
    ("rows", "detail"),
    [
        ("Front,6,2\nBack,4,1\n", "'Front', column 'population': 5 in the first input, 6 in the second"),
        ("Front,5,1\nBack,5,2\n", "'Front', column 'sample': 2 in the first input, 1 in the second"),
        ("Front,5,2\nRenamed,5,1\n", "Column 'stratum': 'Renamed' is only in the second input"),
        ("Front,5,2\n", "Column 'stratum': 'Back' is only in the first input"),
    ],
)
def test_audit_design_mismatch_precedes_calculation_or_publication(tmp_path, monkeypatch, capsys, rows, detail):
    plan = write_csv(tmp_path, "observed.csv", PLAN_HEADER, PLAN_ROWS)
    design = write_csv(tmp_path, "mismatching-preset.csv", DESIGN_HEADER, rows)
    destination = tmp_path / "bundle"

    def unexpected_audit(*args):
        pytest.fail("Calculated the bound before checking the design")

    monkeypatch.setattr(cli, "audit", unexpected_audit)
    with pytest.raises(SystemExit) as error:
        cli.main(["audit", str(plan), "--design", str(design), "--output-dir", str(destination)])
    assert error.value.code == 2
    captured = capsys.readouterr()
    assert not captured.out
    assert str(plan) in captured.err and str(design) in captured.err
    assert "does not match" in captured.err
    assert detail in captured.err
    assert not destination.exists()


def test_audit_reports_malformed_design_before_calculation_or_output(tmp_path, monkeypatch, capsys):
    plan = write_csv(tmp_path, "observed.csv", PLAN_HEADER, PLAN_ROWS)
    design = write_csv(tmp_path, "bad-preset.csv", DESIGN_HEADER, "\nFront,5,8\n")
    certificate = tmp_path / "unwritten.json"

    def unexpected_audit(*args):
        pytest.fail("Calculated the bound before parsing the design")

    monkeypatch.setattr(cli, "audit", unexpected_audit)
    with pytest.raises(SystemExit) as error:
        cli.main(["audit", str(plan), "--design", str(design), "--certificate", str(certificate)])
    assert error.value.code == 2
    captured = capsys.readouterr()
    assert not captured.out
    assert str(design) in captured.err and "CSV line 3" in captured.err
    assert not certificate.exists()


@pytest.mark.parametrize("protected_source", ["plan", "design"])
def test_audit_protects_both_inputs_from_individual_output_aliases(tmp_path, capsys, protected_source):
    plan = write_csv(tmp_path, "observed.csv", PLAN_HEADER, PLAN_ROWS)
    design = write_csv(tmp_path, "preset.csv", DESIGN_HEADER, DESIGN_ROWS)
    source = plan if protected_source == "plan" else design
    alias = tmp_path / "alias.json"
    os.link(source, alias)

    before = source.read_bytes()
    with pytest.raises(SystemExit) as error:
        cli.main(["audit", str(plan), "--design", str(design), "--certificate", str(alias)])
    assert error.value.code == 2
    assert "distinct files" in capsys.readouterr().err
    assert source.read_bytes() == before
    assert alias.samefile(source)
