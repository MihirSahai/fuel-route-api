"""Spec 02, R4: is a point in the contiguous USA, and in which state? Offline."""

import pytest
from django.conf import settings

from trips.us_boundary import us_boundary


@pytest.fixture(scope="module")
def boundary():
    return us_boundary(settings.REFERENCE_DATA_DIR)


@pytest.mark.parametrize(
    ("name", "lat", "lng", "state"),
    [
        ("Manhattan", 40.7128, -74.0060, "NY"),
        ("Downtown Los Angeles", 34.0522, -118.2437, "CA"),
        ("Washington DC", 38.8951, -77.0364, "DC"),
        ("Key West", 24.5551, -81.7800, "FL"),
        ("Detroit, across the river from Windsor", 42.3314, -83.0458, "MI"),
        ("San Ysidro, at the Mexican border", 32.5556, -117.0470, "CA"),
        ("Chicago lakefront (needs the coastal tolerance)", 41.8916, -87.6079, "IL"),
        ("Anchorage", 61.2181, -149.9003, "AK"),
        ("Honolulu", 21.3069, -157.8583, "HI"),
    ],
)
def test_points_in_states(boundary, name, lat, lng, state):
    assert boundary.state_for(lat, lng) == state, name


@pytest.mark.parametrize(
    ("name", "lat", "lng"),
    [
        ("Toronto", 43.6532, -79.3832),
        ("Windsor, Ontario (2 miles from Detroit)", 42.3149, -83.0364),
        ("Tijuana (1 mile from the border)", 32.5149, -117.0382),
        ("Ciudad Juarez", 31.6904, -106.4245),
        ("Vancouver", 49.2827, -123.1207),
        ("Gulf of Mexico", 27.0, -90.0),
        ("Atlantic Ocean", 38.0, -70.0),
    ],
)
def test_points_outside_the_usa(boundary, name, lat, lng):
    assert boundary.state_for(lat, lng) is None, name
