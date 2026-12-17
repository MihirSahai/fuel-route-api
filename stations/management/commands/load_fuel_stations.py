"""Load the company's fuel-price CSV into the FuelStation table. Spec: specs/01-data.md.

python manage.py load_fuel_stations                        # offline, what reviewers run
python manage.py load_fuel_stations --fill-missing-online  # developer only, once
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction

from stations.city_locator import CityLocator, geocoded_key
from stations.geo import in_contiguous_us
from stations.models import FuelStation
from stations.price_file import StationRecord, merge_stations, read_price_rows

GEOCODED_FILE = "geocoded_cities.json"


class Command(BaseCommand):
    help = (
        "Load the fuel-price CSV: drop Canadian rows, merge duplicate stations (mean price), "
        "and place each station at its city's centre using offline US Census data."
    )

    def add_arguments(self, parser):
        parser.add_argument("--csv", type=Path, default=settings.FUEL_PRICES_CSV, help="Path to the price CSV")
        parser.add_argument(
            "--fill-missing-online",
            action="store_true",
            help=(
                "Developer use, once: look up cities the Census files don't list with OpenStreetMap "
                f"Nominatim (1 request/second) and save them to data/reference/{GEOCODED_FILE}."
            ),
        )

    def handle(self, *args, csv: Path, fill_missing_online: bool, **options):
        started = time.perf_counter()
        reference_dir: Path = settings.REFERENCE_DATA_DIR

        stations, merge = merge_stations(read_price_rows(csv))
        locator = CityLocator.from_directory(reference_dir)
        if fill_missing_online:
            self._fill_missing(stations, locator, reference_dir / GEOCODED_FILE)

        rows: list[FuelStation] = []
        unplaced: list[StationRecord] = []
        for record in stations:
            centre = locator.locate(record.city, record.state)
            if centre is None or not in_contiguous_us(centre.lat, centre.lng):
                unplaced.append(record)
                continue
            rows.append(
                FuelStation(
                    opis_id=record.opis_id,
                    name=record.name,
                    address=record.address,
                    city=record.city,
                    state=record.state,
                    rack_id=record.rack_id,
                    price_per_gallon=record.price_per_gallon,
                    price_rows_merged=record.price_rows_merged,
                    lat=centre.lat,
                    lng=centre.lng,
                    location_source=centre.source,
                )
            )

        with transaction.atomic():
            FuelStation.objects.all().delete()
            FuelStation.objects.bulk_create(rows, batch_size=1000)

        by_source = {source: 0 for source in FuelStation.LocationSource.values}
        for row in rows:
            by_source[row.location_source] += 1
        placed_pct = 100 * len(rows) / len(stations) if stations else 0.0
        lines = [
            f"Rows read:                      {merge.rows_read}",
            f"Canadian rows dropped:          {merge.canadian_rows_dropped}",
            f"Duplicate rows merged:          {merge.duplicate_rows_merged}"
            f" ({merge.stations_with_several_prices} stations had several prices; mean used)",
            f"US stations:                    {len(stations)}",
            f"  placed by Census place:       {by_source['census_place']}",
            f"  placed by Census township:    {by_source['census_county_subdivision']}",
            f"  placed by saved lookups:      {by_source['geocoder']}",
            f"  left out (city not found):    {len(unplaced)}",
            f"Loaded {len(rows)} stations ({placed_pct:.1f}%) in {time.perf_counter() - started:.2f}s",
        ]
        self.stdout.write("\n".join(lines))
        if unplaced:
            names = ", ".join(sorted({f"{r.city}, {r.state}" for r in unplaced}))
            self.stdout.write(self.style.WARNING(f"Cities not found: {names}"))

    def _fill_missing(self, stations: list[StationRecord], locator: CityLocator, path: Path) -> None:
        from stations.nominatim import NominatimClient

        missing = sorted({(r.city, r.state) for r in stations if locator.locate(r.city, r.state) is None})
        self.stdout.write(f"Looking up {len(missing)} cities online (about {len(missing) * 1.1 / 60:.0f} min)...")
        client = NominatimClient()
        found = 0
        try:
            for city, state in missing:
                result = client.lookup_city(city, state)
                if result is None or not locator.within_state(state, result.lat, result.lng):
                    self.stdout.write(self.style.WARNING(f"  not found: {city}, {state}"))
                    continue
                locator.geocoded[geocoded_key(city, state)] = {
                    "lat": round(result.lat, 6),
                    "lng": round(result.lng, 6),
                    "label": result.label,
                }
                found += 1
        finally:  # keep what we found even if interrupted
            path.write_text(json.dumps(dict(sorted(locator.geocoded.items())), indent=1) + "\n")
            self.stdout.write(f"Saved {found} new lookups to {path}")
