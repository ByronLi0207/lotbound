import json
from fractions import Fraction
from math import comb
from pathlib import Path

import pytest

from lotbound import Stratum, audit, cli, core
from lotbound.cli import main
from lotbound.exchange import certificate_text, read_certificate


HEADER = "stratum,population,sample,exceptions\n"


def plan_file(tmp_path, rows, header=HEADER, *, filename="plan.csv"):
    path = tmp_path / filename
    path.write_text(header + rows, encoding="utf-8")
    return path


def test_demo_creates_two_checkable_certificates_and_offline_report(tmp_path, capsys):
    assert main(["demo", "--output", str(tmp_path)]) == 0
    stdout = capsys.readouterr().out
    assert "10,000" in stdout and "200" in stdout
    html = (tmp_path / "report.html").read_text(encoding="utf-8")
    assert "Sampling fraction by stratum" in html
    for layout, upper, excluded in (("uneven", 776, 777), ("balanced", 147, 148)):
        path = tmp_path / f"{layout}.json"
        assert main(["verify", str(path), "--alpha", "0.05"]) == 0
        assert f"Upper bound: {upper} | Limit: 200" in capsys.readouterr().out
        result = read_certificate(path)
        assert result.upper.total == upper
        assert result.first_excluded.total == excluded
        if layout == "uneven":
            allocation = dict(zip((item.name for item in result.strata), result.upper.defects))
            assert allocation["Returns"] == 776


def test_audit_shows_sample_and_population_after_positive_findings(tmp_path, capsys):
    plan = plan_file(tmp_path, 'Front,"1,250",57,1\nBack,317,1,1\n')

    assert main(["audit", str(plan), "--tolerance-count", "78"]) == 1
    assert "Inspected: 58 of 1,567 units" in capsys.readouterr().out.splitlines()


def test_audit_help_names_observations_and_required_columns(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["audit", "--help"])
    assert exc.value.code == 0
    help_text = capsys.readouterr().out
    assert "observations" in help_text.split("positional arguments:", 1)[0]
    assert HEADER.strip() in help_text


