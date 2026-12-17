"""Build the long-lived pieces once per process, from settings."""

from __future__ import annotations

from functools import cache

import requests
from django.conf import settings

from stations.city_locator import CityLocator
from trips.corridor import StationIndex
from trips.errors import StationsNotLoaded
from trips.external_calls import CallBudget
from trips.geocoding import NominatimGeocoder, OnlineGeocoder, OpenRouteServiceGeocoder
from trips.locations import LocationResolver
from trips.routing import FallbackRouter, OpenRouteServiceProvider, OsrmProvider, RoutingProvider
from trips.us_boundary import us_boundary


@cache
def http_session() -> requests.Session:
    """One pooled session per process, so repeated calls reuse TCP/TLS connections."""
    return requests.Session()


def _timeout() -> tuple[float, float]:
    return (settings.ROUTING_CONNECT_TIMEOUT_SECONDS, settings.ROUTING_READ_TIMEOUT_SECONDS)


@cache
def router() -> FallbackRouter:
    providers: list[RoutingProvider] = []
    if settings.ORS_API_KEY:
        providers.append(
            OpenRouteServiceProvider(settings.ORS_API_KEY, settings.ORS_BASE_URL, http_session(), _timeout())
        )
    providers.append(OsrmProvider(settings.OSRM_BASE_URL, http_session(), _timeout()))
    return FallbackRouter(providers)


@cache
def location_resolver() -> LocationResolver:
    geocoder: OnlineGeocoder | None = None
    if settings.ONLINE_GEOCODING_ENABLED:
        geocoder = (
            OpenRouteServiceGeocoder(settings.ORS_API_KEY, settings.ORS_BASE_URL, http_session(), _timeout())
            if settings.ORS_API_KEY
            else NominatimGeocoder(http_session(), _timeout())
        )
    return LocationResolver(
        CityLocator.from_directory(settings.REFERENCE_DATA_DIR),
        us_boundary(settings.REFERENCE_DATA_DIR),
        geocoder,
    )


_station_index: StationIndex | None = None


def station_index() -> StationIndex:
    """All stations in memory, built on first use and kept for the life of the process."""
    global _station_index
    if _station_index is None:
        index = StationIndex.from_database()
        if len(index) == 0:  # not cached, so loading stations later works without a restart
            raise StationsNotLoaded("No fuel stations loaded. Run: python manage.py load_fuel_stations")
        _station_index = index
    return _station_index


def reset_station_index() -> None:
    global _station_index
    _station_index = None


def routing_providers_description() -> str:
    return " then ".join(f"{p.name} ({p.profile})" for p in router().providers)


def new_call_budget() -> CallBudget:
    return CallBudget(settings.MAX_EXTERNAL_CALLS)
