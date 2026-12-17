"""Online geocoders, used only when a place can't be resolved offline (spec 02, R3).

Each lookup is one external call, counted against the request's budget.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

import requests

from trips.errors import GeocodingUnavailable
from trips.external_calls import CallBudget

NOMINATIM_USER_AGENT = "fuel-route-api/1.0 (take-home demo)"


@dataclass(frozen=True, slots=True)
class GeocodeResult:
    lat: float
    lng: float
    label: str


class OnlineGeocoder(Protocol):
    name: str

    def geocode(self, text: str, budget: CallBudget) -> GeocodeResult | None: ...


def _get_json(session: requests.Session, url: str, params: dict, timeout, service: str, headers=None):
    try:
        response = session.get(url, params=params, headers=headers, timeout=timeout)
    except requests.RequestException as error:
        raise GeocodingUnavailable(f"{service} geocoder unreachable: {error.__class__.__name__}") from error
    if response.status_code != 200:
        raise GeocodingUnavailable(f"{service} geocoder error (HTTP {response.status_code}).")
    return response.json()


class NominatimGeocoder:
    name = "nominatim"

    def __init__(self, session: requests.Session, timeout, base_url: str = "https://nominatim.openstreetmap.org"):
        self.session = session
        self.timeout = timeout
        self.base_url = base_url.rstrip("/")

    def geocode(self, text: str, budget: CallBudget) -> GeocodeResult | None:
        params = {"q": text, "format": "jsonv2", "countrycodes": "us", "limit": "1"}
        with budget.call(self.name, "geocode"):
            results = _get_json(
                self.session,
                f"{self.base_url}/search",
                params,
                self.timeout,
                "OpenStreetMap",
                headers={"User-Agent": NOMINATIM_USER_AGENT},
            )
        if not results:
            return None
        best = results[0]
        return GeocodeResult(float(best["lat"]), float(best["lon"]), best.get("display_name", text))


class OpenRouteServiceGeocoder:
    name = "openrouteservice"

    def __init__(self, api_key: str, base_url: str, session: requests.Session, timeout):
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.session = session
        self.timeout = timeout

    def geocode(self, text: str, budget: CallBudget) -> GeocodeResult | None:
        params = {"api_key": self.api_key, "text": text, "boundary.country": "US", "size": "1"}
        with budget.call(self.name, "geocode"):
            body = _get_json(self.session, f"{self.base_url}/geocode/search", params, self.timeout, "OpenRouteService")
        features = body.get("features") or []
        if not features:
            return None
        lng, lat = features[0]["geometry"]["coordinates"][:2]
        return GeocodeResult(float(lat), float(lng), features[0].get("properties", {}).get("label", text))
