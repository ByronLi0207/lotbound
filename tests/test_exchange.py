import json
from fractions import Fraction
from io import StringIO

import pytest

from lotbound.core import MAX_STRATA, Stratum, audit
from lotbound.exchange import (
    certificate_text,
    read_certificate,
    read_design,
    read_design_file,
    read_observations_file,
    read_plan,
    read_plan_file,
    read_population_file,
)


HEADER = "stratum,population,sample,exceptions\n"
DESIGN_HEADER = "stratum,population,sample\n"


def read_rows(rows):
    return read_plan(StringIO(HEADER + rows, newline=""))


@pytest.mark.parametrize("limit", [None, False, -1, 1.0, 6])
def test_certificate_rejects_invalid_embedded_tolerance(tmp_path, limit):
    result = audit([Stratum("Receiving", 5, 2)])
    record = json.loads(certificate_text(result, 4))
    record["tolerance_count"] = limit
    path = tmp_path / "certificate.json"
    path.write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(ValueError, match="Tolerance must be an integer count"):
        read_certificate(path)


def test_duplicate_names_report_both_physical_record_start_lines():
    rows = '\n" Front\n",5,2,0\n\nFront ,4,1,0\n'
    with pytest.raises(ValueError) as error:
        read_rows(rows)
    message = str(error.value)
    assert "CSV line 6" in message
    assert "duplicate stratum name 'Front'" in message
    assert "line 3" in message


@pytest.mark.parametrize(
    ("row", "reason"),
    [
        ("Zero,0,0,0\n", "positive integer"),
        ("Oversampled,3,4,0\n", "sample"),
        ("   ,5,1,0\n", "stratum name"),
        ('"Two\nlines",5,1,0\n', "stratum names"),
        ("x" * 65 + ",5,1,0\n", "stratum names"),
    ],
)
def test_out_of_range_counts_and_invalid_names_report_line_start(row, reason):
    with pytest.raises(ValueError, match=f"CSV line 4, column [123].*{reason}"):
        read_rows("Valid,6,1,0\n\n" + row)


def test_earlier_invalid_row_is_reported_before_a_later_syntax_error():
    with pytest.raises(ValueError, match="CSV line 2, column 2.*positive integer"):
        read_rows('Zero,0,0,0\n"unterminated\n')


def test_header_only_plan_requires_a_stratum():
    with pytest.raises(ValueError, match="expected at least one data row"):
        read_rows("\n")


@pytest.mark.parametrize("count", ["0,200", "0,125", "01,250", "1,25", "12,34,567", "1,2500"])
def test_observations_reject_malformed_thousands_groups(tmp_path, count):
    path = tmp_path / "dec.csv"
    path.write_text(HEADER + f'Dock,20000,"{count}",0\n', encoding="utf-8")

    with pytest.raises(ValueError) as error:
        read_observations_file(path)

    message = str(error.value)
    assert f"{path}: CSV line 2, column 3 ('sample')" in message
    assert "integer" in message
    assert "Use digits without commas" in message
    assert '"1,250"' in message


@pytest.mark.parametrize(
    ("count", "expected"),
    [("1,250", 1_250), ("12,480", 12_480), ("+1,250", 1_250), ("1,250.00", 1_250), ("500.0", 500)],
)
def test_observations_read_exported_counts_exactly(tmp_path, count, expected):
    path = tmp_path / "grouped.csv"
    path.write_text(HEADER + f'Dock,20000,"{count}",0\n', encoding="utf-8")

    assert read_observations_file(path) == ((Stratum("Dock", 20_000, expected),), 0)


@pytest.mark.parametrize("fraction", ["5", "0000000000000001"])
def test_observations_reject_fractional_count_without_rounding(tmp_path, fraction):
    path = tmp_path / "fractional.csv"
    path.write_text(HEADER + f'Dock,20000,"1,250.{fraction}",0\n', encoding="utf-8")

    with pytest.raises(ValueError) as error:
        read_observations_file(path)

    message = str(error.value)
    assert f"{path}: CSV line 2, column 3 ('sample')" in message
    assert f"1250.{fraction}" in message
    assert "whole" in message


def test_observations_reject_negative_grouped_exceptions_before_summing(tmp_path):
    path = tmp_path / "negative.csv"
    path.write_text(HEADER + 'Dock,5000,1500,"1,250"\nReserve,5000,1500,"-1,250"\n', encoding="utf-8")

    with pytest.raises(ValueError) as error:
        read_observations_file(path)

    message = str(error.value)
    assert f"{path}: CSV line 3, column 4 ('exceptions')" in message
    assert "nonnegative" in message


