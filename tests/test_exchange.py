from fractions import Fraction
from io import StringIO

import pytest

from lotbound.core import MAX_STRATA, Stratum, audit
from lotbound.exchange import certificate_text, read_certificate, read_plan, read_plan_file


HEADER = "stratum,population,sample,exceptions\n"


def read_rows(rows):
    return read_plan(StringIO(HEADER + rows, newline=""))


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
        ("   ,5,1,0\n", "stratum names"),
        ('"Two\nlines",5,1,0\n', "stratum names"),
        ("x" * 65 + ",5,1,0\n", "stratum names"),
    ],
)
def test_out_of_range_counts_and_invalid_names_report_line_start(row, reason):
    with pytest.raises(ValueError, match=f"CSV line 4: .*{reason}"):
        read_rows("Valid,6,1,0\n\n" + row)


def test_earlier_invalid_row_is_reported_before_a_later_syntax_error():
    with pytest.raises(ValueError, match="CSV line 2: .*positive integer"):
        read_rows('Zero,0,0,0\n"unterminated\n')


def test_plan_limits_report_the_physical_line_that_exceeds_the_limit():
    with pytest.raises(ValueError, match="CSV line 4: .*total population"):
        read_rows("First,999999,0,0\n\nSecond,2,0,0\nThird,3,0,0\n")

    rows = "\n".join(f"Row{index},1,0,0\n" for index in range(MAX_STRATA + 1))
    with pytest.raises(ValueError, match=f"CSV line {2 + 2 * MAX_STRATA}: .*{MAX_STRATA}"):
        read_rows(rows)


def test_header_only_plan_requires_a_stratum():
    with pytest.raises(ValueError, match="strata"):
        read_rows("\n")


def test_reading_file_preserves_csv_normalization(tmp_path):
    path = tmp_path / "plan.csv"
    text = HEADER + '" North, loading ",10, 2,0\n\nStaging,25,0,0\n'
    path.write_bytes(text.replace("\n", "\r\n").encode("utf-8-sig"))
    assert read_plan_file(path) == (Stratum("North, loading", 10, 2), Stratum("Staging", 25, 0))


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
