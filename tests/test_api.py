"""Spec 05: the HTTP API, end to end, with routing replaced by recorded real routes (no network)."""

import json

import pytest

from tests.conftest import recorded_route
from trips import services
from trips.corridor import StationIndex
from trips.errors import RoutingUnavailable, StationsNotLoaded

URL = "/api/v1/route/"


class FakeRouter:
    """Stands in for the routing provider: counts one call and returns a recorded route."""

    def __init__(self, fixture="osrm_new_york_los_angeles.json", error=None):
        self.route_to_return = recorded_route(fixture) if fixture else None
        self.error = error
        self.calls = 0
        self.providers = []

    def route(self, start, finish, budget):
        self.calls += 1
        with budget.call("fake-router", "route"):
            if self.error:
                raise self.error
        return self.route_to_return


@pytest.fixture
def router(monkeypatch):
    fake = FakeRouter()
    monkeypatch.setattr(services, "router", lambda: fake)
    return fake


@pytest.fixture(autouse=True)
def stations(monkeypatch, real_station_index):
    monkeypatch.setattr(services, "station_index", lambda: real_station_index)


def post(client, body):
    return client.post(URL, data=json.dumps(body), content_type="application/json")


def test_new_york_to_los_angeles(client, router):
    response = post(client, {"start": "New York, NY", "finish": "Los Angeles, CA"})
    assert response.status_code == 200
    body = response.json()
    summary, stops = body["summary"], body["fuel_stops"]

    assert body["meta"]["external_api_calls"] == 1
    assert body["start"]["resolved_by"] == "census_place"
    assert 5 <= summary["fuel_stop_count"] == len(stops) <= 7
    assert [s["sequence"] for s in stops] == list(range(1, len(stops) + 1))
    assert [s["mile_marker"] for s in stops] == sorted(s["mile_marker"] for s in stops)
    assert summary["total_fuel_cost_usd"] == pytest.approx(sum(s["cost_usd"] for s in stops), abs=0.001)
    assert summary["total_gallons_purchased"] == pytest.approx(sum(s["gallons_purchased"] for s in stops), abs=0.001)
    # The books balance: start fuel + purchases - fuel burned = fuel left.
    assert summary["start_fuel_gallons"] + summary["total_gallons_purchased"] - summary["fuel_burned_gallons"] == (
        pytest.approx(summary["finish_fuel_gallons"], abs=0.01)
    )
    assert summary["cheapest_possible"]["fuel_stop_count"] > summary["fuel_stop_count"]
    assert summary["cheapest_possible"]["total_fuel_cost_usd"] <= summary["total_fuel_cost_usd"]
    assert body["assumptions"]["start_fuel"] == "full"
    assert body["assumptions"]["stop_cost_usd"] == 10
    assert set(body["meta"]["timings_ms"]) == {"locations", "routing", "stations_along_route", "optimizer", "total"}


def test_get_with_query_parameters_and_zero_stop_cost(client, router):
    response = client.get(URL, {"start": "New York, NY", "finish": "34.0522,-118.2437", "stop_cost_usd": "0"})
    assert response.status_code == 200
    body = response.json()
    assert body["finish"]["resolved_by"] == "coordinates"
    assert body["summary"]["fuel_stop_count"] > 10  # the pure cheapest plan tops up often
    assert "cheapest_possible" not in body["summary"]


def test_coordinates_object(client, router):
    response = post(client, {"start": {"lat": 40.7128, "lng": -74.006}, "finish": {"lat": 34.0522, "lng": -118.2437}})
    assert response.status_code == 200
    assert response.json()["start"]["state"] == "NY"


def test_short_trip_needs_no_fuel(client, monkeypatch):
    monkeypatch.setattr(services, "router", lambda: FakeRouter("osrm_buffalo_detroit.json"))
    body = post(client, {"start": "Buffalo, NY", "finish": "Detroit, MI"}).json()
    assert body["summary"]["fuel_stop_count"] == 0
    assert body["summary"]["total_fuel_cost_usd"] == 0
    assert any("within one 500-mile tank" in note for note in body["notes"])
    assert any("passes through Canada" in note for note in body["notes"])


def test_same_start_and_finish_makes_no_external_call(client, router):
    body = post(client, {"start": "Chicago, IL", "finish": "chicago, il"}).json()
    assert router.calls == 0
    assert body["meta"]["external_api_calls"] == 0
    assert body["summary"]["total_distance_miles"] == 0
    assert body["fuel_stops"] == []


@pytest.mark.parametrize(
    ("body", "status", "code", "field"),
    [
        ({"start": "Toronto, ON", "finish": "Chicago, IL"}, 400, "LOCATION_OUTSIDE_USA", "start"),
        ({"start": "Chicago, IL", "finish": "Honolulu, HI"}, 400, "LOCATION_OUTSIDE_USA", "finish"),
        ({"start": "Chicago, IL", "finish": 12}, 400, "INVALID_REQUEST", None),
        ({"start": "Chicago, IL"}, 400, "INVALID_REQUEST", None),
        ({"start": "Chicago, IL", "finish": "Denver, CO", "stop_cost_usd": -1}, 400, "INVALID_REQUEST", None),
    ],
)
def test_request_errors(client, router, body, status, code, field):
    response = post(client, body)
    assert response.status_code == status
    error = response.json()["error"]
    assert error["code"] == code
    assert error.get("field") == field
    assert router.calls == 0


def test_routing_down_is_503(client, monkeypatch):
    monkeypatch.setattr(services, "router", lambda: FakeRouter(error=RoutingUnavailable("OSRM unreachable")))
    response = post(client, {"start": "New York, NY", "finish": "Los Angeles, CA"})
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "ROUTING_UNAVAILABLE"


def test_no_station_in_range_is_422_with_the_gap(client, router, monkeypatch):
    monkeypatch.setattr(services, "station_index", lambda: StationIndex([]))
    response = post(client, {"start": "New York, NY", "finish": "Los Angeles, CA"})
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "NO_FUEL_IN_RANGE"
    assert error["details"]["gap_start_mile"] == 0
    assert error["details"]["gap_end_mile"] == pytest.approx(2794.2, abs=0.1)
    assert set(error["details"]["gap_start"]) == {"lat", "lng"}


def test_stations_not_loaded_is_503(client, router, monkeypatch):
    def not_loaded():
        raise StationsNotLoaded("No fuel stations loaded. Run: python manage.py load_fuel_stations")

    monkeypatch.setattr(services, "station_index", not_loaded)
    response = post(client, {"start": "New York, NY", "finish": "Los Angeles, CA"})
    assert response.status_code == 503
    assert "load_fuel_stations" in response.json()["error"]["message"]


def test_unexpected_error_is_a_clean_500(client, monkeypatch):
    monkeypatch.setattr(services, "router", lambda: FakeRouter(error=ValueError("boom")))
    response = post(client, {"start": "New York, NY", "finish": "Los Angeles, CA"})
    assert response.status_code == 500
    assert response.json() == {
        "error": {"code": "INTERNAL_ERROR", "message": "Something went wrong while planning the route."}
    }


@pytest.mark.django_db
def test_health(client, router):
    body = client.get("/api/health/").json()
    assert body["status"] == "ok"
    assert body["max_external_calls_per_request"] == 3


@pytest.mark.parametrize("path", ["/", "/api/schema/", "/api/docs/"])
def test_index_and_docs(client, path):
    assert client.get(path).status_code == 200