def test_design_can_read_a_bom_and_quoted_fields_from_a_text_stream():
    text = '\ufeff"stratum",population,sample\r\n" North, loading ", 10,2\r\n\r\nStaging,25,0\r\n'
    assert read_design(StringIO(text, newline="")) == (
        Stratum("North, loading", 10, 2), Stratum("Staging", 25, 0)
    )


@pytest.mark.parametrize("reader", [read_population_file, read_design_file, read_plan_file])
def test_spreadsheet_export_keeps_only_the_named_inspection_columns(tmp_path, reader):
    observed = reader is read_plan_file
    header = " Shift , SaMple , Stratum ,POPULATION " + (", Exceptions " if observed else "")
    suffix = ",0" if observed else ""
    records = [
        "",
        "  ",
        header,
        'Day, "1,200",Receiving,"24,000"' + suffix,
        "",
        "   ",
        'Night, 450," Reserve, bulk ","16,000"' + suffix,
    ]
    path = tmp_path / "spreadsheet.csv"
    path.write_bytes(("\r\n".join(records) + "\r\n").encode("utf-8-sig"))

    samples = (0, 0) if reader is read_population_file else (1_200, 450)
    assert reader(path) == (
        Stratum("Receiving", 24_000, samples[0]),
        Stratum("Reserve, bulk", 16_000, samples[1]),
    )


@pytest.mark.parametrize(
    ("row", "column", "detail"),
    [
        ("Returns,12000,,0\n", "3 ('sample')", "missing field"),
        ("Returns,12000,500\n", "4 ('exceptions')", "missing field"),
        ("Returns,12000,500.5,0\n", "3 ('sample')", "nonnegative integer"),
        ("Returns,12000,13000,0\n", "3 ('sample')", "between zero and its population"),
        ("Returns,12000,500,1\n", "4 ('exceptions')", "zero exceptions"),
        ("Returns,12,000,500,0\n", "5", 'double quotes'),
    ],
)
def test_plan_errors_name_the_field_and_correction(row, column, detail):
    with pytest.raises(ValueError) as error:
        read_rows("Receiving,24000,1200,0\n\n" + row)

    message = str(error.value)
    assert "CSV line 4," in message
    assert f"column {column}" in message
    assert detail in message


def test_invalid_count_after_multiline_metadata_keeps_the_physical_line_number():
    text = 'stratum,population,notes,sample,exceptions\nA,5,"First\nshift",2,0\nB,7,Second,,0\n'
    with pytest.raises(ValueError, match=r"CSV line 4, column 4 \('sample'\): missing field"):
        read_plan(StringIO(text, newline=""))


def test_unclosed_quote_identifies_the_start_of_the_record():
    text = HEADER + 'First,12,4,0\n\n"Reserve,12,4,0\nLast,4,1,0\n'
    with pytest.raises(ValueError, match=r"line 4 \(read through line 5\).*matching double quotes"):
        read_plan(StringIO(text, newline=""))


@pytest.mark.parametrize(
    ("header", "column", "detail"),
    [
        ("stratum,population,sample, Population ", "4 ('population')", "duplicate"),
        ("stratum,populatoin,sample", "'population'", "missing"),
        ("exceptions,stratum,population,sample", "1 ('exceptions')", "remove"),
    ],
)
def test_design_header_errors_name_the_column_to_fix(header, column, detail):
    with pytest.raises(ValueError) as error:
        read_design(StringIO("\n" + header + "\n", newline=""))

    message = str(error.value)
    assert f"line 2, column {column}" in message
    assert detail in message


def test_design_rejects_repeated_boms(tmp_path):
    path = tmp_path / "design.csv"
    path.write_bytes(("\ufeff" + DESIGN_HEADER + "First,5,2\n").encode("utf-8-sig"))
    with pytest.raises(ValueError, match="CSV header"):
        read_design_file(path)


@pytest.mark.parametrize(
    ("rows", "message"),
    [
        ("\n", "expected at least one data row"),
        ('\n"Unterminated,5,2\n', "Invalid CSV at line 3"),
        ("\nExtra,5,2,0\n", "CSV line 3, column 4: unexpected field"),
        ("\nOversampled,1,2\n", "CSV line 3, column 3.*sample"),
        ('\n" Front\n",5,2\n\nFront ,4,1\n', "CSV line 6, column 1.*duplicate stratum name.*line 3"),
    ],
)
def test_design_reports_blank_and_invalid_records_with_physical_lines(rows, message):
    with pytest.raises(ValueError, match=message):
        read_design(StringIO(DESIGN_HEADER + rows, newline=""))


