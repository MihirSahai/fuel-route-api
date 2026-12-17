"""Spec 06: GeoJSON output and the HTML map page."""

import json

import numpy as np
import pytest

from tests.conftest import recorded_route
from tests.test_api import FakeRouter, post
from trips import services
from trips.corridor import RouteGeometry
from trips.geojson import simplify


def test_simplify_keeps_the_ends_and_drops_points_on_a_straight_line():
    lat = np.linspace(40.0, 40.0, 500)
    lng = np.linspace(-100.0, -90.0, 500)
    assert list(simplify(lat, lng)) == [0, 499]


def test_simplify_keeps_corners():
    # An L-shaped route: east 1 degree, then north 1 degree.
    lat = np.concatenate([np.full(100, 40.0), np.linspace(40.0, 41.0, 100)])
    lng = np.concatenate([np.linspace(-100.0, -99.0, 100), np.full(100, -99.0)])
    kept = simplify(lat, lng)
    assert len(kept) == 3 and kept[0] == 0 and kept[-1] == 199
    assert (lat[kept[1]], lng[kept[1]]) == pytest.approx((40.0, -99.0), abs=0.02)


def test_simplified_real_route_stays_within_tolerance():
    geometry = RouteGeometry.from_route(recorded_route("osrm_new_york_los_angeles.json"))
    kept = simplify(geometry.lat, geometry.lng)
    assert len(kept) < len(geometry.lat) / 5  # 34,860 -> about 3,300 points
    assert kept[0] == 0 and kept[-1] == len(geometry.lat) - 1


@pytest.fixture
def router(monkeypatch):
    fake = FakeRouter()
    monkeypatch.setattr(services, "router", lambda: fake)
    return fake


@pytest.fixture(autouse=True)
def stations(monkeypatch, real_station_index):
    monkeypatch.setattr(services, "station_index", lambda: real_station_index)


def test_response_has_geojson_in_lng_lat_order(client, router):
    body = post(client, {"start": "New York, NY", "finish": "Los Angeles, CA"}).json()
    features = body["route"]["features"]
    line = features[0]
    assert body["route"]["type"] == "FeatureCollection"
    assert line["geometry"]["type"] == "LineString" and line["properties"]["kind"] == "route"
    first_lng, first_lat = line["geometry"]["coordinates"][0]
    assert first_lng == pytest.approx(-74.0, abs=0.1) and first_lat == pytest.approx(40.7, abs=0.1)  # [lng, lat]
    kinds = [f["properties"]["kind"] for f in features]
    assert kinds[:3] == ["route", "start", "finish"]
    assert kinds.count("fuel_stop") == len(body["fuel_stops"])
    stop = next(f for f in features if f["properties"]["kind"] == "fuel_stop")
    assert stop["geometry"]["coordinates"] == [
        round(body["fuel_stops"][0]["lng"], 5),
        round(body["fuel_stops"][0]["lat"], 5),
    ]
    assert len(json.dumps(body["route"])) < 150_000  # simplified: about 75 KB coast to coast


def test_include_geometry_false_leaves_out_the_route(client, router):
    body = post(client, {"start": "New York, NY", "finish": "Los Angeles, CA", "include_geometry": False}).json()
    assert "route" not in body
    assert body["map_url"].endswith(f"/api/v1/route/{body['plan_id']}/map/")


def test_map_page_shows_the_plan_without_another_routing_call(client, router):
    body = post(client, {"start": "New York, NY", "finish": "Los Angeles, CA"}).json()
    assert router.calls == 1
    page = client.get(body["map_url"])
    assert page.status_code == 200
    html = page.content.decode()
    assert "leaflet" in html.lower()
    assert body["fuel_stops"][0]["name"] in html
    assert f"${body['summary']['total_fuel_cost_usd']:.2f}" in html
    assert router.calls == 1  # the map came from the stored plan


def test_map_for_an_unknown_plan_is_a_friendly_404(client):
    page = client.get("/api/v1/route/notaplan123/map/")
    assert page.status_code == 404
    assert "no longer available" in page.content.decode()


def test_zero_mile_trip_still_has_a_valid_line(client, router):
    body = post(client, {"start": "Chicago, IL", "finish": "Chicago, IL"}).json()
    assert len(body["route"]["features"][0]["geometry"]["coordinates"]) == 2
    assert client.get(body["map_url"]).status_code == 200
