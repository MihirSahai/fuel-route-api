"""Build the long-lived pieces once per process, from settings."""

from __future__ import annotations

from functools import cache

import requests
from django.conf import settings

from stations.city_locator import CityLocator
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


def new_call_budget() -> CallBudget:
    return CallBudget(settings.MAX_EXTERNAL_CALLS)
