"""Road routing through a free provider, behind one small interface. Spec: specs/02-routing-and-locations.md.

OpenRouteService (truck profile, needs a free key) is used when configured; OSRM's public server
(no key) is the default and the fallback. Every HTTP request goes through a CallBudget.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

import requests

from trips import polyline
from trips.errors import CallBudgetExceeded, NoRouteFound, RoutingUnavailable
from trips.external_calls import CallBudget

METERS_PER_MILE = 1609.344
LatLng = tuple[float, float]


@dataclass(frozen=True, slots=True)
class Route:
    points: list[LatLng]  # (lat, lng), start to finish, full resolution
    distance_miles: float
    duration_hours: float
    provider: str
    profile: str


class RoutingProvider(Protocol):
    name: str

    def route(self, start: LatLng, finish: LatLng, budget: CallBudget) -> Route: ...


class OsrmProvider:
    name = "osrm"
    profile = "driving"

    def __init__(self, base_url: str, session: requests.Session, timeout: tuple[float, float]) -> None:
        self.base_url = base_url.rstrip("/")
        self.session = session
        self.timeout = timeout

    def route(self, start: LatLng, finish: LatLng, budget: CallBudget) -> Route:
        coordinates = f"{start[1]:.6f},{start[0]:.6f};{finish[1]:.6f},{finish[0]:.6f}"
        url = f"{self.base_url}/route/v1/{self.profile}/{coordinates}"
        params = {"overview": "full", "geometries": "polyline6", "steps": "false"}
        with budget.call(self.name, "route"):
            try:
                response = self.session.get(url, params=params, timeout=self.timeout)
            except requests.RequestException as error:
                raise RoutingUnavailable(f"OSRM routing server unreachable: {error.__class__.__name__}") from error
            try:
                body = response.json()
            except ValueError:
                body = {}
            code = body.get("code")
            if code in {"NoRoute", "NoSegment"}:
                raise NoRouteFound("No road route connects the start and finish.")
            if response.status_code != 200 or code != "Ok":
                raise RoutingUnavailable(f"OSRM routing server error (HTTP {response.status_code}, {code}).")
        best = body["routes"][0]
        return Route(
            points=polyline.decode(best["geometry"], precision=6),
            distance_miles=best["distance"] / METERS_PER_MILE,
            duration_hours=best["duration"] / 3600,
            provider=self.name,
            profile=self.profile,
        )


class OpenRouteServiceProvider:
    name = "openrouteservice"
    profile = "driving-hgv"
    _UNROUTABLE_POINT = 2010  # "could not find routable point within a radius"
    _NO_ROUTE = 2009  # "route could not be found"
    SNAP_RADIUS_METERS = 5000  # city centres can be a few km from a truck-legal road

    def __init__(self, api_key: str, base_url: str, session: requests.Session, timeout: tuple[float, float]) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.session = session
        self.timeout = timeout

    def route(self, start: LatLng, finish: LatLng, budget: CallBudget) -> Route:
        url = f"{self.base_url}/v2/directions/{self.profile}/geojson"
        payload = {
            "coordinates": [[start[1], start[0]], [finish[1], finish[0]]],
            "instructions": False,
            "radiuses": [self.SNAP_RADIUS_METERS, self.SNAP_RADIUS_METERS],
        }
        headers = {"Authorization": self.api_key, "Content-Type": "application/json"}
        with budget.call(self.name, "route"):
            try:
                response = self.session.post(url, json=payload, headers=headers, timeout=self.timeout)
            except requests.RequestException as error:
                raise RoutingUnavailable(f"OpenRouteService unreachable: {error.__class__.__name__}") from error
            try:
                body = response.json()
            except ValueError:
                body = {}
            if response.status_code != 200:
                error = body.get("error") if isinstance(body.get("error"), dict) else {}
                if error.get("code") in {self._UNROUTABLE_POINT, self._NO_ROUTE}:
                    raise NoRouteFound(f"No truck route found: {error.get('message', 'unroutable point')}")
                raise RoutingUnavailable(
                    f"OpenRouteService error (HTTP {response.status_code}): {error.get('message') or body}"
                )
        feature = body["features"][0]
        summary = feature["properties"]["summary"]
        return Route(
            points=[(lat, lng) for lng, lat, *_ in feature["geometry"]["coordinates"]],
            distance_miles=summary.get("distance", 0.0) / METERS_PER_MILE,
            duration_hours=summary.get("duration", 0.0) / 3600,
            provider=self.name,
            profile=self.profile,
        )


class FallbackRouter:
    """Try each provider in order; move on when one fails, as long as the call budget allows."""

    def __init__(self, providers: list[RoutingProvider]) -> None:
        if not providers:
            raise ValueError("FallbackRouter needs at least one provider")
        self.providers = providers

    def route(self, start: LatLng, finish: LatLng, budget: CallBudget) -> Route:
        failures: list[RoutingUnavailable | NoRouteFound] = []
        for provider in self.providers:
            if budget.remaining <= 0:
                break
            try:
                return provider.route(start, finish, budget)
            except CallBudgetExceeded:
                break
            except (RoutingUnavailable, NoRouteFound) as error:
                failures.append(error)
        no_route = [f for f in failures if isinstance(f, NoRouteFound)]
        if no_route:
            raise no_route[-1]
        if failures:
            raise failures[-1]
        raise CallBudgetExceeded("No external calls left in this request's budget for routing.")
