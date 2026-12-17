"""Spec 07: answer, route and geocoder caches; data versioning; warm start; compression."""

import gzip
import json
import logging
from decimal import Decimal

import pytest

from tests.test_api import FakeRouter, post
from tests.test_locations import FakeGeocoder
from trips import services
from trips.corridor import Station, StationIndex
from trips.errors import StationsNotLoaded
from trips.external_calls import CallBudget
from trips.geocoding import GeocodeResult

TRIP = {"start": "New York, NY", "finish": "Los Angeles, CA"}


@pytest.fixture
def backend(monkeypatch):
    """A fake routing backend behind the real route cache."""
    fake = FakeRouter()
    cached = services.CachedRouter(fake)
    monkeypatch.setattr(services, "router", lambda: cached)
    return fake


@pytest.fixture(autouse=True)
def stations(monkeypatch, real_station_index):
    monkeypatch.setattr(services, "station_index", lambda: real_station_index)


def test_same_trip_again_is_served_from_the_cache(client, backend):
    first = post(client, TRIP).json()
    second = post(client, TRIP).json()
    assert backend.calls == 1
    assert first["meta"]["cache_hit"] is False and first["meta"]["external_api_calls"] == 1
    assert second["meta"]["cache_hit"] is True and second["meta"]["external_api_calls"] == 0
    assert second["meta"]["first_computed"]["external_api_calls"] == 1
    assert second["summary"] == first["summary"]
    assert second["fuel_stops"] == first["fuel_stops"]
    assert second["meta"]["timings_ms"]["total"] < first["meta"]["timings_ms"]["total"]


def test_new_stop_cost_reuses_the_route(client, backend):
    post(client, TRIP)
    cheapest = post(client, {**TRIP, "stop_cost_usd": 0}).json()
    assert backend.calls == 1
    assert cheapest["meta"]["cache_hit"] is False  # a different answer, computed fresh
    assert cheapest["meta"]["route_cache_hit"] is True
    assert cheapest["meta"]["external_api_calls"] == 0
    assert cheapest["summary"]["fuel_stop_count"] > 10


def test_geocoder_lookups_are_remembered():
    inner = FakeGeocoder({"Empire State Building": GeocodeResult(40.7484, -73.9857, "Empire State Building")})
    geocoder = services.CachedGeocoder(inner)
    for _ in range(3):
        assert geocoder.geocode("Empire State Building", CallBudget(3)).lat == 40.7484
    assert geocoder.geocode("  empire state BUILDING ", CallBudget(3)) is not None  # same text, other spacing
    assert geocoder.geocode("Nowhere at all", CallBudget(3)) is None
    assert geocoder.geocode("Nowhere at all", CallBudget(3)) is None
    assert inner.queries == ["Empire State Building", "Nowhere at all"]


def test_station_data_version_changes_with_prices():
    station = Station(1, "A", "I-80", "Town", "NE", Decimal("3.000"), 41.0, -98.0, frozenset())
    cheaper = Station(1, "A", "I-80", "Town", "NE", Decimal("2.990"), 41.0, -98.0, frozenset())
    assert StationIndex([station]).version == StationIndex([station]).version
    assert StationIndex([station]).version != StationIndex([cheaper]).version


def test_warm_up_without_stations_logs_and_carries_on(monkeypatch, caplog):
    def not_loaded():
        raise StationsNotLoaded("No fuel stations loaded.")

    monkeypatch.setattr(services, "station_index", not_loaded)
    with caplog.at_level(logging.WARNING, logger="trips"):
        services.warm_up()
    assert "load_fuel_stations" in caplog.text


def test_responses_are_gzipped(client, backend):
    response = client.post(
        "/api/v1/route/", data=json.dumps(TRIP), content_type="application/json", HTTP_ACCEPT_ENCODING="gzip"
    )
    assert response["Content-Encoding"] == "gzip"
    body = json.loads(gzip.decompress(response.content))
    assert body["summary"]["fuel_stop_count"] >= 5
    assert len(response.content) < len(json.dumps(body)) / 2
