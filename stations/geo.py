"""Small geometry helpers shared across the project. Pure Python."""

from __future__ import annotations

import math

EARTH_RADIUS_MILES = 3958.7613

# Contiguous United States, with a small margin (spec 00, D-11).
CONTIGUOUS_US_BOUNDS = {"min_lat": 24.0, "max_lat": 49.6, "min_lng": -125.0, "max_lng": -66.5}


def haversine_miles(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance between two points, in miles."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = phi2 - phi1
    d_lambda = math.radians(lng2 - lng1)
    a = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    return 2 * EARTH_RADIUS_MILES * math.asin(min(1.0, math.sqrt(a)))


def in_contiguous_us(lat: float, lng: float) -> bool:
    b = CONTIGUOUS_US_BOUNDS
    return b["min_lat"] <= lat <= b["max_lat"] and b["min_lng"] <= lng <= b["max_lng"]
