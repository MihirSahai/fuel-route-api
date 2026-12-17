"""Find the centre of a US city offline, from US Census Gazetteer files.

Spec: specs/01-data.md (R5 to R7). Pure Python, no Django.

Lookup order for a (city, state):
  1. Census places (cities, towns, villages, CDPs): exact name, then name without spaces
  2. Census county subdivisions (townships, New England towns): same two tries
  3. Aliases: merged city-county governments by their first part ("Nashville-Davidson" -> "Nashville")
     and names ending in "City" ("Boise City" -> "Boise")
  4. Saved one-time geocoder lookups (data/reference/geocoded_cities.json)

A name that matches several places more than AMBIGUITY_MILES apart is ambiguous and is never
guessed: the lookup moves on to the next step, and if nothing is certain the city stays unplaced.
"""

from __future__ import annotations

import csv
import json
import re
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from stations.geo import haversine_miles

AMBIGUITY_MILES = 25.0

SOURCE_CENSUS_PLACE = "census_place"
SOURCE_CENSUS_COUNTY_SUBDIVISION = "census_county_subdivision"
SOURCE_GEOCODER = "geocoder"

# Type words the Census appends to names ("Abbeville city", "Abanda CDP"). Longest first.
_TYPE_SUFFIXES = sorted(
    (
        "metropolitan government (balance)",
        "consolidated government (balance)",
        "unified government (balance)",
        "metro government (balance)",
        "city and borough",
        "city (balance)",
        "charter township",
        "unorganized territory",
        "urban county",
        "municipality",
        "plantation",
        "(balance)",
        "corporation",
        "government",
        "township",
        "location",
        "purchase",
        "precinct",
        "district",
        "borough",
        "village",
        "grant",
        "gore",
        "city",
        "town",
        "cdp",
        "ccd",
        "ut",
    ),
    key=len,
    reverse=True,
)
# Census LSAD codes for merged city-county governments, whose names join two parts with - or /.
_CONSOLIDATED_LSAD = frozenset({"00", "UC", "UG"})
_CDP_LSAD = "57"  # Census designated place: unincorporated, statistical only
_WORD_EXPANSIONS = {"st": "saint", "ste": "sainte", "ft": "fort", "mt": "mount", "pt": "point"}


def normalize_city(name: str) -> str:
    """Lower-case, drop punctuation, expand St./Ft./Mt.: "St. Johns" -> "saint johns"."""
    text = re.sub(r"[.'’]", "", name.lower())
    text = re.sub(r"[-/,&]", " ", text)
    return " ".join(_WORD_EXPANSIONS.get(word, word) for word in text.split())


def _compact(key: str) -> str:
    """Ignore spacing differences: "mc calla" and "mccalla" both become "mccalla"."""
    return key.replace(" ", "")


def strip_census_type(name: str) -> str:
    lowered = name.lower()
    for suffix in _TYPE_SUFFIXES:
        if lowered.endswith(" " + suffix):
            return name[: -(len(suffix) + 1)].strip()
    return name.strip()


@dataclass(frozen=True, slots=True)
class GazetteerEntry:
    state: str
    name: str
    lsad: str
    lat: float
    lng: float
    land_sqmi: float


@dataclass(frozen=True, slots=True)
class CityCentre:
    lat: float
    lng: float
    source: str
    matched_name: str


def _aliases(entry: GazetteerEntry, base: str) -> set[str]:
    aliases = set()
    if entry.lsad in _CONSOLIDATED_LSAD and re.search(r"[-/]", base):
        aliases.add(normalize_city(re.split(r"[-/]", base, maxsplit=1)[0]))
    if base.lower().endswith(" city"):
        aliases.add(normalize_city(base[: -len(" city")]))
    return aliases


