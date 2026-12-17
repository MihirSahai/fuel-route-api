"""Find the fuel stations a truck could use along a route. Spec: specs/03-stations-along-route.md.

Everything is vectorised with numpy; the nearest route point for every station comes from one
KD-tree query. Points are unit vectors on a sphere, so straight-line (chord) distance between
them converts exactly to distance along the Earth's surface.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from decimal import Decimal

import numpy as np
from scipy.spatial import cKDTree

from stations.geo import EARTH_RADIUS_MILES
from trips.highways import station_highways
from trips.routing import Route
from trips.us_boundary import UsBoundary

CORRIDOR_MILES = 5.0
HIGHWAY_MATCH_MILES = 20.0
HIGHWAY_WINDOW_MILES = 15.0
FOREIGN_CHECK_EVERY_MILES = 25.0
# Canada and Mexico only touch the contiguous US north of ~41.7° and south of ~32.7°.
_NORTH_BORDER_BAND = 41.6
_SOUTH_BORDER_BAND = 32.8


def to_unit_vectors(lat_deg: np.ndarray, lng_deg: np.ndarray) -> np.ndarray:
    lat, lng = np.radians(lat_deg), np.radians(lng_deg)
    return np.column_stack((np.cos(lat) * np.cos(lng), np.cos(lat) * np.sin(lng), np.sin(lat)))


def chord_to_miles(chord: np.ndarray | float) -> np.ndarray | float:
    return 2 * EARTH_RADIUS_MILES * np.arcsin(np.clip(np.asarray(chord) / 2, 0, 1))


def miles_to_chord(miles: float) -> float:
    return float(2 * np.sin(miles / (2 * EARTH_RADIUS_MILES)))


@dataclass(frozen=True, slots=True)
class Station:
    opis_id: int
    name: str
    address: str
    city: str
    state: str
    price_per_gallon: Decimal
    lat: float
    lng: float
    highways: frozenset[str]


class StationIndex:
    """All stations in memory as arrays. Built once per process."""

    def __init__(self, stations: list[Station]) -> None:
        self.stations = stations
        self.lat = np.array([s.lat for s in stations], dtype=float)
        self.lng = np.array([s.lng for s in stations], dtype=float)
        self.xyz = to_unit_vectors(self.lat, self.lng) if stations else np.empty((0, 3))
        fingerprint = "|".join(f"{s.opis_id}:{s.price_per_gallon}:{s.lat:.5f}:{s.lng:.5f}" for s in stations)
        self.version = hashlib.sha256(fingerprint.encode()).hexdigest()[:10]  # changes when the data does

    @classmethod
    def from_database(cls) -> StationIndex:
        from stations.models import FuelStation

        rows = FuelStation.objects.values_list(
            "opis_id", "name", "address", "city", "state", "price_per_gallon", "lat", "lng"
        )
        return cls(
            [
                Station(opis_id, name, address, city, state, price, lat, lng, station_highways(address, state))
                for opis_id, name, address, city, state, price, lat, lng in rows
            ]
        )

    def __len__(self) -> int:
        return len(self.stations)


@dataclass(slots=True)
class RouteGeometry:
    lat: np.ndarray
    lng: np.ndarray
    xyz: np.ndarray
    miles: np.ndarray  # cumulative, scaled so miles[-1] equals the provider's distance
    stretch_start_miles: np.ndarray = field(default_factory=lambda: np.empty(0))
    stretch_highways: list[frozenset[str]] = field(default_factory=list)

    @classmethod
    def from_route(cls, route: Route) -> RouteGeometry:
        points = np.array(route.points, dtype=float).reshape(-1, 2)
        lat, lng = points[:, 0], points[:, 1]
        xyz = to_unit_vectors(lat, lng)
        steps = chord_to_miles(np.linalg.norm(np.diff(xyz, axis=0), axis=1)) if len(points) > 1 else np.empty(0)
        miles = np.concatenate(([0.0], np.cumsum(steps)))
        if miles[-1] > 0 and route.distance_miles > 0:
            miles *= route.distance_miles / miles[-1]
        starts = [s.start_index for s in route.stretches if s.start_index < len(points)]
        return cls(
            lat=lat,
            lng=lng,
            xyz=xyz,
            miles=miles,
            stretch_start_miles=miles[starts] if starts else np.empty(0),
            stretch_highways=[s.highways for s in route.stretches if s.start_index < len(points)],
        )

    @property
    def total_miles(self) -> float:
        return float(self.miles[-1]) if len(self.miles) else 0.0

    def point_at_mile(self, mile: float) -> tuple[float, float]:
        i = int(np.clip(np.searchsorted(self.miles, mile), 0, len(self.miles) - 1))
        return float(self.lat[i]), float(self.lng[i])

    def highways_near(self, mile: float, window: float) -> frozenset[str]:
        """Highways the route uses between mile - window and mile + window."""
        if not self.stretch_highways:
            return frozenset()
        first = max(int(np.searchsorted(self.stretch_start_miles, mile - window, side="right")) - 1, 0)
        last = int(np.searchsorted(self.stretch_start_miles, mile + window, side="right"))
        return frozenset().union(*self.stretch_highways[first:last])


@dataclass(frozen=True, slots=True)
class CandidateStop:
    station: Station
    mile: float  # where the truck leaves the route for this station
    detour_miles: float  # one way; stopping costs 2 x this in extra driving
    on_route_highway: bool
    distance_to_route_miles: float  # from the station's town centre


def find_candidates(
    geometry: RouteGeometry,
    index: StationIndex,
    corridor_miles: float = CORRIDOR_MILES,
    highway_match_miles: float = HIGHWAY_MATCH_MILES,
    highway_window_miles: float = HIGHWAY_WINDOW_MILES,
) -> list[CandidateStop]:
    if len(geometry.lat) < 2 or len(index) == 0:
        return []
    reach = max(corridor_miles, highway_match_miles)

    # 1. Cheap prefilter: stations inside the route's bounding box plus `reach`.
    lat_margin = reach / 69.0
    lng_margin = lat_margin / max(np.cos(np.radians(np.max(np.abs(geometry.lat)))), 0.1)
    in_box = (
        (index.lat >= geometry.lat.min() - lat_margin)
        & (index.lat <= geometry.lat.max() + lat_margin)
        & (index.lng >= geometry.lng.min() - lng_margin)
        & (index.lng <= geometry.lng.max() + lng_margin)
    )
    station_ids = np.nonzero(in_box)[0]
    if len(station_ids) == 0:
        return []

    # 2. One KD-tree query: nearest route point and distance for every remaining station.
    chord, nearest = cKDTree(geometry.xyz).query(
        index.xyz[station_ids], k=1, distance_upper_bound=miles_to_chord(reach)
    )
    found = np.isfinite(chord)
    distances = chord_to_miles(chord[found])

    # 3. Keep stations close to the route, or on a highway the route uses nearby.
    candidates = []
    for station_id, point, distance in zip(station_ids[found], nearest[found], distances, strict=True):
        station = index.stations[station_id]
        mile = float(geometry.miles[point])
        on_highway = bool(station.highways) and bool(
            station.highways & geometry.highways_near(mile, highway_window_miles)
        )
        if distance <= corridor_miles or (on_highway and distance <= highway_match_miles):
            candidates.append(
                CandidateStop(
                    station=station,
                    mile=mile,
                    detour_miles=0.0 if on_highway else float(distance),
                    on_route_highway=on_highway,
                    distance_to_route_miles=float(distance),
                )
            )
    candidates.sort(key=lambda c: (c.mile, c.station.opis_id))
    return candidates


def foreign_countries_on_route(geometry: RouteGeometry, boundary: UsBoundary) -> list[str]:
    """Neighbouring countries the route passes through (D-13), sampled every 25 miles near the borders."""
    if len(geometry.miles) == 0:
        return []
    targets = np.arange(0.0, geometry.total_miles, FOREIGN_CHECK_EVERY_MILES)
    samples = np.unique(np.searchsorted(geometry.miles, targets).clip(0, len(geometry.miles) - 1))
    countries: set[str] = set()
    for i in samples:
        lat, lng = float(geometry.lat[i]), float(geometry.lng[i])
        if (lat > _NORTH_BORDER_BAND or lat < _SOUTH_BORDER_BAND) and (country := boundary.country_at(lat, lng)):
            countries.add(country)
    return sorted(countries)
