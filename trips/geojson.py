"""Map output: a simplified route line and the stops as GeoJSON. Spec: specs/06-map.md.

GeoJSON coordinates are [lng, lat]; everywhere else in the code points are (lat, lng).
"""

from __future__ import annotations

import numpy as np

SIMPLIFY_TOLERANCE_MILES = 0.02  # about 30 m: invisible at any zoom a trip map is viewed at
_MILES_PER_DEGREE = 69.0


def simplify(lat: np.ndarray, lng: np.ndarray, tolerance_miles: float = SIMPLIFY_TOLERANCE_MILES) -> np.ndarray:
    """Douglas-Peucker on a local flat projection. Returns the indices of the points to keep."""
    count = len(lat)
    if count <= 2:
        return np.arange(count)
    # Equirectangular projection to miles around the route's mean latitude: accurate enough for a
    # tolerance of tens of metres.
    x = np.radians(lng) * np.cos(np.radians(lat.mean())) * (180 / np.pi) * _MILES_PER_DEGREE
    y = lat * _MILES_PER_DEGREE
    keep = np.zeros(count, dtype=bool)
    keep[0] = keep[-1] = True
    stack = [(0, count - 1)]
    while stack:
        first, last = stack.pop()
        if last - first < 2:
            continue
        dx, dy = x[last] - x[first], y[last] - y[first]
        px, py = x[first + 1 : last] - x[first], y[first + 1 : last] - y[first]
        length = np.hypot(dx, dy)
        distance = np.abs(px * dy - py * dx) / length if length > 0 else np.hypot(px, py)
        worst = int(np.argmax(distance))
        if distance[worst] > tolerance_miles:
            split = first + 1 + worst
            keep[split] = True
            stack.append((first, split))
            stack.append((split, last))
    return np.nonzero(keep)[0]


def _point(lat: float, lng: float, properties: dict) -> dict:
    return {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [round(lng, 5), round(lat, 5)]},
        "properties": properties,
    }


def route_feature_collection(
    lat: np.ndarray, lng: np.ndarray, start: dict, finish: dict, stops: list[dict], route_properties: dict
) -> dict:
    kept = simplify(lat, lng)
    line = [[round(float(lng[i]), 5), round(float(lat[i]), 5)] for i in kept]
    features = [
        {
            "type": "Feature",
            "geometry": {"type": "LineString", "coordinates": line},
            "properties": {
                "kind": "route",
                "points": len(line),
                "points_before_simplifying": len(lat),
                **route_properties,
            },
        },
        _point(start["lat"], start["lng"], {"kind": "start", "label": start["label"]}),
        _point(finish["lat"], finish["lng"], {"kind": "finish", "label": finish["label"]}),
    ]
    for stop in stops:
        properties = {"kind": "fuel_stop", **{k: v for k, v in stop.items() if k not in {"lat", "lng"}}}
        features.append(_point(stop["lat"], stop["lng"], properties))
    return {"type": "FeatureCollection", "features": features}