@pytest.mark.parametrize(
    ("reader", "header", "suffix"), [(read_design, DESIGN_HEADER, ""), (read_plan, HEADER, ",0")]
)
def test_design_and_plan_have_the_same_population_and_stratum_limits(reader, header, suffix):
    rows = f"First,999999,0{suffix}\n\nSecond,2,0{suffix}\n"
    with pytest.raises(ValueError, match="CSV line 4, column 2.*total population"):
        reader(StringIO(header + rows, newline=""))
    rows = "\n".join(f"Row{index},1,0{suffix}\n" for index in range(MAX_STRATA + 1))
    with pytest.raises(ValueError, match=f"CSV line {2 + 2 * MAX_STRATA}, column 1.*{MAX_STRATA}"):
        reader(StringIO(header + rows, newline=""))


@pytest.mark.parametrize(
    ("reader", "header", "row"),
    [(read_design_file, DESIGN_HEADER, "East,12,4\n"), (read_plan_file, HEADER, "East,12,4,0\n")],
)
def test_design_and_plan_report_utf8_and_byte_limit_errors_with_the_path(tmp_path, reader, header, row):
    path = tmp_path / "input.csv"
    text = (header + row).encode("utf-8-sig")
    path.write_bytes(text + b"\xff")
    with pytest.raises(UnicodeDecodeError, match="invalid start byte") as decode_error:
        reader(path)
    assert str(path) in str(decode_error.value)

    data = text + b"\n" * (128 * 1024 - len(text))
    path.write_bytes(data)
    assert reader(path) == (Stratum("East", 12, 4),)
    path.write_bytes(data + b"\n")
    with pytest.raises(ValueError, match="131,072-byte limit") as size_error:
        reader(path)
    assert str(path) in str(size_error.value)


def test_design_and_observed_plan_formats_are_not_interchangeable():
    with pytest.raises(ValueError, match="column 4.*exceptions.*remove this column for assess"):
        read_design(StringIO(HEADER + "First,5,2,0\n", newline=""))
    with pytest.raises(ValueError, match="column 'exceptions': missing required header"):
        read_plan(StringIO(DESIGN_HEADER + "First,5,2\n", newline=""))


@pytest.mark.parametrize(
    "content, location, detail",
    [
        ("\nstratum,warehouse\nA,East\n", "line 2, column 'population'", "missing"),
        ("stratum,population\nA,\n", "line 2, column 2 ('population')", "missing field"),
        ("stratum,population\n\nA\n", "line 3, column 2 ('population')", "missing"),
        ("stratum,population\nA,1,250\n", "line 2, column 3", "quote"),
        ('population,stratum\n"12,50",A\n', "line 2, column 1 ('population')", "positive integer"),
        ("population,stratum\n0,A\n", "line 2, column 1 ('population')", "positive integer"),
        ("stratum,population, Population \n", "line 1, column 3", "duplicate"),
        ("stratum,population\n", "line 2, column 'stratum'", "at least one"),
        ("stratum,population\nA,500\nA,500\n", "line 3", "first appeared on line 2"),
        ("population,stratum\n500,\n", "line 2, column 2 ('stratum')", "missing field"),
        ('stratum,population\nA,"1,000,001"\n', "line 2", "total population"),
    ],
)
def test_population_errors_identify_the_input_location(tmp_path, content, location, detail):
    path = tmp_path / "inventory.csv"
    path.write_text(content, encoding="utf-8")

    with pytest.raises(ValueError) as error:
        read_population_file(path)

    assert str(path) in str(error.value)
    assert location in str(error.value)
    assert detail in str(error.value)


@pytest.mark.parametrize("offset", [-1, 0, 1])
def test_certificate_writer_and_reader_share_the_byte_limit(tmp_path, offset):
    strata = (Stratum("Caf\u00e9", 1, 1),)
    small_result = audit(strata, Fraction(1, 16))
    small_size = len(certificate_text(small_result).encode("utf-8"))
    limit = 2 * 1024 * 1024
    # In a census the threshold changes only the two-digit hexadecimal denominator.
    result = audit(strata, Fraction(1, 16 << (4 * (limit - small_size + offset))))
    assert result.upper.total == 0
    assert result.first_excluded.probability == 0

    if offset > 0:
        with pytest.raises(ValueError, match="Certificate exceeds the 2,097,152-byte limit"):
            certificate_text(result)
    else:
        path = tmp_path / "audit.json"
        data = certificate_text(result).encode("utf-8")
        assert len(data) == limit + offset
        path.write_bytes(data)
        assert read_certificate(path) == result
        if offset == 0:
            path.write_bytes(data + b"\n")
            with pytest.raises(ValueError, match="2,097,152-byte limit"):
                read_certificate(path)
