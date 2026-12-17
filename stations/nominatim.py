"""One-time city lookups with OpenStreetMap Nominatim, for the few places the Census files don't list.

Used only by `load_fuel_stations --fill-missing-online`, run once by the developer; the results
are saved to data/reference/geocoded_cities.json and committed. Never called during an API request.
Usage policy: https://operations.osmfoundation.org/policies/nominatim/ (max 1 request per second).
"""

from __future__ import annotations

import time
from dataclasses import dataclass

import requests

SEARCH_URL = "https://nominatim.openstreetmap.org/search"
USER_AGENT = "fuel-route-takehome/1.0 (one-time city centre lookup)"
SECONDS_BETWEEN_REQUESTS = 1.1


@dataclass(frozen=True, slots=True)
class GeocodedCity:
    lat: float
    lng: float
    label: str


class NominatimClient:
    def __init__(self, timeout_seconds: float = 15.0) -> None:
        self.timeout_seconds = timeout_seconds
        self._last_request_at = 0.0
        self._session = requests.Session()
        self._session.headers["User-Agent"] = USER_AGENT

    def lookup_city(self, city: str, state: str) -> GeocodedCity | None:
        """Find a populated place by name inside one US state; None if not found there."""
        for extra in ({"featureType": "settlement"}, {}):
            for result in self._search({"q": f"{city}, {state}, USA", **extra}):
                if result.get("address", {}).get("ISO3166-2-lvl4") == f"US-{state.upper()}":
                    return GeocodedCity(float(result["lat"]), float(result["lon"]), result["display_name"])
        return None

    def _search(self, params: dict[str, str]) -> list[dict]:
        wait = SECONDS_BETWEEN_REQUESTS - (time.monotonic() - self._last_request_at)
        if wait > 0:
            time.sleep(wait)
        query = {**params, "format": "jsonv2", "addressdetails": "1", "countrycodes": "us", "limit": "5"}
        try:
            response = self._session.get(SEARCH_URL, params=query, timeout=self.timeout_seconds)
            response.raise_for_status()
            return response.json()
        finally:
            self._last_request_at = time.monotonic()
