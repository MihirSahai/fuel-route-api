"""Spec 01, R7 to R9: the load command is offline, complete, sane and repeatable."""

import socket
from decimal import Decimal
from io import StringIO

import pytest
from django.conf import settings
from django.core.management import call_command
from django.db.models import Sum

from stations.city_locator import CityLocator
from stations.geo import in_contiguous_us
from stations.models import FuelStation

pytestmark = pytest.mark.django_db


@pytest.fixture
def no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("load_fuel_stations must not use the network")

    monkeypatch.setattr(socket.socket, "connect", refuse)


def load() -> str:
    out = StringIO()
    call_command("load_fuel_stations", stdout=out)
    return out.getvalue()


def test_loads_every_us_station_offline(no_network):
    output = load()
    assert FuelStation.objects.count() == 6626
    assert "left out (city not found):    0" in output
    assert "Canadian rows dropped:          620" in output


def test_every_station_sits_in_its_own_state():
    load()
    locator = CityLocator.from_directory(settings.REFERENCE_DATA_DIR)
    misplaced = [
        s.opis_id
        for s in FuelStation.objects.all()
        if not (in_contiguous_us(s.lat, s.lng) and locator.within_state(s.state, s.lat, s.lng))
    ]
    assert misplaced == []


def test_merged_station_is_stored_once_with_mean_price():
    load()
    station = FuelStation.objects.get(opis_id=105)
    assert station.price_rows_merged == 6
    assert station.price_per_gallon == Decimal("3.33733333")
    assert station.location_source == FuelStation.LocationSource.CENSUS_PLACE


def test_running_twice_gives_the_same_table():
    load()
    first = (FuelStation.objects.count(), FuelStation.objects.aggregate(total=Sum("price_per_gallon"))["total"])
    load()
    second = (FuelStation.objects.count(), FuelStation.objects.aggregate(total=Sum("price_per_gallon"))["total"])
    assert first == second
