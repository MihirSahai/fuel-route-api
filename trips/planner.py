"""Plan one trip end to end: locations -> route -> stations along it -> cheapest fuel plan. Spec: specs/05-api.md."""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field

from django.conf import settings

from stations.geo import haversine_miles
from trips import services
from trips.corridor import RouteGeometry, find_candidates, foreign_countries_on_route
from trips.external_calls import CallBudget, ExternalCall
from trips.locations import ResolvedLocation
from trips.optimizer import FuelPlan, NoFuelInRange, StopOption, plan_fuel
from trips.routing import Route
from trips.us_boundary import us_boundary

SAME_PLACE_MILES = 0.1


@dataclass(slots=True)
class TripPlan:
    plan_id: str
    start: ResolvedLocation
    finish: ResolvedLocation
    route: Route
    geometry: RouteGeometry
    plan: FuelPlan
    cheapest: FuelPlan | None  # the pure-cheapest plan, when the stop cost changed the answer
    stop_cost_usd: float
    candidate_count: int
    countries_crossed: list[str]
    external_calls: list[ExternalCall]
    timings_ms: dict[str, float] = field(default_factory=dict)
    route_cache_hit: bool = False


def plan_id_for(start: ResolvedLocation, finish: ResolvedLocation, stop_cost_usd: float, data_version: str) -> str:
    """Same trip + same stop cost + same station data -> same ID (used by the answer cache and map URL)."""
    key = f"{start.lat:.5f},{start.lng:.5f}|{finish.lat:.5f},{finish.lng:.5f}|{stop_cost_usd:g}|{data_version}"
    return hashlib.sha256(key.encode()).hexdigest()[:12]


def resolve_locations(
    start_value: object, finish_value: object, budget: CallBudget
) -> tuple[ResolvedLocation, ResolvedLocation]:
    resolver = services.location_resolver()
    return resolver.resolve(start_value, "start", budget), resolver.resolve(finish_value, "finish", budget)


def plan_trip(
    start: ResolvedLocation,
    finish: ResolvedLocation,
    stop_cost_usd: float,
    budget: CallBudget,
    started: float,
    timings: dict[str, float],
) -> TripPlan:
    """Route, stations along it, cheapest plan. `started` and `timings` carry on the request's clock."""
    clock = time.perf_counter()

    def lap(name: str) -> None:
        nonlocal clock
        now = time.perf_counter()
        timings[name] = round((now - clock) * 1000, 1)
        clock = now

    index = services.station_index()
    calls_before = len(budget.calls)
    if haversine_miles(start.lat, start.lng, finish.lat, finish.lng) < SAME_PLACE_MILES:
        route = Route([(start.lat, start.lng)], 0.0, 0.0, provider="none", profile="none")
    else:
        route = services.router().route((start.lat, start.lng), (finish.lat, finish.lng), budget)
    route_cache_hit = route.provider != "none" and len(budget.calls) == calls_before
    lap("routing")

    geometry = RouteGeometry.from_route(route)
    candidates = find_candidates(geometry, index)
    countries = foreign_countries_on_route(geometry, us_boundary(settings.REFERENCE_DATA_DIR))
    lap("stations_along_route")

    options = [StopOption(c.mile, c.detour_miles, c.station.price_per_gallon, c) for c in candidates]
    model = {"tank_miles": settings.TANK_RANGE_MILES, "mpg": settings.MILES_PER_GALLON}
    try:
        plan = plan_fuel(options, geometry.total_miles, stop_cost=stop_cost_usd, **model)
    except NoFuelInRange as gap:
        gap.details = _gap_details(gap, geometry)
        raise
    cheapest = None
    if stop_cost_usd > 0 and plan.stops:
        pure = plan_fuel(options, geometry.total_miles, stop_cost=0.0, **model)
        cheapest = pure if len(pure.stops) != len(plan.stops) or pure.total_cost != plan.total_cost else None
    lap("optimizer")
    timings["total"] = round((time.perf_counter() - started) * 1000, 1)

    return TripPlan(
        plan_id=plan_id_for(start, finish, stop_cost_usd, index.version),
        start=start,
        finish=finish,
        route=route,
        geometry=geometry,
        plan=plan,
        cheapest=cheapest,
        stop_cost_usd=stop_cost_usd,
        candidate_count=len(candidates),
        countries_crossed=countries,
        external_calls=list(budget.calls),
        timings_ms=timings,
        route_cache_hit=route_cache_hit,
    )


def _gap_details(gap: NoFuelInRange, geometry: RouteGeometry) -> dict:
    start_lat, start_lng = geometry.point_at_mile(gap.gap_start_mile)
    end_lat, end_lng = geometry.point_at_mile(gap.gap_end_mile)
    return {
        "gap_start_mile": round(gap.gap_start_mile, 1),
        "gap_end_mile": round(gap.gap_end_mile, 1),
        "gap_start": {"lat": round(start_lat, 5), "lng": round(start_lng, 5)},
        "gap_end": {"lat": round(end_lat, 5), "lng": round(end_lng, 5)},
        "route_miles": round(geometry.total_miles, 1),
    }
