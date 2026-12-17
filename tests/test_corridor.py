"""Spec 03: which stations a truck could use along a route, where, and at what detour."""

import time
from decimal import Decimal

import numpy as np
import pytest
from django.conf import settings

from tests.conftest import recorded_route
from trips.corridor import RouteGeometry, Station, StationIndex, find_candidates, foreign_countries_on_route
from trips.highways import route_highways, station_highways
from trips.routing import RoadStretch, Route
from trips.us_boundary import us_boundary

MILES_PER_DEGREE_LAT = 69.05


def straight_route(stretches=()) -> Route:
    """About 530 miles due east along latitude 40, one point every ~0.5 mile."""
    lngs = np.linspace(-100.0, -90.0, 1000)
    points = [(40.0, float(lng)) for lng in lngs]
    geometry = RouteGeometry.from_route(Route(points, 0.0, 0.0, "test", "test"))
    return Route(points, geometry.total_miles, 9.0, "test", "test", tuple(stretches))


def station(opis_id, lat, lng, address="US-1", state="KS", price="3.00"):
    return Station(
        opis_id, f"S{opis_id}", address, "Town", state, Decimal(price), lat, lng, station_highways(address, state)
    )


def north_of(point_index, miles):
    lng = float(np.linspace(-100.0, -90.0, 1000)[point_index])
    return 40.0 + miles / MILES_PER_DEGREE_LAT, lng


@pytest.mark.parametrize(
    ("address", "state", "expected"),
    [
        ("I-80, EXIT 47B", "NJ", {"I 80"}),
        ("I-29 & I-80, EXIT 3", "IA", {"I 29", "I 80"}),
        ("I-44, EXIT 283 & US-69", "OK", {"I 44", "US 69"}),
        ("US-13 & SR-673", "MD", {"US 13", "MD 673"}),
        ("HIGHWAY 69 & COBBLESTONE DR", "TX", {"TX 69"}),
        ("I-75, EXIT 144-B", "MI", {"I 75"}),
    ],
)
def test_station_highways(address, state, expected):
    assert station_highways(address, state) == expected


@pytest.mark.parametrize(
    ("ref", "expected"),
    [
        ("I 80", {"I 80"}),
        ("I 80 Expr", {"I 80"}),
        ("I 80; US 6", {"I 80", "US 6"}),
        ("PA 28 Truck", {"PA 28"}),
        ("Interstate 80, Keystone Shortway", {"I 80"}),
        ("", set()),
    ],
)
def test_route_highways(ref, expected):
    assert route_highways(ref) == expected


def test_mile_marker_and_detour_for_a_station_beside_the_route():
    route = straight_route()
    geometry = RouteGeometry.from_route(route)
    index = StationIndex([station(1, *north_of(400, 4.0))])
    [stop] = find_candidates(geometry, index)
    assert stop.mile == pytest.approx(geometry.miles[400], abs=0.6)
    assert stop.detour_miles == pytest.approx(4.0, abs=0.05)
    assert not stop.on_route_highway


def test_corridor_width():
    geometry = RouteGeometry.from_route(straight_route())
    index = StationIndex([station(1, *north_of(300, 4.0)), station(2, *north_of(600, 8.0))])
    assert [c.station.opis_id for c in find_candidates(geometry, index)] == [1]


def test_station_on_a_route_highway_counts_as_on_route():
    # The route is on I-80 for its first half and on US-6 for its second half.
    route = straight_route(stretches=[RoadStretch(0, frozenset({"I 80"})), RoadStretch(500, frozenset({"US 6"}))])
    geometry = RouteGeometry.from_route(route)
    on_i80 = station(1, *north_of(200, 12.0), address="I-80, EXIT 100", state="NE")
    i80_but_route_on_us6 = station(2, *north_of(800, 12.0), address="I-80, EXIT 300", state="NE")
    index = StationIndex([on_i80, i80_but_route_on_us6])
    [stop] = find_candidates(geometry, index)
    assert stop.station.opis_id == 1
    assert stop.on_route_highway and stop.detour_miles == 0.0
    assert stop.distance_to_route_miles == pytest.approx(12.0, abs=0.1)


def test_candidates_are_sorted_and_unique():
    geometry = RouteGeometry.from_route(straight_route())
    index = StationIndex([station(i, *north_of(900 - 80 * i, 1.0 + i % 3)) for i in range(10)])
    stops = find_candidates(geometry, index)
    miles = [s.mile for s in stops]
    assert miles == sorted(miles)
    assert len({s.station.opis_id for s in stops}) == len(stops) == 10


def test_miles_are_scaled_to_the_provider_distance():
    route = straight_route()
    scaled = Route(route.points, route.distance_miles * 1.01, 9.0, "test", "test")
    assert RouteGeometry.from_route(scaled).total_miles == pytest.approx(route.distance_miles * 1.01)


def test_real_route_new_york_to_los_angeles(real_station_index):
    route = recorded_route("osrm_new_york_los_angeles.json")
    started = time.perf_counter()
    geometry = RouteGeometry.from_route(route)
    stops = find_candidates(geometry, real_station_index)
    elapsed_ms = (time.perf_counter() - started) * 1000
    assert len(stops) > 300
    assert sum(s.on_route_highway for s in stops) > 200
    gaps = np.diff([0.0, *[s.mile for s in stops], geometry.total_miles])
    assert gaps.max() < 500  # the trip is coverable on a 500-mile tank
    assert elapsed_ms < 150  # measured ~15 ms; generous bound so slow machines don't flake


def test_route_through_canada_is_flagged():
    boundary = us_boundary(settings.REFERENCE_DATA_DIR)
    buffalo_detroit = RouteGeometry.from_route(recorded_route("osrm_buffalo_detroit.json"))
    new_york_la = RouteGeometry.from_route(recorded_route("osrm_new_york_los_angeles.json"))
    assert foreign_countries_on_route(buffalo_detroit, boundary) == ["CAN"]
    assert foreign_countries_on_route(new_york_la, boundary) == []
