"""Build the long-lived pieces once per process, from settings."""

from __future__ import annotations

import hashlib
import logging
import time
from functools import cache

import requests
from django.conf import settings
from django.core.cache import cache as django_cache
from django.db import DatabaseError

from stations.city_locator import CityLocator
from trips.corridor import StationIndex
from trips.errors import StationsNotLoaded
from trips.external_calls import CallBudget
from trips.geocoding import GeocodeResult, NominatimGeocoder, OnlineGeocoder, OpenRouteServiceGeocoder
from trips.locations import LocationResolver
from trips.routing import FallbackRouter, LatLng, OpenRouteServiceProvider, OsrmProvider, Route, RoutingProvider
from trips.us_boundary import us_boundary

logger = logging.getLogger("trips")
_NOT_FOUND = "not-found"


def _cache_key(prefix: str, text: str) -> str:
    return f"{prefix}:{hashlib.sha256(text.encode()).hexdigest()[:24]}"


class CachedRouter:
    """Remembers routes by start and finish (spec 07, R3). A cache hit makes no external call."""

    def __init__(self, inner: FallbackRouter) -> None:
        self.inner = inner
        self.providers = inner.providers

    def route(self, start: LatLng, finish: LatLng, budget: CallBudget) -> Route:
        names = ",".join(f"{p.name}/{p.profile}" for p in self.providers)
        key = _cache_key("route", f"{start[0]:.5f},{start[1]:.5f}|{finish[0]:.5f},{finish[1]:.5f}|{names}")
        cached = django_cache.get(key)
        if cached is not None:
            return cached
        route = self.inner.route(start, finish, budget)
        django_cache.set(key, route, timeout=settings.ROUTE_CACHE_SECONDS)
        return route


class CachedGeocoder:
    """Remembers online lookups by their text (spec 07, R4): found for 30 days, not found for an hour."""

    def __init__(self, inner: OnlineGeocoder) -> None:
        self.inner = inner
        self.name = inner.name

    def geocode(self, text: str, budget: CallBudget) -> GeocodeResult | None:
        key = _cache_key("geocode", f"{self.name}|{' '.join(text.lower().split())}")
        cached = django_cache.get(key)
        if cached is not None:
            return None if cached == _NOT_FOUND else cached
        result = self.inner.geocode(text, budget)
        timeout = settings.GEOCODE_CACHE_SECONDS if result else 3600
        django_cache.set(key, result if result is not None else _NOT_FOUND, timeout=timeout)
        return result


@cache
def http_session() -> requests.Session:
    """One pooled session per process, so repeated calls reuse TCP/TLS connections."""
    return requests.Session()


def _timeout() -> tuple[float, float]:
    return (settings.ROUTING_CONNECT_TIMEOUT_SECONDS, settings.ROUTING_READ_TIMEOUT_SECONDS)


@cache
def router() -> CachedRouter:
    providers: list[RoutingProvider] = []
    if settings.ORS_API_KEY:
        providers.append(
            OpenRouteServiceProvider(settings.ORS_API_KEY, settings.ORS_BASE_URL, http_session(), _timeout())
        )
    providers.append(OsrmProvider(settings.OSRM_BASE_URL, http_session(), _timeout()))
    return CachedRouter(FallbackRouter(providers))


@cache
def location_resolver() -> LocationResolver:
    geocoder: OnlineGeocoder | None = None
    if settings.ONLINE_GEOCODING_ENABLED:
        geocoder = CachedGeocoder(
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


def warm_up() -> None:
    """Load everything a request needs before the first one arrives (spec 07, R1). Never raises."""
    started = time.perf_counter()
    try:
        location_resolver()
        router()
        stations = len(station_index())
    except (StationsNotLoaded, DatabaseError) as error:
        logger.warning("Started without fuel stations (%s). Run: python manage.py load_fuel_stations", error)
        return
    logger.info(
        "Ready: %d stations and offline place data loaded in %.0f ms", stations, (time.perf_counter() - started) * 1000
    )