class _GazetteerIndex:
    def __init__(self, entries: Iterable[GazetteerEntry], source: str) -> None:
        self.source = source
        self.exact: dict[tuple[str, str], list[GazetteerEntry]] = defaultdict(list)
        self.compact: dict[tuple[str, str], list[GazetteerEntry]] = defaultdict(list)
        self.alias: dict[tuple[str, str], list[GazetteerEntry]] = defaultdict(list)
        self.state_bounds: dict[str, tuple[float, float, float, float]] = {}
        for entry in entries:
            base = strip_census_type(entry.name)
            key = normalize_city(base)
            self.exact[(entry.state, key)].append(entry)
            self.compact[(entry.state, _compact(key))].append(entry)
            for alias in _aliases(entry, base):
                self.alias[(entry.state, alias)].append(entry)
            self._extend_bounds(entry)

    def _extend_bounds(self, entry: GazetteerEntry) -> None:
        current = self.state_bounds.get(entry.state)
        if current is None:
            self.state_bounds[entry.state] = (entry.lat, entry.lat, entry.lng, entry.lng)
            return
        min_lat, max_lat, min_lng, max_lng = current
        self.state_bounds[entry.state] = (
            min(min_lat, entry.lat),
            max(max_lat, entry.lat),
            min(min_lng, entry.lng),
            max(max_lng, entry.lng),
        )

    def find(self, table: Mapping[tuple[str, str], list[GazetteerEntry]], key: tuple[str, str]) -> CityCentre | None:
        candidates = table.get(key)
        if not candidates:
            return None
        best = max(candidates, key=lambda e: e.land_sqmi)
        if any(haversine_miles(best.lat, best.lng, c.lat, c.lng) > AMBIGUITY_MILES for c in candidates):
            # Same name, far-apart places. Mailing addresses name the incorporated municipality,
            # so if exactly one candidate is incorporated (not a CDP) it is the one; else don't guess.
            incorporated = [c for c in candidates if c.lsad and c.lsad != _CDP_LSAD]
            if len(incorporated) != 1:
                return None
            best = incorporated[0]
        return CityCentre(best.lat, best.lng, self.source, best.name)


def read_gazetteer_csv(path: Path) -> list[GazetteerEntry]:
    with path.open(encoding="utf-8", newline="") as handle:
        return [
            GazetteerEntry(
                state=row["state"],
                name=row["name"],
                lsad=row["lsad"],
                lat=float(row["lat"]),
                lng=float(row["lng"]),
                land_sqmi=float(row["land_sqmi"]),
            )
            for row in csv.DictReader(handle)
        ]


def geocoded_key(city: str, state: str) -> str:
    return f"{state.upper()}|{normalize_city(city)}"


class CityLocator:
    def __init__(
        self,
        places: Iterable[GazetteerEntry],
        county_subdivisions: Iterable[GazetteerEntry],
        geocoded: Mapping[str, Mapping[str, object]] | None = None,
    ) -> None:
        self._places = _GazetteerIndex(places, SOURCE_CENSUS_PLACE)
        self._subdivisions = _GazetteerIndex(county_subdivisions, SOURCE_CENSUS_COUNTY_SUBDIVISION)
        self.geocoded: dict[str, Mapping[str, object]] = dict(geocoded or {})

    @classmethod
    def from_directory(cls, reference_dir: Path) -> CityLocator:
        geocoded_path = reference_dir / "geocoded_cities.json"
        geocoded = json.loads(geocoded_path.read_text()) if geocoded_path.exists() else {}
        return cls(
            read_gazetteer_csv(reference_dir / "us_places.csv"),
            read_gazetteer_csv(reference_dir / "us_county_subdivisions.csv"),
            geocoded,
        )

    def locate(self, city: str, state: str) -> CityCentre | None:
        state = state.upper()
        key = normalize_city(city)
        for index in (self._places, self._subdivisions):
            for table, lookup in ((index.exact, key), (index.compact, _compact(key))):
                if found := index.find(table, (state, lookup)):
                    return found
        for index in (self._places, self._subdivisions):
            if found := index.find(index.alias, (state, key)):
                return found
        saved = self.geocoded.get(geocoded_key(city, state))
        if saved is not None:
            return CityCentre(float(saved["lat"]), float(saved["lng"]), SOURCE_GEOCODER, str(saved["label"]))
        return None

    def within_state(self, state: str, lat: float, lng: float, margin_degrees: float = 0.3) -> bool:
        """True if the point lies inside the box spanned by the state's Census places (plus a margin)."""
        bounds = self._places.state_bounds.get(state.upper())
        if bounds is None:
            return False
        min_lat, max_lat, min_lng, max_lng = bounds
        return (
            min_lat - margin_degrees <= lat <= max_lat + margin_degrees
            and min_lng - margin_degrees <= lng <= max_lng + margin_degrees
        )
