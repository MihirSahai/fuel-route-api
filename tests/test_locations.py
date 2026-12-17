"""Spec 02, R1 to R4: resolving a start or finish, offline first, counted when online."""

import pytest
from django.conf import settings

from stations.city_locator import CityLocator
from trips.errors import InvalidLocation, LocationNotFound, LocationOutsideUsa
from trips.external_calls import CallBudget
from trips.geocoding import GeocodeResult
from trips.locations import LocationResolver, split_city_region
from trips.us_boundary import us_boundary


class FakeGeocoder:
    name = "fake"

    def __init__(self, results: dict[str, GeocodeResult | None] | None = None):
        self.results = results or {}
        self.queries: list[str] = []

    def geocode(self, text, budget):
        with budget.call(self.name, "geocode"):
            self.queries.append(text)
            return self.results.get(text)


@pytest.fixture(scope="module")
def offline_parts():
    return CityLocator.from_directory(settings.REFERENCE_DATA_DIR), us_boundary(settings.REFERENCE_DATA_DIR)


@pytest.fixture
def geocoder():
    return FakeGeocoder(
        {
            "Empire State Building": GeocodeResult(40.7484, -73.9857, "Empire State Building, New York"),
            "CN Tower": GeocodeResult(43.6426, -79.3871, "CN Tower, Toronto"),  # a geocoder slip into Canada
        }
    )


@pytest.fixture
def resolver(offline_parts, geocoder):
    return LocationResolver(*offline_parts, geocoder)


@pytest.fixture
def budget():
    return CallBudget(limit=3)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Chicago, IL", ("Chicago", "IL")),
        ("Salt Lake City Utah", ("Salt Lake City", "Utah")),
        ("Kansas City MO", ("Kansas City", "MO")),
        ("Washington, District of Columbia", ("Washington", "District of Columbia")),
        ("Austin, TX 78701", ("Austin", "TX")),
        ("Chicago", ("Chicago", None)),
        ("New York", ("New York", None)),
    ],
)
def test_split_city_region(text, expected):
    assert split_city_region(text) == expected


@pytest.mark.parametrize(
    ("value", "state"),
    [
        ("Chicago, IL", "IL"),
        ("  chicago ,   il ", "IL"),
        ("Chicago, Illinois", "IL"),
        ("Chicago IL", "IL"),
        ("Chicago, IL, USA", "IL"),
        ("St. Louis, MO", "MO"),
        ("Washington, D.C.", "DC"),
        ("Nashville, TN", "TN"),
        ({"lat": 40.7128, "lng": -74.0060}, "NY"),
        ({"latitude": 34.05, "longitude": -118.24}, "CA"),
        ("41.8781,-87.6298", "IL"),
    ],
)
def test_resolves_offline_with_no_external_calls(resolver, budget, geocoder, value, state):
    location = resolver.resolve(value, "start", budget)
    assert location.state == state
    assert budget.calls == []
    assert geocoder.queries == []


def test_offline_label_is_clean(resolver, budget):
    assert resolver.resolve("  los angeles , ca ", "finish", budget).label == "Los Angeles, CA"


@pytest.mark.parametrize(
    ("value", "says"),
    [
        ("Toronto, ON", "Canada"),
        ("Vancouver, British Columbia", "Canada"),
        ("Tijuana, Mexico", "Mexico"),
        ({"lat": 43.6532, "lng": -79.3832}, "Canada"),  # Toronto
        ({"lat": 32.5149, "lng": -117.0382}, "Mexico"),  # Tijuana
        ("38.0,-70.0", "outside the USA"),  # Atlantic
        ("Anchorage, AK", "Alaska"),
        ({"lat": 21.3069, "lng": -157.8583}, "Hawaii"),
    ],
)
def test_rejects_places_outside_the_contiguous_usa(resolver, budget, value, says):
    with pytest.raises(LocationOutsideUsa) as error:
        resolver.resolve(value, "finish", budget)
    assert says in error.value.message
    assert error.value.field == "finish"
    assert budget.calls == []


@pytest.mark.parametrize("value", ["", "   ", None, 42, {"lat": "north", "lng": 1}, {"lat": 95, "lng": 0}])
def test_rejects_malformed_input(resolver, budget, value):
    with pytest.raises(InvalidLocation):
        resolver.resolve(value, "start", budget)


def test_unknown_text_uses_one_online_lookup(resolver, budget, geocoder):
    location = resolver.resolve("Empire State Building", "start", budget)
    assert (location.state, location.resolved_by) == ("NY", "online:fake")
    assert len(budget.calls) == 1


def test_online_result_outside_usa_is_rejected(resolver, budget):
    with pytest.raises(LocationOutsideUsa):
        resolver.resolve("CN Tower", "start", budget)


def test_not_found_anywhere(resolver, budget):
    with pytest.raises(LocationNotFound):
        resolver.resolve("Nowhereville, TX", "start", budget)
    assert len(budget.calls) == 1


def test_no_online_lookup_when_geocoding_disabled(offline_parts, budget):
    resolver = LocationResolver(*offline_parts, geocoder=None)
    with pytest.raises(LocationNotFound):
        resolver.resolve("Empire State Building", "start", budget)
    assert budget.calls == []
