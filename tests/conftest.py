import json
from pathlib import Path

import pytest
from django.conf import settings
from django.core.cache import cache

from stations.city_locator import CityLocator
from stations.price_file import merge_stations, read_price_rows
from trips.corridor import Station, StationIndex
from trips.highways import station_highways
from trips.routing import OsrmProvider

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def empty_cache():
    """Each test starts with an empty cache, so no test is served another test's stored answer."""
    cache.clear()
    yield
    cache.clear()


@pytest.fixture(scope="session")
def real_station_index() -> StationIndex:
    """All 6,626 real stations, built straight from the CSV (no database needed)."""
    records, _ = merge_stations(read_price_rows(settings.FUEL_PRICES_CSV))
    locator = CityLocator.from_directory(settings.REFERENCE_DATA_DIR)
    stations = []
    for r in records:
        centre = locator.locate(r.city, r.state)
        stations.append(
            Station(
                r.opis_id,
                r.name,
                r.address,
                r.city,
                r.state,
                r.price_per_gallon,
                centre.lat,
                centre.lng,
                station_highways(r.address, r.state),
            )
        )
    return StationIndex(stations)


def recorded_route(name: str):
    """A real OSRM response saved in tests/fixtures (steps trimmed to geometry, ref, name, distance)."""
    return OsrmProvider.parse(json.loads((FIXTURES / name).read_text()))