def test_audit_maps_wms_headers_after_exact_matches(tmp_path, capsys):
    export = tmp_path / "wms.csv"
    export.write_bytes((
        "Zone,On Hand Units,Counted Units,Discrepancies,Shift\r\n"
        'Zone A,"1,200.00",19,0,Day\r\n'
        "Zone B,1600,28,0,Night\r\n"
        "Zone C,2050,48,0\r\n"
    ).encode("utf-8-sig"))
    certificate = tmp_path / "certificate.json"
    assert main(["audit", str(export), "--certificate", str(certificate)]) == 0
    stdout = capsys.readouterr().out
    assert "Upper bound: 174" in stdout
    assert "Inspected: 95 of 4,850 units" in stdout
    assert "Input columns: stratum='Zone', population='On Hand Units', sample='Counted Units', " \
           "exceptions='Discrepancies'." in stdout

    export.write_text(
        "Area,On Hand Units,Counted Units,Discrepancies,sample,Old Count\n"
        "Zone A,1200,invalid,0,19,invalid\n"
        "Zone B,1600,invalid,0,28,invalid\n"
        "Zone C,2050,invalid,0,48,invalid\n",
        encoding="utf-8",
    )
    mapping = ["--columns", "stratum=Area,sample=Old Count"]
    assert main(["audit", str(export), *mapping, "--json"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["upper_bound"] == 174
    assert result["input_columns"] == {
        "stratum": "Area", "population": "On Hand Units", "sample": "sample", "exceptions": "Discrepancies",
    }
    assert main(["verify", str(certificate), "--plan", str(export), *mapping]) == 0
    assert "sample='sample'" in capsys.readouterr().out


def test_audit_matches_raw_depot_results_to_raw_approved_design(tmp_path, capsys):
    observations = plan_file(
        tmp_path, "FIBER-W52,SE-02,10,6,0\nFIBER-W52,NW-01,8,5,0\n",
        "lot_id,Depot Code,Stock Units,Checks Completed,Exceptions Recorded\n",
        filename="field-results.csv",
    )
    design = plan_file(
        tmp_path, "FIBER-W52,NW-01,8,5\nFIBER-W52,SE-02,10,6\n",
        "lot_id,Depot Code,Stock Units,Checks Assigned\n", filename="approved.csv",
    )
    output = tmp_path / "audit"
    assert main([
        "audit", str(observations), "--design", str(design), "--output-dir", str(output),
        "--columns", "stratum=Depot Code,population=Stock Units,sample=Checks Completed,exceptions=Exceptions Recorded",
        "--design-columns", "stratum=Depot Code,population=Stock Units,sample=Checks Assigned",
        "--tolerance-count", "2",
    ]) == 0
    assert "Upper bound: 2 (11.111111%)" in capsys.readouterr().out
    assert "Lot ID: <bdi>FIBER-W52</bdi>" in (output / "report.html").read_text(encoding="utf-8")
    assert read_certificate(output / "certificate.json").upper.total == 2


def test_columns_explains_how_to_quote_a_header_containing_a_comma(tmp_path, capsys):
    export = plan_file(
        tmp_path, 'Returns,"1,234",100,0\n',
        'Aisle,Items Available,"Count, checked",Exceptions recorded\n',
    )
    prefix = "stratum=Aisle,population=Items Available,"
    suffix = ",exceptions=Exceptions recorded"
    args = ["audit", str(export), "--columns"]
    with pytest.raises(SystemExit) as exc:
        main([*args, prefix + 'sample="Count, checked"' + suffix])
    assert exc.value.code == 2
    error = capsys.readouterr().err
    assert "pair 4" in error
    assert 'Quote the entire pair for a header with a comma, for example "sample=Count, checked".' in error

    assert main([*args, prefix + '"sample=Count, checked"' + suffix]) == 0
    assert "Upper bound: 34 (2.755267%)" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("source", "location", "detail"),
    [
        ("Available", "column 2 ('Available')", "already used for 'population'. Use a separate column for 'sample'."),
        ("Scanned", "column 'sample'", "Use an existing CSV header or add 'Scanned'."),
        ("stratum", "column 'sample'", "--columns mapped to 'stratum', which was not found."),
    ],
)
def test_columns_locates_conflicting_or_missing_sources(tmp_path, capsys, source, location, detail):
    export = plan_file(tmp_path, "Returns,1234,100,0\n", "\nRoute,Available,Packed,Discrepancies\n")
    mapping = f"stratum=Route,population=Available,sample={source}"
    with pytest.raises(SystemExit) as exc:
        main(["audit", str(export), "--columns", mapping])
    assert exc.value.code == 2
    error = capsys.readouterr().err
    assert f"CSV header at line 2, {location}:" in error
    assert detail in error


def test_lot_id_can_supply_a_stratum_when_no_design_uses_it(tmp_path, capsys):
    export = plan_file(
        tmp_path, "R-324,1234,100,0\n", "lot_id,On Hand Units,Counted Units,Discrepancies\n",
    )
    design = plan_file(tmp_path, "R-324,R-324,1234,100\n", "lot_id,stratum,population,sample\n", filename="design.csv")
    certificate = tmp_path / "audit.json"
    mapping = ["--columns", "stratum=lot_id"]
    assert main(["audit", str(export), *mapping, "--certificate", str(certificate)]) == 0
    output = capsys.readouterr().out
    assert "Upper bound: 34 (2.755267%)" in output and "stratum='lot_id'" in output
    assert main(["verify", str(certificate), "--plan", str(export), *mapping]) == 0
    assert "Verified result: upper bound 34." in capsys.readouterr().out

    with pytest.raises(SystemExit) as exc:
        main(["audit", str(export), "--design", str(design), *mapping])
    assert exc.value.code == 2
    error = capsys.readouterr().err
    assert "CSV header at line 1, column 1 ('lot_id')" in error
    assert "already used for 'lot_id'. Use a separate column for 'stratum'." in error


def test_audit_bundle_report_identifies_matching_lot_ids(tmp_path):
    reports = {}
    certificates = []
    for lot in ("STOP-W51-R2", "STOP-W51-R3"):
        observations = plan_file(
            tmp_path, f"{lot},Sheltered,5,4,0\n{lot},Open,5,1,0\n",
            "lot_id," + HEADER, filename=f"{lot}-observations.csv",
        )
        design = plan_file(
            tmp_path, f"{lot},Open,5,1\n{lot},Sheltered,5,4\n",
            "lot_id,stratum,population,sample\n", filename=f"{lot}-design.csv",
        )
        bundle = tmp_path / lot
        assert main(["audit", str(observations), "--design", str(design), "--output-dir", str(bundle)]) == 0
        reports[lot] = (bundle / "report.html").read_text(encoding="utf-8")
        certificates.append((bundle / "certificate.json").read_bytes())

    for lot, report in reports.items():
        assert f"<title>LotBound | Zero-exception audit | {lot}</title>" in report
        assert f"<p>Lot ID: <bdi>{lot}</bdi></p>" in report
    assert certificates[0] == certificates[1]


def test_audit_report_escapes_the_standard_lot_id_in_a_single_row_export(tmp_path):
    observations = tmp_path / "observations.csv"
    observations.write_bytes((
        "Batch,lot_id,stratum,population,sample,exceptions\r\n"
        'Wrong batch,"001.234,00 Bayfront \u2013 Route <stop>&",East,1,1,0\r\n'
    ).encode("utf-8-sig"))
    design = plan_file(tmp_path, "East,1,1\n", "stratum,population,sample\n", filename="design.csv")
    report = tmp_path / "report.html"
    assert main(["audit", str(observations), "--design", str(design), "--report", str(report)]) == 0
    html = report.read_text(encoding="utf-8")
    escaped_lot = "001.234,00 Bayfront \u2013 Route &lt;stop&gt;&amp;"
    assert f"<title>LotBound | Zero-exception audit | {escaped_lot}</title>" in html
    assert f"<p>Lot ID: <bdi>{escaped_lot}</bdi></p>" in html
    assert "Wrong batch" not in html and "<stop>" not in html


@pytest.mark.parametrize(("row", "design_lot", "error"), [
    (",East,1,1,0\n", "W51", "missing lot ID"),
    ("OTHER,East,1,1,0\n", "W51", "Use the observations and design for the same lot"),
    ('W51,East,"1.234,00",1,0\n', "W51", "population"),
    ('"W51\nR2",East,1,1,0\n', '"W51\nR2"', "Enter a lot ID using printable characters"),
])
def test_audit_never_publishes_a_report_for_invalid_lot_data(tmp_path, capsys, row, design_lot, error):
    observations = plan_file(tmp_path, row, "lot_id," + HEADER, filename="observations.csv")
    design = plan_file(
        tmp_path, f"{design_lot},East,1,1\n", "lot_id,stratum,population,sample\n", filename="design.csv",
    )
    output = tmp_path / "bundle"
    with pytest.raises(SystemExit) as exc:
        main(["audit", str(observations), "--design", str(design), "--output-dir", str(output)])
    assert exc.value.code == 2
    assert error in capsys.readouterr().err
    assert not output.exists()


def test_audit_report_does_not_use_the_design_id_for_unnamed_observations(tmp_path):
    observations = plan_file(tmp_path, "East,1,1,0\n")
    design = plan_file(tmp_path, "W51,East,1,1\n", "lot_id,stratum,population,sample\n", filename="design.csv")
    report = tmp_path / "report.html"
    assert main(["audit", str(observations), "--design", str(design), "--report", str(report)]) == 0
    html = report.read_text(encoding="utf-8")
    assert "<title>LotBound | Zero-exception audit</title>" in html
    assert "W51" not in html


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
    error = capsys.readouterr().err
    assert certificate.name in error and plan.name in error
    assert "'Front'" in error and "column 'sample'" in error
    assert "4 in the first input, 3 in the second" in error
    assert "data rows 1 and 1" in error


@pytest.mark.parametrize(
    ("rows", "header", "message"),
    [
        ("One,5,2,3\n", HEADER, "exception count cannot exceed"),
        ("One,5,2\n", HEADER, "column 4 ('exceptions'): missing field"),
        ("One,5,2.5,0\n", HEADER, "integer"),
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


def test_audit_sends_a_valid_positive_finding_to_inspection_procedure(tmp_path, capsys):
    plan = plan_file(tmp_path, "Front,5,4,1\nBack,5,1,0\n")
    design = plan_file(tmp_path, "Back,5,1\nFront,5,4\n", "stratum,population,sample\n",
                       filename="design.csv")
    output = tmp_path / "inspection"
    args = ["audit", str(plan), "--design", str(design), "--output-dir", str(output),
            "--tolerance-count", "4"]

    assert main(args) == 1
    captured = capsys.readouterr()
    assert captured.out.startswith("Exceptions found. Follow your inspection procedure.")
    assert captured.err == ""
    assert not output.exists()

    assert main([*args, "--json"]) == 1
    summary = json.loads(capsys.readouterr().out)
    assert summary["observed_exceptions"] == 1
    assert summary["upper_bound"] is None
    assert summary["tolerance_met"] is None

    plan.write_text(HEADER + "Front,5,4,1\nBack,5,1,broken\n", encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        main(args)
    assert exc.value.code == 2
    assert "CSV line 3" in capsys.readouterr().err
    assert not output.exists()


def test_audit_explains_missing_bound_after_positive_findings(tmp_path, capsys):
    plan = plan_file(tmp_path, "Front,5,4,1\nBack,5,1,0\n")

    assert main(["audit", str(plan)]) == 1
    assert (
        "No upper bound was computed. The exact method requires zero observed exceptions."
        in capsys.readouterr().out.splitlines()
    )


@pytest.mark.parametrize("risk", ["0", "1", "-0.05", "NaN", ".0000000000001"])
def test_bad_risk_returns_usage_error(tmp_path, capsys, risk):
    plan = plan_file(tmp_path, "One,5,2,0\n")
    with pytest.raises(SystemExit) as exc:
        main(["audit", str(plan), f"--alpha={risk}"])
    assert exc.value.code == 2
    error = capsys.readouterr().err
    assert error.startswith("usage: lotbound audit ")
    assert "alpha" in error


@pytest.mark.parametrize(
    ("rows", "detail"),
    [(None, "No such file or directory"), ("One,5,2,broken\n", "CSV line 2, column 4 ('exceptions')")],
    ids=["missing-file", "invalid-csv"],
)
def test_runtime_errors_report_the_problem_without_usage(tmp_path, capsys, rows, detail):
    plan = tmp_path / "plan.csv" if rows is None else plan_file(tmp_path, rows)

    with pytest.raises(SystemExit) as exc:
        main(["audit", str(plan)])

    assert exc.value.code == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith("lotbound: error: ")
    assert "usage:" not in captured.err
    assert plan.name in captured.err and detail in captured.err


def test_risk_at_exact_equality_excludes_the_null(tmp_path, capsys):
    plan = plan_file(tmp_path, "One,5,1,0\n")
    assert main(["audit", str(plan), "--alpha", ".2", "--details"]) == 0
    stdout = capsys.readouterr().out
    assert "Upper bound: 3" in stdout
    assert "worst-case miss probability 40%, above alpha" in stdout
    assert "worst-case miss probability 20%, equals alpha" in stdout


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


def test_minimum_cli_risk_prints_exact_sub_100_confidence(tmp_path, capsys):
    plan = plan_file(tmp_path, "Front,5,4,0\nBack,5,1,0\n")
    assert main(["audit", str(plan), "--alpha", "0.000000000001"]) == 0
    assert "99.9999999999% nominal confidence" in capsys.readouterr().out


def test_verify_checks_expected_risk_alongside_plan(tmp_path, capsys):
    plan = plan_file(tmp_path, "Front,5,4,0\nBack,5,1,0\n")
    certificate = tmp_path / "audit.json"
    assert main(["audit", str(plan), "--certificate", str(certificate)]) == 0
    capsys.readouterr()
    args = ["verify", str(certificate), "--plan", str(plan), "--details", "--alpha"]
    assert main(args + [".050"]) == 0
    assert "Risk threshold (alpha): 5%" in capsys.readouterr().out
    with pytest.raises(SystemExit) as exc:
        main(args + [".5"])
    assert exc.value.code == 2
    assert "expected alpha" in capsys.readouterr().err


def test_compare_shows_budgets_and_matches_reordered_strata(tmp_path, capsys):
    plan = plan_file(tmp_path, "Front,5,4,0\nBack,5,1,0\n")
    other = plan_file(tmp_path, "Back,5,4,0\nFront,5,3,0\n", filename="other.csv")
    report = tmp_path / "comparison.html"
    assert main(["compare", str(plan), str(other), "--report", str(report)]) == 0
    stdout = capsys.readouterr().out
    assert "Inspected: 5" in stdout and "Inspected: 7" in stdout
    html = report.read_text(encoding="utf-8")
    assert "Front" in html and "Comparison sample allocation" in html
    assert "Synthetic warehouse data" not in html


def test_compare_rejects_different_populations_before_calculating_or_writing(tmp_path, capsys, monkeypatch):
    plan = plan_file(tmp_path, "Front,5,4,0\nBack,5,1,0\n")
    other = plan_file(tmp_path, "Back,5,3,0\nFront,6,4,0\n", filename="other.csv")
    report = tmp_path / "comparison.html"

    def unexpected_audit(*args, **kwargs):
        pytest.fail("Incompatible plans triggered the exact solver")

    monkeypatch.setattr(cli, "audit", unexpected_audit)
    for output in ([], ["--report", str(report)]):
        with pytest.raises(SystemExit) as exc:
            main(["compare", str(plan), str(other)] + output)
        assert exc.value.code == 2
        error = capsys.readouterr().err
        assert "same strata, populations" in error
        assert plan.name in error and other.name in error
        assert "'Front'" in error and "column 'population'" in error
        assert "5 in the first input, 6 in the second" in error
        assert "data rows 1 and 2" in error
    assert not report.exists()


def test_cli_labels_equal_rounded_probabilities_by_their_exact_risk(tmp_path, capsys):
    plan = plan_file(tmp_path, "One,1000000,2,0\n")
    assert main(["audit", str(plan), "--alpha", "0.000000301", "--details"]) == 0
    stdout = capsys.readouterr().out
    assert "worst-case miss probability about 0.00003%, above alpha" in stdout
    assert "worst-case miss probability about 0.00003%, below alpha" in stdout


def test_blocked_report_preserves_existing_certificate(tmp_path, capsys):
    plan = plan_file(tmp_path, "One,5,2,0\n")
    certificate = tmp_path / "audit.json"
    certificate.write_bytes(b"Existing certificate")
    report = tmp_path / "audit.html"
    report.mkdir()

    with pytest.raises(SystemExit) as exc:
        main(["audit", str(plan), "--certificate", str(certificate), "--report", str(report)])

    assert exc.value.code == 2
    assert str(report) in capsys.readouterr().err
    assert certificate.read_bytes() == b"Existing certificate"
    assert set(tmp_path.iterdir()) == {plan, certificate, report}


def test_late_replace_failure_identifies_the_output_already_written(tmp_path, capsys, monkeypatch):
    plan = plan_file(tmp_path, "One,5,2,0\n")
    certificate = tmp_path / "audit.json"
    report = tmp_path / "audit.html"
    report.write_bytes(b"Existing report")
    replace = cli.os.replace

    def fail_after_certificate(staged, destination):
        if destination == report:
            raise PermissionError("Simulated destination failure")
        replace(staged, destination)

    monkeypatch.setattr(cli.os, "replace", fail_after_certificate)
    with pytest.raises(SystemExit) as exc:
        main(["audit", str(plan), "--certificate", str(certificate), "--report", str(report)])
    message = capsys.readouterr().err
    assert exc.value.code == 2
    assert str(report) in message
    assert f"Already written: {certificate}" in message
    assert read_certificate(certificate).strata[0].name == "One"
    assert report.read_bytes() == b"Existing report"
    assert set(tmp_path.iterdir()) == {plan, certificate, report}


def test_text_only_compare_does_not_render_html(tmp_path, capsys, monkeypatch):
    plan = plan_file(tmp_path, "One,5,2,0\n")
    other = plan_file(tmp_path, "One,5,3,0\n", filename="other.csv")

    def fail_if_called(*args, **kwargs):
        raise AssertionError("Text-only comparison rendered HTML")

    monkeypatch.setattr(cli, "render_report", fail_if_called)
    assert main(["compare", str(plan), str(other)]) == 0
    assert "Inspected: 3" in capsys.readouterr().out


def test_failure_to_stage_second_output_cleans_first_temporary_file(tmp_path, capsys):
    plan = plan_file(tmp_path, "One,5,2,0\n")
    certificate = tmp_path / "audit.json"
    certificate.write_bytes(b"Existing certificate")
    blocker = tmp_path / "blocked"
    blocker.write_bytes(b"Existing file")
    report = blocker / "audit.html"

    with pytest.raises(SystemExit) as exc:
        main(["audit", str(plan), "--certificate", str(certificate), "--report", str(report)])

    assert exc.value.code == 2
    assert f"Could not stage {report}" in capsys.readouterr().err
    assert certificate.read_bytes() == b"Existing certificate"
    assert set(tmp_path.iterdir()) == {plan, certificate, blocker}


def test_audit_rejects_output_hardlinked_to_its_input(tmp_path, capsys):
    plan = plan_file(tmp_path, "One,5,2,0\n")
    alias = tmp_path / "report.html"
    cli.os.link(plan, alias)
    original = plan.read_bytes()

    with pytest.raises(SystemExit) as exc:
        main(["audit", str(plan), "--report", str(alias)])

    assert exc.value.code == 2
    assert "distinct" in capsys.readouterr().err
    assert alias.samefile(plan)
    assert plan.read_bytes() == original


def test_compare_protects_the_plan_when_an_output_differs_only_by_case(tmp_path, capsys):
    plan = plan_file(tmp_path, "One,5,2,0\n", filename="Plan.csv")
    other = plan_file(tmp_path, "One,5,3,0\n", filename="other.csv")
    alias = tmp_path / "PLAN.CSV"
    original = plan.read_bytes()
    args = ["compare", str(plan), str(other), "--report", str(alias)]

    if alias.exists():
        with pytest.raises(SystemExit) as exc:
            main(args)
        assert exc.value.code == 2
        assert "distinct" in capsys.readouterr().err
    else:
        assert main(args) == 0
        assert alias.read_text(encoding="utf-8").startswith("<!doctype html>")
    assert plan.read_bytes() == original


def test_output_names_that_differ_in_case_follow_the_filesystem(tmp_path, capsys):
    plan = plan_file(tmp_path, "One,5,2,0\n")
    certificate = tmp_path / "audit.txt"
    report = tmp_path / "Audit.txt"
    probe = tmp_path / "Probe"
    probe.touch()
    insensitive = (tmp_path / "PROBE").exists()
    probe.unlink()
    args = ["audit", str(plan), "--certificate", str(certificate), "--report", str(report)]

    if insensitive:
        with pytest.raises(SystemExit) as exc:
            main(args)
        assert exc.value.code == 2
        assert "distinct" in capsys.readouterr().err
        assert set(tmp_path.iterdir()) == {plan}
    else:
        assert main(args) == 0
        assert read_certificate(certificate).upper.total == 3
        assert report.read_text(encoding="utf-8").startswith("<!doctype html>")


def test_existing_output_aliases_are_rejected_without_replacement(tmp_path, capsys):
    plan = plan_file(tmp_path, "One,5,2,0\n")
    certificate = tmp_path / "audit.json"
    report = tmp_path / "audit.html"
    certificate.write_bytes(b"Existing output")
    cli.os.link(certificate, report)

    with pytest.raises(SystemExit) as exc:
        main(["audit", str(plan), "--certificate", str(certificate), "--report", str(report)])

    assert exc.value.code == 2
    assert "distinct" in capsys.readouterr().err
    assert certificate.samefile(report)
    assert certificate.read_bytes() == b"Existing output"


def test_verify_accepts_and_prints_the_exact_risk_fraction(tmp_path, capsys):
    certificate = tmp_path / "audit.json"
    result = audit([Stratum("One", 5, 2)], Fraction(1, 3))
    certificate.write_text(certificate_text(result), encoding="utf-8")

    assert main(["verify", str(certificate), "--alpha", "2/6", "--details"]) == 0
    assert "exactly 1/3" in capsys.readouterr().out
    with pytest.raises(SystemExit) as exc:
        main(["verify", str(certificate), "--alpha", "1/2"])
    assert exc.value.code == 2
    assert "expected alpha" in capsys.readouterr().err


@pytest.mark.parametrize(
    "alpha", ["1/0", "1/1", "0/7", "3/2", "1 / 3", "1/" + "1" * 310, "0x1/0x0", "0x1/20"]
)
def test_verify_rejects_unbounded_or_invalid_rational_alpha(tmp_path, capsys, alpha):
    with pytest.raises(SystemExit) as exc:
        main(["verify", str(tmp_path / "missing.json"), "--alpha", alpha])
    assert exc.value.code == 2
    assert "alpha" in capsys.readouterr().err


def test_audit_labels_nominal_confidence_and_repeated_sample_coverage(tmp_path, capsys):
    plan = plan_file(tmp_path, "One,5,2,0\n")
    assert main(["audit", str(plan)]) == 0

    stdout = capsys.readouterr().out
    assert "95% nominal confidence" in stdout
    assert "repeated samples" not in stdout
    assert main(["audit", str(plan), "--details"]) == 0
    detailed = capsys.readouterr().out
    assert "repeated samples" in detailed and "full-lot bound" in detailed


@pytest.mark.parametrize(
    ("limit", "decision"),
    [("4", "support the exception limit"),
     ("3", "provide insufficient evidence for the exception limit"),
     ("10", "support the exception limit")],
)
def test_audit_applies_the_preset_tolerance(tmp_path, capsys, limit, decision):
    plan = plan_file(tmp_path, "Front,5,4,0\nBack,5,1,0\n")
    report = tmp_path / "audit.html"

    assert main(["audit", str(plan), "--tolerance-count", limit, "--report", str(report)]) == 0

    stdout = capsys.readouterr().out
    assert stdout.splitlines()[0] == f"Zero findings {decision}."
    assert f"Limit: {limit}" in stdout
    assert f"Open {report}." in stdout
    assert "worst-case miss probability" not in stdout
    assert "4 exceptions in Back, where 1 of 5 units were inspected" in stdout
    html = report.read_text(encoding="utf-8")
    assert f"Preset limit of {limit} exceptions" in html
    if limit == "3":
        assert "insufficient evidence" in html.lower()


def test_compare_applies_one_tolerance_to_both_plans(tmp_path, capsys):
    primary = plan_file(tmp_path, "Front,5,4,0\nBack,5,1,0\n")
    comparison = plan_file(tmp_path, "Front,5,3,0\nBack,5,2,0\n", filename="other.csv")
    report = tmp_path / "comparison.html"

    assert main(["compare", str(primary), str(comparison),
                 "--tolerance-count", "3", "--report", str(report)]) == 0

    stdout = capsys.readouterr().out
    assert "Zero findings provide insufficient evidence for the exception limit." in stdout
    assert "Zero findings support the exception limit." in stdout
    assert stdout.count("Limit: 3") == 2
    html = report.read_text(encoding="utf-8").lower()
    assert "at most 3 exceptions" in html
    assert "insufficient evidence" in html
    assert "supports tolerance" in html


@pytest.mark.parametrize(
    ("limit", "message"),
    [
        ("-1", "nonnegative integer"),
        ("2.5", "nonnegative integer"),
        ("11", "between zero and the lot size (10). received 11."),
    ],
)
def test_audit_rejects_invalid_tolerance_before_solving(tmp_path, capsys, monkeypatch, limit, message):
    plan = plan_file(tmp_path, "Front,5,4,0\nBack,5,1,0\n")

    def fail_if_called(*args, **kwargs):
        raise AssertionError("Invalid tolerance triggered the exact solver")

    monkeypatch.setattr(cli, "audit", fail_if_called)
    with pytest.raises(SystemExit) as exc:
        main(["audit", str(plan), "--tolerance-count", limit])

    assert exc.value.code == 2
    assert message in capsys.readouterr().err.lower()


@pytest.mark.parametrize(("tolerance", "risk", "exact", "decision"), [
    ("3", "20% (above alpha)", "1/5", "provide insufficient evidence for"),
    ("4", "4% (below alpha)", "1/25", "support"),
])
def test_assess_reports_preinspection_miss_risk(tmp_path, capsys, tolerance, risk, exact, decision):
    design = plan_file(tmp_path, "Front,5,4\nBack,5,1\n", "stratum,population,sample\n")

    args = ["assess", str(design), "--tolerance-count", tolerance]
    assert main(args) == 0

    stdout = capsys.readouterr().out
    assert "Planned sample: 5" in stdout
    assert stdout.startswith(f"Zero findings would {decision} the exception limit.")
    assert "Maximum miss probability" not in stdout

    assert main([*args, "--details"]) == 0
    stdout = capsys.readouterr().out
    assert f"Maximum miss probability: {risk}." in stdout
    assert "Worst-case placement at this count:" in stdout
    assert "  Front: " + ("0" if tolerance == "3" else "1") in stdout
    assert "  Back: 4" in stdout
    assert "Exact maximum miss probability" not in stdout
    assert main([*args, "--exact-risk"]) == 0
    assert f"Exact maximum miss probability: {exact}." in capsys.readouterr().out


def test_assess_handles_full_lot_tolerance_without_calling_the_solver(tmp_path, capsys, monkeypatch):
    design = plan_file(tmp_path, "One,5,2\n", "stratum,population,sample\n")

    def fail_if_called(*args, **kwargs):
        raise AssertionError("The full-lot tolerance has no unacceptable total")

    monkeypatch.setattr(core, "_allocation", fail_if_called)
    args = ["assess", str(design), "--tolerance-count", "5"]
    assert main([*args, "--details"]) == 0
    assert "No unacceptable total" in capsys.readouterr().out
    assert main([*args, "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["first_unacceptable"] is payload["maximum_miss_probability"] is None
    assert payload["worst_case_allocation"] is None
    assert payload["zero_findings_support_tolerance"] is True


def test_assess_equality_at_the_risk_threshold_supports_tolerance(tmp_path, capsys):
    design = plan_file(tmp_path, "One,5,1\n", "stratum,population,sample\n")
    assert main(["assess", str(design), "--alpha", "0.2", "--tolerance-count", "3", "--details"]) == 0
    stdout = capsys.readouterr().out
    assert "20% (equals alpha)" in stdout
    assert "Zero findings would support the exception limit." in stdout


def test_assess_keeps_default_output_compact_for_large_fractions(tmp_path, capsys):
    design = plan_file(tmp_path, "One,10000,5000\n", "stratum,population,sample\n")
    args = ["assess", str(design), "--tolerance-count", "1999"]

    assert main(args) == 0
    stdout = capsys.readouterr().out
    assert len(stdout.replace(str(design), design.name)) < 450
    assert "Maximum miss probability" not in stdout
    assert main([*args, "--details"]) == 0
    stdout = capsys.readouterr().out
    assert "Maximum miss probability: <0.000001% (below alpha)." in stdout

    assert main([*args, "--json"]) == 0
    exact = json.loads(capsys.readouterr().out)["maximum_miss_probability"]
    numerator, denominator = (int(component, 16) for component in exact.split("/"))
    assert Fraction(numerator, denominator) == Fraction(comb(8000, 5000), comb(10000, 5000))


def test_assess_compares_designs_with_distinct_budgets_and_reordered_rows(tmp_path, capsys):
    header = "stratum,population,sample\n"
    uneven = plan_file(tmp_path, "Front,5,4\nBack,5,1\n", header)
    larger = plan_file(tmp_path, "Back,5,2\nFront,5,4\n", header, filename="larger.csv")
    args = ["assess", str(uneven), str(larger), "--alpha", "0.15", "--tolerance-count", "3"]

    assert main(args) == 0
    first, second = capsys.readouterr().out.split("\n\n")
    assert "Plan A" in first and "Planned sample: 5" in first
    assert "Plan B" in second and "Planned sample: 6" in second

    assert main([*args, "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["primary"] == {
        "plan_id": "A",
        "population": 10,
        "sample": 5,
        "alpha": "3/20",
        "tolerance_count": 3,
        "first_unacceptable": 4,
        "maximum_miss_probability": "1/5",
        "worst_case_allocation": [
            {"stratum": "Front", "exceptions": 0},
            {"stratum": "Back", "exceptions": 4},
        ],
        "zero_findings_support_tolerance": False,
    }
    assert payload["comparison"] == {
        **payload["primary"],
        "plan_id": "B",
        "sample": 6,
        "maximum_miss_probability": "1/50",
        "worst_case_allocation": [
            {"stratum": "Back", "exceptions": 3},
            {"stratum": "Front", "exceptions": 1},
        ],
        "zero_findings_support_tolerance": True,
    }


def test_warehouse_design_examples_match_the_shipped_inspection_plans():
    root = Path(__file__).parent.parent
    for layout in ("uneven", "balanced"):
        name = f"warehouse-{layout}.csv"
        design = cli.read_design_file(root / "examples" / name)
        plan = cli.read_plan_file(root / "src" / "lotbound" / "data" / name)
        assert design == plan


def test_assess_checks_both_populations_before_solving(tmp_path, capsys, monkeypatch):
    header = "stratum,population,sample\n"
    primary = plan_file(tmp_path, "One,5,2\n", header)
    comparison = plan_file(tmp_path, "One,6,2\n", header, filename="other.csv")

    def fail_if_called(*args, **kwargs):
        raise AssertionError("Compared unmatched populations")

    monkeypatch.setattr(cli, "assess", fail_if_called)
    with pytest.raises(SystemExit) as exc:
        main(["assess", str(primary), str(comparison), "--tolerance-count", "3"])
    assert exc.value.code == 2
    error = capsys.readouterr().err
    assert "same strata, populations" in error
    assert primary.name in error and comparison.name in error
    assert "'One'" in error and "column 'population'" in error
    assert "5 in the first input, 6 in the second" in error


def test_assess_rejects_an_observation_csv(tmp_path, capsys):
    plan = plan_file(tmp_path, "One,5,2,0\n")
    with pytest.raises(SystemExit) as exc:
        main(["assess", str(plan), "--tolerance-count", "3"])
    assert exc.value.code == 2
    assert "CSV header" in capsys.readouterr().err


def test_compare_points_design_users_to_assess(tmp_path, capsys):
    header = "stratum,population,sample\n"
    first = plan_file(tmp_path, "Front,5,2\n", header, filename="first-design.csv")
    second = plan_file(tmp_path, "Front,5,3\n", header, filename="second-design.csv")

    with pytest.raises(SystemExit) as exc:
        main(["compare", str(first), str(second), "--tolerance-count", "3"])

    assert exc.value.code == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert f"{first}: CSV header at line 1, column 'exceptions': missing required header." in captured.err
    assert "use 'lotbound assess' with --tolerance-count" in captured.err
    assert "add the recorded 'exceptions' counts" in captured.err


def test_compare_json_and_html_use_the_explicit_labels(tmp_path, capsys):
    plan = plan_file(tmp_path, "Front,5,4,0\nBack,5,1,0\n")
    other = plan_file(tmp_path, "Front,5,3,0\nBack,5,2,0\n", filename="other.csv")
    report = tmp_path / "report.html"
    assert main(["compare", str(plan), str(other), "--json", "--report", str(report),
                 "--primary-label", "Preset <A>", "--comparison-label", "Preset B",
                 "--tolerance-count", "3"]) == 0

    payload = json.loads(capsys.readouterr().out)
    assert payload["primary"]["plan_id"] == "A"
    assert payload["primary"]["label"] == "Preset <A>"
    assert payload["primary"]["tolerance_count"] == payload["comparison"]["tolerance_count"] == 3
    assert payload["primary"]["tolerance_met"] is False
    assert payload["comparison"]["plan_id"] == "B"
    assert payload["comparison"]["label"] == "Preset B"
    assert payload["comparison"]["tolerance_met"] is True
    html = report.read_text(encoding="utf-8")
    assert "Preset &lt;A&gt;" in html and "Preset B" in html
    assert str(plan) not in html and str(other) not in html


def test_compare_disambiguates_identical_custom_labels_in_text(tmp_path, capsys):
    plan = plan_file(tmp_path, "One,5,2,0\n")
    more_sampled = plan_file(tmp_path, "One,5,3,0\n", filename="other.csv")

    assert main(["compare", str(plan), str(more_sampled), "--tolerance-count", "2",
                 "--primary-label", "Warehouse", "--comparison-label", "Warehouse"]) == 0

    first, second = capsys.readouterr().out.split("\n\n")
    assert "Plan A: Warehouse" in first and "insufficient evidence" in first
    assert "Plan B: Warehouse" in second and "support the exception limit" in second


def test_verify_can_evaluate_a_recorded_tolerance(tmp_path, capsys):
    certificate = tmp_path / "audit.json"
    result = audit([Stratum("One", 5, 2)])
    certificate.write_text(certificate_text(result), encoding="utf-8")

    assert main(["verify", str(certificate), "--tolerance-count", "3"]) == 0
    assert "Zero findings support the exception limit." in capsys.readouterr().out
    assert main(["verify", str(certificate), "--tolerance-count", "2"]) == 0
    assert "Zero findings provide insufficient evidence for the exception limit." in capsys.readouterr().out


@pytest.mark.parametrize(("limit", "met"), [(None, None), (4, True), (3, False)])
def test_verify_json_agrees_with_audit_summary(tmp_path, capsys, limit, met):
    plan = plan_file(tmp_path, "Front,5,4,0\nBack,5,1,0\n")
    certificate = tmp_path / "certificate.json"
    tolerance = ["--tolerance-count", str(limit)] if limit is not None else []

    assert main(["audit", str(plan), "--json", "--certificate", str(certificate), *tolerance]) == 0
    audit_summary = json.loads(capsys.readouterr().out)
    assert audit_summary["upper_bound"] == 4
    assert audit_summary["first_excluded"] == 5
    assert audit_summary["alpha"] == "1/20"
    assert audit_summary["tolerance_count"] == limit
    assert audit_summary["tolerance_met"] is met
    record = json.loads(certificate.read_text(encoding="utf-8"))
    assert record["schema_version"] == (1 if limit is None else 2)
    assert record.get("tolerance_count") == limit

    assert main(["verify", str(certificate), "--plan", str(plan), "--alpha", "1/20",
                 "--json", *tolerance]) == 0
    verify_summary = json.loads(capsys.readouterr().out)
    assert verify_summary == {"certificate_valid": True, **audit_summary}


def test_audit_bundle_embeds_the_tolerance_in_one_verifiable_record(tmp_path, capsys):
    plan = plan_file(tmp_path, "Front,5,4,0\nBack,5,1,0\n")
    bundle = tmp_path / "inspection"
    assert main(["audit", str(plan), "--output-dir", str(bundle), "--tolerance-count", "3"]) == 0
    assert {path.name for path in bundle.iterdir()} == {"certificate.json", "report.html"}
    assert "insufficient evidence" in (bundle / "report.html").read_text(encoding="utf-8").lower()
    capsys.readouterr()

    certificate = bundle / "certificate.json"
    args = ["verify", str(certificate), "--plan", str(plan), "--json"]
    assert main(args) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["certificate_valid"] is True
    assert summary["tolerance_count"] == 3
    assert summary["tolerance_met"] is False

    with pytest.raises(SystemExit) as exc:
        main([*args, "--tolerance-count", "4"])
    assert exc.value.code == 2
    assert "differs from the certificate's recorded tolerance" in capsys.readouterr().err


def test_audit_rerun_explains_how_to_choose_a_new_output_directory(tmp_path, capsys):
    plan = plan_file(tmp_path, "One,5,2,0\n")
    bundle = tmp_path / "inspection"
    assert main(["audit", str(plan), "--output-dir", str(bundle)]) == 0
    before = {path.name: path.read_bytes() for path in bundle.iterdir()}
    assert set(before) == {"certificate.json", "report.html"}

    with pytest.raises(SystemExit) as exc:
        main(["audit", str(plan), "--output-dir", str(bundle), "--tolerance-count", "2"])
    assert exc.value.code == 2
    error = capsys.readouterr().err
    assert f"Audit output directory already exists: {bundle}. Choose a new --output-dir path." in error
    assert "[Errno" not in error
    assert {path.name: path.read_bytes() for path in bundle.iterdir()} == before


def test_individual_certificate_and_bundle_use_the_same_record(tmp_path, capsys):
    plan = plan_file(tmp_path, "One,5,2,0\n")
    certificate = tmp_path / "audit.json"
    bundle = tmp_path / "inspection"
    args = ["audit", str(plan), "--tolerance-count", "3"]
    assert main([*args, "--certificate", str(certificate)]) == 0
    assert main([*args, "--output-dir", str(bundle)]) == 0
    assert certificate.read_bytes() == (bundle / "certificate.json").read_bytes()
    capsys.readouterr()
    assert main(["verify", str(certificate)]) == 0
    assert "Zero findings support the exception limit." in capsys.readouterr().out


def test_audit_rejects_mix_of_bundle_and_individual_destinations(tmp_path, capsys):
    plan = plan_file(tmp_path, "One,5,2,0\n")
    bundle = tmp_path / "inspection"
    report = tmp_path / "individual.html"

    with pytest.raises(SystemExit) as exc:
        main(["audit", str(plan), "--output-dir", str(bundle), "--report", str(report)])
    assert exc.value.code == 2
    assert "--output-dir cannot be combined" in capsys.readouterr().err
    assert not bundle.exists() and not report.exists()


@pytest.mark.parametrize(("denominator", "expected"), [
    (10**20 + 1, f"1/{10**20 + 1}"),
    (2**1100, f"0x1/{2**1100:#x}"),
], ids=["decimal", "hexadecimal"])
def test_verify_round_trips_its_printed_exact_risk(tmp_path, capsys, denominator, expected):
    certificate = tmp_path / "audit.json"
    result = audit([Stratum("One", 5, 2)], Fraction(1, denominator))
    certificate.write_text(certificate_text(result), encoding="utf-8")

    assert main(["verify", str(certificate), "--details"]) == 0
    printed = capsys.readouterr().out.split("(exactly ", 1)[1].split(").", 1)[0]
    assert printed == expected
    assert main(["verify", str(certificate), "--alpha", printed]) == 0


def test_verify_reads_an_exact_alpha_file_larger_than_a_command_argument(tmp_path, capsys):
    denominator = 2**1_200_000
    alpha = Fraction(1, denominator)
    certificate = tmp_path / "audit.json"
    certificate.write_text(certificate_text(audit([Stratum("One", 5, 5)], alpha)), encoding="utf-8")
    threshold = tmp_path / "threshold.txt"
    fraction = f"0x1/{denominator:#x}"
    threshold.write_text(f"{fraction}\n", encoding="utf-8")
    assert threshold.stat().st_size > 256 * 1024

    args = ["verify", str(certificate), "--alpha-file", str(threshold), "--json"]
    assert main(args) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["certificate_valid"] is True
    assert payload["alpha"] == fraction

    threshold.write_text("1/20\n", encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        main(args)
    assert exc.value.code == 2
    captured = capsys.readouterr()
    assert "expected alpha" in captured.err and threshold.name in captured.err
    assert captured.out == "" and len(captured.err) < 2_000


@pytest.mark.parametrize(
    ("content", "message"),
    [(b"0.05\n0.06\n", "decimal"), (b"\xff", "UTF-8"), (b" " * (2 * 1024 * 1024 + 1), "byte limit")],
    ids=["two-values", "invalid-utf8", "over-limit"],
)
def test_verify_rejects_invalid_alpha_files_before_reading_the_certificate(tmp_path, capsys, content, message):
    threshold = tmp_path / "threshold.txt"
    threshold.write_bytes(content)
    with pytest.raises(SystemExit) as exc:
        main(["verify", str(tmp_path / "missing.json"), "--alpha-file", str(threshold)])

    assert exc.value.code == 2
    error = capsys.readouterr().err
    assert threshold.name in error and message.lower() in error.lower()


def test_verify_rejects_both_expected_alpha_sources(tmp_path, capsys):
    with pytest.raises(SystemExit) as exc:
        main(["verify", str(tmp_path / "audit.json"), "--alpha", "0.05",
              "--alpha-file", str(tmp_path / "threshold.txt")])
    assert exc.value.code == 2
    assert "not allowed with argument --alpha" in capsys.readouterr().err


def test_json_uses_null_for_an_absent_excluded_count(tmp_path, capsys):
    plan = plan_file(tmp_path, "Whole lot,5,0,0\n")
    assert main(["audit", str(plan), "--json", "--tolerance-count", "5"]) == 0

    payload = json.loads(capsys.readouterr().out)
    assert payload["upper_bound"] == 5
    assert payload["first_excluded"] is payload["first_excluded_miss_probability"] is None
    assert payload["tolerance_met"] is True


def test_text_only_compare_rejects_an_invalid_label(tmp_path, capsys):
    plan = plan_file(tmp_path, "One,5,2,0\n")
    other = plan_file(tmp_path, "One,5,3,0\n", filename="other.csv")

    with pytest.raises(SystemExit) as exc:
        main(["compare", str(plan), str(other), "--primary-label", " untrimmed "])

    assert exc.value.code == 2
    assert "Plan labels must be trimmed" in capsys.readouterr().err
