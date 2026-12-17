"""Which US state is a point in? Offline, from US Census state boundaries (1:5,000,000).

Spec: specs/02-routing-and-locations.md. Pure Python, no Django.

The boundaries are generalised, so a point right on a coast or a lakefront can fall a little outside
its state. `state_for` therefore also accepts a point within TOLERANCE_MILES of a state, but only if
the point is not on Canadian or Mexican land (Natural Earth outlines), so Windsor and Tijuana stay out.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from functools import cache
from pathlib import Path

TOLERANCE_MILES = 2.0
CONTIGUOUS_EXCLUDED = frozenset({"AK", "HI"})
_MILES_PER_DEGREE_LAT = 69.0


@dataclass(frozen=True, slots=True)
class _Ring:
    points: tuple[tuple[float, float], ...]  # (lng, lat)
    min_lng: float
    max_lng: float
    min_lat: float
    max_lat: float

    def contains_bbox(self, lng: float, lat: float) -> bool:
        return self.min_lng <= lng <= self.max_lng and self.min_lat <= lat <= self.max_lat

    def crossings(self, lng: float, lat: float) -> int:
        """Ray casting: count edges crossed by a ray from the point towards +lng."""
        count = 0
        points = self.points
        j = len(points) - 1
        for i in range(len(points)):
            xi, yi = points[i]
            xj, yj = points[j]
            if (yi > lat) != (yj > lat) and lng < (xj - xi) * (lat - yi) / (yj - yi) + xi:
                count += 1
            j = i
        return count


def _ring(raw: list[list[float]]) -> _Ring:
    points = tuple((p[0], p[1]) for p in raw)
    lngs = [p[0] for p in points]
    lats = [p[1] for p in points]
    return _Ring(points, min(lngs), max(lngs), min(lats), max(lats))


def _region_at(regions: dict[str, list[_Ring]], lat: float, lng: float) -> str | None:
    """The region whose rings contain the point (even-odd rule, so holes work)."""
    for code, rings in regions.items():
        if sum(r.crossings(lng, lat) for r in rings if r.contains_bbox(lng, lat)) % 2 == 1:
            return code
    return None


class UsBoundary:
    def __init__(
        self,
        states: dict[str, list[list[list[float]]]],
        neighbours: dict[str, list[list[list[float]]]] | None = None,
    ) -> None:
        self._states = {code: [_ring(r) for r in rings] for code, rings in states.items()}
        self._neighbours = {code: [_ring(r) for r in rings] for code, rings in (neighbours or {}).items()}

    @classmethod
    def from_files(cls, states_path: Path, neighbours_path: Path | None = None) -> UsBoundary:
        neighbours = json.loads(neighbours_path.read_text()) if neighbours_path else None
        return cls(json.loads(states_path.read_text()), neighbours)

    def state_at(self, lat: float, lng: float) -> str | None:
        """The state whose boundary contains the point exactly."""
        return _region_at(self._states, lat, lng)

    def country_at(self, lat: float, lng: float) -> str | None:
        """'CAN' or 'MEX' if the point is on that neighbour's land, else None."""
        return _region_at(self._neighbours, lat, lng)

    def state_for(self, lat: float, lng: float) -> str | None:
        """Like state_at, but also accepts points within TOLERANCE_MILES of a state (coasts, rivers)."""
        if found := self.state_at(lat, lng):
            return found
        if self.country_at(lat, lng):
            return None
        d_lat = TOLERANCE_MILES / _MILES_PER_DEGREE_LAT
        d_lng = d_lat / max(math.cos(math.radians(lat)), 0.01)
        for k in range(8):
            angle = k * math.pi / 4
            if found := self.state_at(lat + d_lat * math.sin(angle), lng + d_lng * math.cos(angle)):
                return found
        return None


@cache
def us_boundary(reference_dir: Path) -> UsBoundary:
    """Loaded once per process."""
    return UsBoundary.from_files(reference_dir / "us_states_5m.json", reference_dir / "neighbour_countries.json")
