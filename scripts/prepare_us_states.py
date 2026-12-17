"""Convert the US Census state boundary KML into the compact JSON committed in data/reference/.

Run once by the developer; reviewers never need to. Source (public domain), Cartographic Boundary
Files, states, 1:5,000,000: https://www2.census.gov/geo/tiger/GENZ2025/kml/cb_2025_us_state_5m.zip

    python scripts/prepare_us_states.py cb_2025_us_state_5m.kml data/reference/us_states_5m.json
"""

from __future__ import annotations

import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

KML = "{http://www.opengis.net/kml/2.2}"
# 50 states + DC (spec 00, D-11). Puerto Rico and island areas are left out.
US_STATES = frozenset(
    (
        "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO "
        "MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY"
    ).split()
)


def parse_ring(text: str) -> list[list[float]]:
    ring = []
    for triple in text.split():
        lng, lat, *_ = triple.split(",")
        ring.append([round(float(lng), 4), round(float(lat), 4)])
    return ring


def convert(kml_path: Path) -> dict[str, list[list[list[float]]]]:
    states: dict[str, list[list[list[float]]]] = {}
    for placemark in ET.parse(kml_path).iter(f"{KML}Placemark"):
        code = next(
            (data.text for data in placemark.iter(f"{KML}SimpleData") if data.get("name") == "STUSPS"),
            None,
        )
        if code not in US_STATES:
            continue
        rings = [parse_ring(c.text) for c in placemark.iter(f"{KML}coordinates") if c.text]
        states[code] = rings  # outer rings and holes together: point-in-polygon uses the even-odd rule
    return dict(sorted(states.items()))


def main() -> None:
    source, destination = Path(sys.argv[1]), Path(sys.argv[2])
    states = convert(source)
    destination.write_text(json.dumps(states, separators=(",", ":")))
    rings = sum(len(r) for r in states.values())
    points = sum(len(ring) for r in states.values() for ring in r)
    print(f"{len(states)} states, {rings} rings, {points} points -> {destination}")


if __name__ == "__main__":
    main()
