"""Spec 01, R5 to R7: placing a city at its centre, offline, without guessing."""

import pytest
from django.conf import settings

from stations.city_locator import (
    SOURCE_CENSUS_PLACE,
    SOURCE_GEOCODER,
    CityLocator,
    GazetteerEntry,
    normalize_city,
    strip_census_type,
)


@pytest.fixture(scope="module")
def locator() -> CityLocator:
    return CityLocator.from_directory(settings.REFERENCE_DATA_DIR)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("St. Johns", "saint johns"),
        ("Ft Worth", "fort worth"),
        ("Mt. Vernon", "mount vernon"),
        ("O'Fallon", "ofallon"),
        ("  Winston-Salem ", "winston salem"),
    ],
)
def test_normalize_city(raw, expected):
    assert normalize_city(raw) == expected


@pytest.mark.parametrize(
    ("census_name", "base"),
    [
        ("Abbeville city", "Abbeville"),
        ("Abanda CDP", "Abanda"),
        ("Nashville-Davidson metropolitan government (balance)", "Nashville-Davidson"),
        ("Indianapolis city (balance)", "Indianapolis"),
    ],
)
def test_strip_census_type(census_name, base):
    assert strip_census_type(census_name) == base


@pytest.mark.parametrize(
    ("city", "state", "matched"),
    [
        ("Chicago", "IL", "Chicago city"),
        ("Mc Calla", "AL", "McCalla CDP"),  # spacing differs
        ("De Forest", "WI", "DeForest village"),
        ("Nashville", "TN", "Nashville-Davidson metropolitan government (balance)"),  # merged city-county
        ("Macon", "GA", "Macon-Bibb County"),
        ("Lexington", "KY", "Lexington-Fayette urban county"),
        ("Boise", "ID", "Boise City city"),
        ("Saint Louis", "MO", "St. Louis city"),
        ("Ft. Worth", "TX", "Fort Worth city"),
        ("Marion", "IN", "Marion city"),  # ambiguous name, one incorporated match
    ],
)
def test_real_names_resolve(locator, city, state, matched):
    centre = locator.locate(city, state)
    assert centre is not None
    assert centre.matched_name == matched


def test_unknown_city_is_not_guessed(locator):
    assert locator.locate("Nowhereville Junction", "TX") is None


def entry(name, lat, lng, lsad="25", state="TX", land=1.0):
    return GazetteerEntry(state=state, name=name, lsad=lsad, lat=lat, lng=lng, land_sqmi=land)


def test_far_apart_same_names_are_ambiguous():
    locator = CityLocator([entry("Springfield city", 30.0, -97.0), entry("Springfield city", 33.0, -101.0)], [])
    assert locator.locate("Springfield", "TX") is None


def test_incorporated_place_wins_over_far_cdp():
    locator = CityLocator(
        [entry("Riverton city", 30.0, -97.0, land=2.0), entry("Riverton CDP", 33.0, -101.0, lsad="57", land=9.0)], []
    )
    centre = locator.locate("Riverton", "TX")
    assert (centre.lat, centre.source) == (30.0, SOURCE_CENSUS_PLACE)


def test_saved_geocoder_lookup_is_last_resort():
    geocoded = {"TX|tiny town": {"lat": 31.5, "lng": -99.5, "label": "Tiny Town, Texas"}}
    centre = CityLocator([], [], geocoded).locate("Tiny Town", "tx")
    assert (centre.lat, centre.lng, centre.source) == (31.5, -99.5, SOURCE_GEOCODER)


def test_hand_corrected_town_uses_the_right_county(locator):
    # Liberty Exxon is on US-15 in Tioga County, not in Liberty near Pittsburgh.
    centre = locator.locate("Liberty", "PA")
    assert centre.lat == pytest.approx(41.5585, abs=0.01)
