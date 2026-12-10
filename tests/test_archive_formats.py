import json
from dataclasses import replace
from fractions import Fraction
from html import escape

import pytest

from lotbound import exchange
from lotbound.core import Stratum, audit
from lotbound.report import render_report


def inspection_record():
    return exchange.ArchiveRecord(
        receipt_no="RCV-00047",
        part_no="00482",
        inspection_item="Pin height <script>&",
        inspection_date="2026-12-10",
        measurement_unit="mm",
        checklist_file="pallet checklist.csv",
        checklist_sha256="12" * 32,
        draw_seed="20261210",
        design_file="design.csv",
        results_file="results.csv",
    )


def test_archived_certificate_round_trips_exact_result_and_all_inspection_fields(tmp_path):
    result = audit([Stratum("Pallet 1", 5, 2)])
    archive = inspection_record()
    text = exchange.certificate_text(result, 3, archive=archive)
    payload = json.loads(text)
    assert payload["schema_version"] == 3
    assert payload["tolerance_count"] == 3
    assert payload["inspection"] == vars(archive)

    path = tmp_path / "certificate.json"
    path.write_text(text, encoding="utf-8")
    verified, tolerance = exchange.read_audit_record(path)
    assert tolerance == 3
    # With three exceptions only one of the ten possible two-unit draws misses all
    # exceptions. With four exceptions even that draw is impossible.
    assert (verified.upper.total, verified.upper.probability) == (3, Fraction(1, 10))
    assert (verified.first_excluded.total, verified.first_excluded.probability) == (4, Fraction(0))
    assert exchange.read_certificate(path) == result


@pytest.mark.parametrize(("field", "value", "message"), [
    ("inspection_date", "2026-02-29", "Inspection Date"),
    ("inspection_date", "20261210", "Inspection Date"),
    ("measurement_unit", "", "Measurement Unit"),
    ("checklist_file", "parent/checklist.csv", "Checklist File"),
    ("checklist_sha256", "ab", "Checklist SHA-256"),
    ("draw_seed", "020261210", "Draw Seed"),
    ("draw_seed", 20261210, "Draw Seed"),
])
def test_archived_certificate_rejects_invalid_metadata(tmp_path, field, value, message):
    result = audit([Stratum("Pallet 1", 5, 2)])
    payload = json.loads(exchange.certificate_text(result, 3, archive=inspection_record()))
    payload["inspection"][field] = value
    path = tmp_path / "certificate.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        exchange.read_audit_record(path)


@pytest.mark.parametrize("field", ["inspection", "tolerance_count", "receipt_no"])
def test_archived_certificate_requires_all_its_fields(tmp_path, field):
    result = audit([Stratum("Pallet 1", 5, 2)])
    payload = json.loads(exchange.certificate_text(result, 3, archive=inspection_record()))
    if field == "receipt_no":
        del payload["inspection"][field]
    else:
        del payload[field]
    path = tmp_path / "certificate.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid certificate fields"):
        exchange.read_audit_record(path)


def test_archived_certificate_requires_a_preset_tolerance():
    result = audit([Stratum("Pallet 1", 5, 2)])
    with pytest.raises(ValueError, match="preset tolerance"):
        exchange.certificate_text(result, archive=inspection_record())


def test_archived_report_puts_decision_and_labeled_bound_before_inspection_fields():
    result = audit([Stratum("Pallet 1", 5, 2)])
    archive = replace(inspection_record(), receipt_no="RCV-<00047>", draw_seed="-7")
    html = render_report(result, tolerance=3, archive=archive)
    bound_heading = "<h2>Upper bound on exceptions</h2>"
    bound_number = '<strong class="big-number">3</strong>'
    heading = '<h2 id="inspection-heading">Inspection record</h2>'
    assert bound_heading in html
    assert html.index("Supports the exception limit") < html.index(bound_heading)
    assert html.index(bound_heading) < html.index(bound_number) < html.index(heading)
    assert html.count("Upper bound on exceptions") == 1
    assert '<th scope="col">Exceptions at bound</th>' in html
    assert heading not in render_report(result, tolerance=3)
    assert "<script>" not in html
    for field, label in exchange.ARCHIVE_LABELS:
        assert f"<dt>{label}</dt><dd><bdi>{escape(getattr(archive, field))}</bdi></dd>" in html


def test_inspection_csv_reader_can_collapse_internal_header_spaces(tmp_path):
    path = tmp_path / "record.csv"
    path.write_text("\ufeff\n RECEIPT  NO , Inspection\tDate\n B-007 , 12/10/2026\n", encoding="utf-8")
    columns = ("receipt no", "inspection date")
    with pytest.raises(ValueError, match="missing required header"):
        list(exchange.read_unit_rows(path, columns))

    row, = exchange.read_unit_rows(path, columns, collapse_header_spaces=True)
    assert row.values == {"receipt no": "B-007", "inspection date": "12/10/2026"}
    assert row.location("inspection date").line == 3
    assert row.location("inspection date").column == 2
