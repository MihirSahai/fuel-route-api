"""Trim the US Census Gazetteer files into the small reference CSVs committed in data/reference/.

Run once by the developer; reviewers never need to. Source (public domain):
https://www.census.gov/geographies/reference-files/time-series/geo/gazetteer-files.html

    python scripts/prepare_census_gazetteer.py \
        --places 2025_Gaz_place_national.txt \
        --county-subdivisions 2025_Gaz_cousubs_national.txt \
        --out-dir data/reference
"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

# 50 states + DC. Puerto Rico and island areas are out of scope (spec 00, D-11).
US_STATES = frozenset(
    (
        "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO "
        "MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY"
    ).split()
)
OUT_COLUMNS = ["state", "name", "lsad", "lat", "lng", "land_sqmi"]


def trim(source: Path, destination: Path) -> int:
    with source.open(encoding="utf-8", errors="replace", newline="") as src:
        reader = csv.reader(src, delimiter="|")
        header = [column.strip() for column in next(reader)]
        rows = []
        for raw in reader:
            record = dict(zip(header, (value.strip() for value in raw), strict=True))
            if record["USPS"] not in US_STATES:
                continue
            rows.append(
                {
                    "state": record["USPS"],
                    "name": record["NAME"],
                    "lsad": record.get("LSAD", ""),  # county subdivisions have no LSAD column
                    "lat": record["INTPTLAT"],
                    "lng": record["INTPTLONG"],
                    "land_sqmi": record["ALAND_SQMI"],
                }
            )
    with destination.open("w", encoding="utf-8", newline="") as dst:
        writer = csv.DictWriter(dst, fieldnames=OUT_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    return len(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--places", type=Path, required=True)
    parser.add_argument("--county-subdivisions", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, default=Path("data/reference"))
    args = parser.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    for source, name in (
        (args.places, "us_places.csv"),
        (args.county_subdivisions, "us_county_subdivisions.csv"),
    ):
        count = trim(source, args.out_dir / name)
        print(f"{name}: {count} rows")


if __name__ == "__main__":
    main()
