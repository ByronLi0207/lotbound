import pytest

from lotbound import Stratum, exchange


def test_population_export_handles_bom_crlf_grouping_and_reordered_headers(tmp_path):
    path = tmp_path / "inventory.csv"
    path.write_bytes(
        b'\xef\xbb\xbf\r\n  \r\n POPULATION , Warehouse ,sTrAtUm\r\n'
        b'"1,250",West,Receiving\r\n\r\n   \r\n230,East,"Reserve, bulk"\r\n'
    )

    assert exchange.read_population_file(path) == (
        Stratum("Receiving", 1250, 0),
        Stratum("Reserve, bulk", 230, 0),
    )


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
        exchange.read_population_file(path)

    assert str(path) in str(error.value)
    assert location in str(error.value)
    assert detail in str(error.value)
