"""Normalise highway names so a station's address can be matched to the roads a route uses (spec 03).

Station address (price CSV)        Route (OSRM ref / OpenRouteService name)     Normalised
"I-80, EXIT 47B"                   "I 80", "I 80 Expr", "Interstate 80"        "I 80"
"US-6"                             "US 6", "I 80; US 6"                        "US 6"
"SR-28" in PA                      "PA 28", "PA 28 Truck"                      "PA 28"
"""

from __future__ import annotations

import re

_STATION_TOKEN = re.compile(r"\b(INTERSTATE|IH|I|US|SR|SH|ST|HWY|HIGHWAY|STATE ROUTE|RT|ROUTE)[\s-]*(\d{1,4})\b")
_ROUTE_TOKEN = re.compile(r"\b(INTERSTATE|I|US|[A-Z]{2})[\s-]*(\d{1,4})\b")
_INTERSTATE = {"I", "IH", "INTERSTATE"}


def station_highways(address: str, state: str) -> frozenset[str]:
    """Highways named in a price-file address; state routes take the station's state as prefix."""
    found = set()
    for kind, number in _STATION_TOKEN.findall(address.upper()):
        if kind in _INTERSTATE:
            found.add(f"I {int(number)}")
        elif kind == "US":
            found.add(f"US {int(number)}")
        else:
            found.add(f"{state.upper()} {int(number)}")
    return frozenset(found)


def route_highways(ref: str) -> frozenset[str]:
    """Highways in a provider's road reference or name, e.g. "I 80; US 6" -> {"I 80", "US 6"}."""
    found = set()
    for part in re.split(r"[;,/]", ref.upper()):
        for kind, number in _ROUTE_TOKEN.findall(part):
            found.add(f"I {int(number)}" if kind in _INTERSTATE else f"{kind} {int(number)}")
    return frozenset(found)
