"""Read the company's fuel-price CSV and turn it into one record per US station.

Spec: specs/01-data.md (R1 to R4). Pure Python, no Django.
"""

from __future__ import annotations

import csv
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal
from pathlib import Path

EXPECTED_HEADER = (
    "OPIS Truckstop ID",
    "Truckstop Name",
    "Address",
    "City",
    "State",
    "Rack ID",
    "Retail Price",
)
CANADIAN_PROVINCES = frozenset({"AB", "BC", "MB", "NB", "NL", "NS", "NT", "NU", "ON", "PE", "QC", "SK", "YT"})
PRICE_QUANTUM = Decimal("0.00000001")  # the CSV's own precision: 8 decimal places


@dataclass(frozen=True, slots=True)
class PriceRow:
    opis_id: int
    name: str
    address: str
    city: str
    state: str
    rack_id: int
    price: Decimal


@dataclass(frozen=True, slots=True)
class StationRecord:
    opis_id: int
    name: str
    address: str
    city: str
    state: str
    rack_id: int
    price_per_gallon: Decimal
    price_rows_merged: int


@dataclass(slots=True)
class MergeReport:
    rows_read: int = 0
    canadian_rows_dropped: int = 0
    duplicate_rows_merged: int = 0
    stations_with_several_prices: int = 0


def clean_text(value: str) -> str:
    """Trim the ends and collapse runs of inner whitespace ("I-35,  EXIT 271" -> "I-35, EXIT 271")."""
    return " ".join(value.split())


def read_price_rows(path: Path) -> Iterator[PriceRow]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle)
        header = tuple(clean_text(column) for column in next(reader))
        if header != EXPECTED_HEADER:
            raise ValueError(f"Unexpected CSV header {header!r}; expected {EXPECTED_HEADER!r}")
        for line_number, raw in enumerate(reader, start=2):
            if not any(field.strip() for field in raw):
                continue
            try:
                opis_id, name, address, city, state, rack_id, price = (clean_text(f) for f in raw)
                yield PriceRow(
                    opis_id=int(opis_id),
                    name=name,
                    address=address,
                    city=city,
                    state=state.upper(),
                    rack_id=int(rack_id),
                    price=Decimal(price),
                )
            except (ValueError, ArithmeticError) as error:
                raise ValueError(f"{path.name} line {line_number}: {error}") from error


def merge_stations(rows: Iterable[PriceRow]) -> tuple[list[StationRecord], MergeReport]:
    """Drop Canadian rows and merge rows sharing an OPIS ID into one station.

    The price is the mean of the station's rows (spec 00, D-02): the file has no date,
    so no row can be called the current one. Text fields come from the first row seen.
    """
    report = MergeReport()
    first_row: dict[int, PriceRow] = {}
    prices: dict[int, list[Decimal]] = {}
    for row in rows:
        report.rows_read += 1
        if row.state in CANADIAN_PROVINCES:
            report.canadian_rows_dropped += 1
            continue
        if row.opis_id in first_row:
            report.duplicate_rows_merged += 1
            prices[row.opis_id].append(row.price)
        else:
            first_row[row.opis_id] = row
            prices[row.opis_id] = [row.price]

    stations = []
    for opis_id, row in first_row.items():
        station_prices = prices[opis_id]
        if len(set(station_prices)) > 1:
            report.stations_with_several_prices += 1
        mean = (sum(station_prices, Decimal(0)) / len(station_prices)).quantize(PRICE_QUANTUM, rounding=ROUND_HALF_EVEN)
        stations.append(
            StationRecord(
                opis_id=opis_id,
                name=row.name,
                address=row.address,
                city=row.city,
                state=row.state,
                rack_id=row.rack_id,
                price_per_gallon=mean,
                price_rows_merged=len(station_prices),
            )
        )
    return stations, report
