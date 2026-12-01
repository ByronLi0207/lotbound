import json

import pytest

from lotbound.cli import main


HEADER = "stratum,population,sample,exceptions\n"


def plan_file(tmp_path, rows, header=HEADER):
    path = tmp_path / "plan.csv"
    path.write_text(header + rows, encoding="utf-8")
    return path


def test_demo_creates_two_checkable_certificates_and_offline_report(tmp_path, capsys):
    assert main(["demo", "--output", str(tmp_path)]) == 0
    stdout = capsys.readouterr().out
    assert "10,000" in stdout and "200" in stdout
    assert (tmp_path / "report.html").read_text(encoding="utf-8").startswith("<!doctype html>")
    for layout in ("uneven", "balanced"):
        assert main(["verify", str(tmp_path / f"{layout}.json")]) == 0
        assert "Verified" in capsys.readouterr().out


def test_audit_binds_certificate_to_the_csv_when_requested(tmp_path, capsys):
    plan = plan_file(tmp_path, "Front,5,4,0\nBack,5,1,0\n")
    certificate = tmp_path / "audit.json"
    report = tmp_path / "audit.html"
    args = ["audit", str(plan), "--certificate", str(certificate), "--report", str(report)]
    assert main(args) == 0
    assert "Upper bound: 4" in capsys.readouterr().out
    assert "Front" in report.read_text(encoding="utf-8")
    assert main(["verify", str(certificate), "--plan", str(plan)]) == 0
    plan.write_text(HEADER + "Front,5,3,0\nBack,5,2,0\n", encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        main(["verify", str(certificate), "--plan", str(plan)])
    assert exc.value.code == 2
    assert "plan" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("rows", "header", "message"),
    [
        ("One,5,2,1\n", HEADER, "zero exceptions"),
        ("One,5,2\n", HEADER, "four fields"),
        ("One,5,2.0,0\n", HEADER, "integer"),
        ('"One,5,2,0\n', HEADER, "CSV"),
        ("One,5,2,0\n", "name,population,sample,exceptions\n", "header"),
        ("One,5,6,0\n", HEADER, "sample"),
    ],
)
def test_bad_input_is_reported_without_artifacts(tmp_path, capsys, rows, header, message):
    plan = plan_file(tmp_path, rows, header)
    output = tmp_path / "audit.json"
    with pytest.raises(SystemExit) as exc:
        main(["audit", str(plan), "--certificate", str(output)])
    assert exc.value.code == 2
    assert message.lower() in capsys.readouterr().err.lower()
    assert not output.exists()


@pytest.mark.parametrize("risk", ["0", "1", "-0.05", "NaN", ".0000000000001"])
def test_bad_risk_returns_usage_error(tmp_path, capsys, risk):
    plan = plan_file(tmp_path, "One,5,2,0\n")
    with pytest.raises(SystemExit) as exc:
        main(["audit", str(plan), f"--alpha={risk}"])
    assert exc.value.code == 2
    assert "alpha" in capsys.readouterr().err


def test_risk_at_exact_equality_excludes_the_null(tmp_path, capsys):
    plan = plan_file(tmp_path, "One,5,1,0\n")
    assert main(["audit", str(plan), "--alpha", ".2"]) == 0
    assert "Upper bound: 3" in capsys.readouterr().out


def test_forged_certificate_is_rejected(tmp_path, capsys):
    plan = plan_file(tmp_path, "Front,5,4,0\nBack,5,1,0\n")
    path = tmp_path / "audit.json"
    assert main(["audit", str(plan), "--certificate", str(path)]) == 0
    original = json.loads(path.read_text(encoding="utf-8"))
    original["upper"]["probability"]["numerator_hex"] = "2"
    path.write_text(json.dumps(original), encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        main(["verify", str(path)])
    assert exc.value.code == 2
    assert "Certificate failed its allocation, probability or risk check" in capsys.readouterr().err


def test_certificate_duplicate_keys_are_rejected(tmp_path, capsys):
    path = tmp_path / "audit.json"
    path.write_text('{"schema_version": 1, "schema_version": 1}', encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        main(["verify", str(path)])
    assert exc.value.code == 2
    assert "duplicate" in capsys.readouterr().err


def test_audit_does_not_overwrite_its_input(tmp_path, capsys):
    plan = plan_file(tmp_path, "One,5,2,0\n")
    original = plan.read_bytes()
    with pytest.raises(SystemExit) as exc:
        main(["audit", str(plan), "--report", str(plan)])
    assert exc.value.code == 2
    assert "distinct" in capsys.readouterr().err
    assert plan.read_bytes() == original
