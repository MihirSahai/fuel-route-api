"""Extract Canada and Mexico outlines from Natural Earth into data/reference/neighbour_countries.json.

Run once by the developer. Source (public domain): Natural Earth 1:50m Admin 0 countries,
https://github.com/nvkelso/natural-earth-vector/blob/master/geojson/ne_50m_admin_0_countries.geojson

Used so that a point on Canadian or Mexican land just across the border (Windsor, Tijuana) is never
mistaken for a US point by the coastal tolerance in trips/us_boundary.py.

    python scripts/prepare_neighbour_countries.py \
        ne_50m_admin_0_countries.geojson data/reference/neighbour_countries.json
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

COUNTRIES = ("CAN", "MEX")


def main() -> None:
    source, destination = Path(sys.argv[1]), Path(sys.argv[2])
    features = json.loads(source.read_text())["features"]
    out: dict[str, list[list[list[float]]]] = {}
    for feature in features:
        code = feature["properties"].get("ADM0_A3")
        if code not in COUNTRIES:
            continue
        geometry = feature["geometry"]
        polygons = geometry["coordinates"] if geometry["type"] == "MultiPolygon" else [geometry["coordinates"]]
        out[code] = [[[round(x, 3), round(y, 3)] for x, y in ring] for polygon in polygons for ring in polygon]
    destination.write_text(json.dumps(out, separators=(",", ":")))
    print({code: sum(len(r) for r in rings) for code, rings in out.items()}, "points ->", destination)


if __name__ == "__main__":
    main()
