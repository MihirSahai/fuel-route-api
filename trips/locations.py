"""Turn a request's start or finish into checked coordinates. Spec: specs/02-routing-and-locations.md.

Offline first: coordinates and "City, ST" text need no network. Only text that can't be resolved
offline goes to an online geocoder, and that call is counted against the request's budget.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace

from stations.city_locator import CityLocator, strip_census_type
from trips.errors import InvalidLocation, LocationNotFound, LocationOutsideUsa
from trips.external_calls import CallBudget
from trips.geocoding import OnlineGeocoder
from trips.us_boundary import UsBoundary

STATE_NAMES = {
    "alabama": "AL", "alaska": "AK", "arizona": "AZ", "arkansas": "AR", "california": "CA",
    "colorado": "CO", "connecticut": "CT", "delaware": "DE", "district of columbia": "DC",
    "florida": "FL", "georgia": "GA", "hawaii": "HI", "idaho": "ID", "illinois": "IL", "indiana": "IN",
    "iowa": "IA", "kansas": "KS", "kentucky": "KY", "louisiana": "LA", "maine": "ME", "maryland": "MD",
    "massachusetts": "MA", "michigan": "MI", "minnesota": "MN", "mississippi": "MS", "missouri": "MO",
    "montana": "MT", "nebraska": "NE", "nevada": "NV", "new hampshire": "NH", "new jersey": "NJ",
    "new mexico": "NM", "new york": "NY", "north carolina": "NC", "north dakota": "ND", "ohio": "OH",
    "oklahoma": "OK", "oregon": "OR", "pennsylvania": "PA", "rhode island": "RI",
    "south carolina": "SC", "south dakota": "SD", "tennessee": "TN", "texas": "TX", "utah": "UT",
    "vermont": "VT", "virginia": "VA", "washington": "WA", "west virginia": "WV", "wisconsin": "WI",
    "wyoming": "WY",
}  # fmt: skip
STATE_CODES = frozenset(STATE_NAMES.values())
STATE_DISPLAY_NAMES = {code: name.title() for name, code in STATE_NAMES.items()}
NOT_CONTIGUOUS = frozenset({"AK", "HI"})
FOREIGN_REGIONS = {
    **dict.fromkeys(
        ["on", "ontario", "qc", "quebec", "bc", "british columbia", "ab", "alberta", "mb", "manitoba",
         "sk", "saskatchewan", "ns", "nova scotia", "nb", "new brunswick", "nl", "newfoundland",
         "pe", "prince edward island", "yt", "yukon", "nt", "nu", "canada"],
        "Canada",
    ),
    **dict.fromkeys(["mx", "mex", "mexico", "méxico"], "Mexico"),
}  # fmt: skip

_COORDINATES = re.compile(r"^(-?\d{1,3}(?:\.\d+)?)\s*,\s*(-?\d{1,3}(?:\.\d+)?)$")
_COUNTRY_SUFFIX = re.compile(r"[,\s]+(usa|us|u\.s\.a?\.?|united states(?: of america)?)$", re.IGNORECASE)
_ZIP_SUFFIX = re.compile(r"\s+\d{5}(?:-\d{4})?$")
CONTIGUOUS_MESSAGE = "Only the contiguous 48 states and DC are supported (the price data has no stations elsewhere)."


@dataclass(frozen=True, slots=True)
class ResolvedLocation:
    query: str
    lat: float
    lng: float
    state: str
    label: str
    resolved_by: str  # coordinates | census_place | census_county_subdivision | geocoder | online:<service>


def _region_key(region: str) -> str:
    return " ".join(region.lower().replace(".", "").split())


def state_code(region: str) -> str | None:
    key = _region_key(region)
    if key.upper() in STATE_CODES:
        return key.upper()
    return STATE_NAMES.get(key)


def split_city_region(text: str) -> tuple[str, str | None]:
    """Split off the state, if there is one.

    'Chicago, IL' -> ('Chicago', 'IL')
    'Salt Lake City Utah' -> ('Salt Lake City', 'Utah')
    'Chicago' -> ('Chicago', None)
    """
    if "," in text:
        city, region = (part.strip() for part in text.rsplit(",", 1))
        return city, _ZIP_SUFFIX.sub("", region).strip() or None
    words = text.split()
    for size in (3, 2, 1):  # longest state name first ("district of columbia", "new york", "texas")
        if len(words) > size:
            region = " ".join(words[-size:])
            if state_code(region) or _region_key(region) in FOREIGN_REGIONS:
                return " ".join(words[:-size]), region
    return text, None


class LocationResolver:
    def __init__(self, locator: CityLocator, boundary: UsBoundary, geocoder: OnlineGeocoder | None) -> None:
        self.locator = locator
        self.boundary = boundary
        self.geocoder = geocoder

    def resolve(self, value: object, field: str, budget: CallBudget) -> ResolvedLocation:
        if isinstance(value, dict):
            lat, lng = _coordinates_from_dict(value, field)
            return self._from_coordinates(lat, lng, f"{lat},{lng}", field)
        if not isinstance(value, str) or not value.strip():
            raise InvalidLocation(
                'Give a place like "Chicago, IL" or coordinates like {"lat": 41.88, "lng": -87.63}.', field
            )
        text = " ".join(value.split())
        if match := _COORDINATES.match(text):
            return self._from_coordinates(float(match[1]), float(match[2]), text, field)
        return self._from_text(text, field, budget)

    def _from_coordinates(
        self, lat: float, lng: float, query: str, field: str, resolved_by: str = "coordinates"
    ) -> ResolvedLocation:
        if not (-90 <= lat <= 90 and -180 <= lng <= 180):
            raise InvalidLocation(f"Coordinates out of range: lat {lat}, lng {lng}.", field)
        state = self.boundary.state_for(lat, lng)
        if state is None:
            country = {"CAN": "Canada", "MEX": "Mexico"}.get(self.boundary.country_at(lat, lng) or "")
            where = f"in {country}" if country else "outside the USA"
            raise LocationOutsideUsa(f"{field.capitalize()} ({lat}, {lng}) is {where}. {CONTIGUOUS_MESSAGE}", field)
        if state in NOT_CONTIGUOUS:
            raise LocationOutsideUsa(
                f"{field.capitalize()} is in {STATE_DISPLAY_NAMES[state]}. {CONTIGUOUS_MESSAGE}", field
            )
        return ResolvedLocation(query, lat, lng, state, f"{lat:.5f}, {lng:.5f} ({state})", resolved_by)

    def _from_text(self, text: str, field: str, budget: CallBudget) -> ResolvedLocation:
        cleaned = _COUNTRY_SUFFIX.sub("", text).strip(" ,")
        city, region = split_city_region(cleaned)
        code = state_code(region) if region else None
        if region and code is None and (country := FOREIGN_REGIONS.get(_region_key(region))):
            raise LocationOutsideUsa(f'"{text}" is in {country}. {CONTIGUOUS_MESSAGE}', field)
        if code in NOT_CONTIGUOUS:
            raise LocationOutsideUsa(f'"{text}" is in {STATE_DISPLAY_NAMES[code]}. {CONTIGUOUS_MESSAGE}', field)
        if code and city:
            centre = self.locator.locate(city, code)
            if centre is not None:
                name = strip_census_type(centre.matched_name) if centre.source != "geocoder" else city
                return ResolvedLocation(text, centre.lat, centre.lng, code, f"{name}, {code}", centre.source)

        if self.geocoder is None:
            raise LocationNotFound(f'Could not find "{text}". Try "City, ST" or coordinates.', field)
        result = self.geocoder.geocode(cleaned, budget)
        if result is None:
            raise LocationNotFound(f'Could not find "{text}" in the USA.', field)
        resolved = self._from_coordinates(result.lat, result.lng, text, field, f"online:{self.geocoder.name}")
        if code and resolved.state != code:
            raise LocationNotFound(f'Could not find "{city}" in {code}.', field)
        return replace(resolved, label=result.label)


def _coordinates_from_dict(value: dict, field: str) -> tuple[float, float]:
    lat = value.get("lat", value.get("latitude"))
    lng = value.get("lng", value.get("lon", value.get("longitude")))
    try:
        return float(lat), float(lng)
    except (TypeError, ValueError):
        raise InvalidLocation('Coordinates need numeric "lat" and "lng".', field) from None
