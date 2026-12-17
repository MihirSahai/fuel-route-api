"""Spec 01, R1 to R4: reading, cleaning and merging the price CSV."""

from decimal import Decimal
from pathlib import Path

import pytest
from django.conf import settings

from stations.price_file import EXPECTED_HEADER, clean_text, merge_stations, read_price_rows


def write_csv(tmp_path: Path, *rows: str) -> Path:
    path = tmp_path / "prices.csv"
    path.write_text(",".join(EXPECTED_HEADER) + "\n" + "\n".join(rows) + "\n")
    return path


@pytest.fixture(scope="module")
def real_file():
    return merge_stations(read_price_rows(settings.FUEL_PRICES_CSV))


def test_real_file_counts(real_file):
    stations, report = real_file
    assert report.rows_read == 8151
    assert report.canadian_rows_dropped == 620
    assert len(stations) == 6626
    assert report.rows_read - report.canadian_rows_dropped - report.duplicate_rows_merged == len(stations)


def test_duplicate_station_merged_with_mean_price(real_file):
    stations, _ = real_file
    station = next(s for s in stations if s.opis_id == 105)  # 6 rows, $3.269 to $3.429
    assert station.price_rows_merged == 6
    expected = sum(map(Decimal, ["3.269", "3.339", "3.429", "3.289", "3.399", "3.299"])) / 6
    assert station.price_per_gallon == expected.quantize(Decimal("0.00000001"))
    assert sum(1 for s in stations if s.opis_id == 105) == 1


def test_no_canadian_station_survives(real_file):
    stations, _ = real_file
    assert {s.state for s in stations}.isdisjoint({"ON", "AB", "BC", "MB", "SK", "QC", "NS", "NB", "YT"})


def test_whitespace_is_cleaned(real_file):
    stations, _ = real_file
    assert next(s for s in stations if s.opis_id == 79).city == "New Castle"
    assert all(s.city == s.city.strip() and "  " not in s.address for s in stations)


def test_clean_text_collapses_inner_spaces():
    assert clean_text("  I-35,  EXIT 271 ") == "I-35, EXIT 271"


def test_first_row_text_kept_and_prices_exact(tmp_path):
    path = write_csv(
        tmp_path,
        '20,PILOT TRAVEL CENTER #1243,"I-8, EXIT 119",Gila Bend,AZ,930,3.899',
        '20,PILOT #1243,"I-8, EXIT 119",Gila Bend,AZ,930,3.799',
        "7,SOME STOP,US-1,Toronto,ON,1,4.10",
    )
    stations, report = merge_stations(read_price_rows(path))
    assert [s.opis_id for s in stations] == [20]
    assert stations[0].name == "PILOT TRAVEL CENTER #1243"
    assert stations[0].price_per_gallon == Decimal("3.84900000")
    assert (report.canadian_rows_dropped, report.duplicate_rows_merged) == (1, 1)


def test_unexpected_header_is_rejected(tmp_path):
    path = tmp_path / "bad.csv"
    path.write_text("id,name,price\n1,x,3.0\n")
    with pytest.raises(ValueError, match="Unexpected CSV header"):
        list(read_price_rows(path))


def test_bad_price_reports_line_number(tmp_path):
    path = write_csv(tmp_path, "1,A,US-1,Town,TX,1,not-a-price")
    with pytest.raises(ValueError, match="line 2"):
        list(read_price_rows(path))
