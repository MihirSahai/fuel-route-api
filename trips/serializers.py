"""Request validation and response shape for the route endpoint. Spec: specs/05-api.md."""

from __future__ import annotations

from decimal import Decimal

from django.conf import settings
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from trips.corridor import CORRIDOR_MILES, HIGHWAY_MATCH_MILES, CandidateStop
from trips.geojson import route_feature_collection
from trips.locations import ResolvedLocation
from trips.optimizer import FuelPlan
from trips.planner import TripPlan

COUNTRY_NAMES = {"CAN": "Canada", "MEX": "Mexico"}


@extend_schema_field(
    {
        "oneOf": [
            {"type": "string", "example": "Chicago, IL"},
            {
                "type": "object",
                "properties": {"lat": {"type": "number"}, "lng": {"type": "number"}},
                "required": ["lat", "lng"],
                "example": {"lat": 41.8781, "lng": -87.6298},
            },
        ]
    }
)
class LocationField(serializers.Field):
    """'City, ST', 'lat,lng', or {"lat": .., "lng": ..}. Detailed checks happen in trips/locations.py.

    A plain Field (not JSONField) so query-string text like "Chicago, IL" isn't parsed as JSON.
    """

    # Braces are doubled: DRF formats these messages with str.format.
    default_error_messages = {
        "invalid": 'Expected text like "Chicago, IL" or an object like {{"lat": 41.9, "lng": -87.6}}.'
    }

    def to_internal_value(self, data):
        if isinstance(data, str | dict):
            return data
        self.fail("invalid")

    def to_representation(self, value):
        return value


class RoutePlanRequestSerializer(serializers.Serializer):
    start = LocationField(help_text='"City, ST", "lat,lng", or {"lat": 40.71, "lng": -74.0}')
    finish = LocationField(help_text='"City, ST", "lat,lng", or {"lat": 34.05, "lng": -118.24}')
    stop_cost_usd = serializers.FloatField(
        required=False,
        min_value=0,
        max_value=500,
        help_text="Charged per stop while choosing stops (driver time). Default 10; 0 = cheapest fuel bill.",
    )
    include_geometry = serializers.BooleanField(
        required=False,
        default=True,
        help_text="Include the route as GeoJSON (about 75 KB coast to coast). The map_url works either way.",
    )

    def validate(self, attrs):
        attrs.setdefault("stop_cost_usd", settings.DEFAULT_STOP_COST_USD)
        return attrs


def _money(value: Decimal) -> float:
    return float(value.quantize(Decimal("0.01")))


def _location(location: ResolvedLocation) -> dict:
    return {
        "query": location.query,
        "label": location.label,
        "lat": round(location.lat, 6),
        "lng": round(location.lng, 6),
        "state": location.state,
        "resolved_by": location.resolved_by,
    }


def _stops(plan: FuelPlan) -> list[dict]:
    rows = []
    for sequence, stop in enumerate(plan.stops, start=1):
        candidate: CandidateStop = stop.option.ref
        station = candidate.station
        rows.append(
            {
                "sequence": sequence,
                "opis_id": station.opis_id,
                "name": station.name,
                "address": station.address,
                "city": station.city,
                "state": station.state,
                "lat": round(station.lat, 6),
                "lng": round(station.lng, 6),
                "mile_marker": round(candidate.mile, 1),
                "detour_miles": round(candidate.detour_miles, 1),
                "on_route_highway": candidate.on_route_highway,
                "price_per_gallon_usd": float(station.price_per_gallon.normalize()),
                "fuel_on_arrival_gallons": round(stop.arrival_fuel_gallons, 3),
                "gallons_purchased": float(stop.gallons_purchased),
                "fuel_on_departure_gallons": round(stop.departure_fuel_gallons, 3),
                "cost_usd": _money(stop.cost),
                "purchase": stop.action,
            }
        )
    return rows


def _notes(trip: TripPlan) -> list[str]:
    notes = []
    if not trip.plan.stops:
        notes.append(
            f"The trip is {trip.geometry.total_miles:.0f} miles, within one {settings.TANK_RANGE_MILES:.0f}-mile "
            "tank: no fuel needs to be bought on the way."
        )
    for country in trip.countries_crossed:
        notes.append(
            f"The route passes through {COUNTRY_NAMES.get(country, country)}; "
            "fuel stops are only chosen at US stations."
        )
    if failed := [c for c in trip.external_calls if c.purpose == "route" and c.outcome != "ok"]:
        notes.append(f"{failed[0].service} failed ({failed[0].outcome}); the route came from {trip.route.provider}.")
    if trip.route.provider == "osrm":
        notes.append("Routing uses OSRM's car profile. Set ORS_API_KEY to route with OpenRouteService's truck profile.")
    return notes


def route_plan_response(trip: TripPlan, map_url: str) -> dict:
    plan = trip.plan
    gallons = plan.total_gallons_purchased
    summary = {
        "total_distance_miles": round(trip.geometry.total_miles, 1),
        "estimated_drive_time_hours": round(trip.route.duration_hours, 1),
        "fuel_stop_count": len(plan.stops),
        "total_fuel_cost_usd": _money(plan.total_cost),
        "total_gallons_purchased": float(gallons),
        "average_price_per_gallon_usd": round(float(plan.total_cost / gallons), 3) if gallons else None,
        "fuel_burned_gallons": round(plan.fuel_burned_gallons, 3),
        "start_fuel_gallons": round(plan.start_fuel_gallons, 3),
        "finish_fuel_gallons": round(plan.finish_fuel_gallons, 3),
        "detour_miles": round(plan.detour_miles, 1),
    }
    if trip.cheapest is not None:
        summary["cheapest_possible"] = {
            "total_fuel_cost_usd": _money(trip.cheapest.total_cost),
            "fuel_stop_count": len(trip.cheapest.stops),
            "note": f"Ignoring the ${trip.stop_cost_usd:g} stop cost. Send stop_cost_usd=0 to get this plan.",
        }
    start, finish, stops = _location(trip.start), _location(trip.finish), _stops(plan)
    return {
        "plan_id": trip.plan_id,
        "map_url": map_url,
        "start": start,
        "finish": finish,
        "summary": summary,
        "fuel_stops": stops,
        "assumptions": {
            "tank_range_miles": settings.TANK_RANGE_MILES,
            "miles_per_gallon": settings.MILES_PER_GALLON,
            "tank_capacity_gallons": settings.TANK_RANGE_MILES / settings.MILES_PER_GALLON,
            "start_fuel": "full",
            "stop_cost_usd": trip.stop_cost_usd,
            "station_price": "mean of the station's rows in the price file",
            "station_location": "centre of the station's town (US Census)",
            "corridor_miles": CORRIDOR_MILES,
            "on_route_highway": (
                f"a station whose address names a highway the route uses, within {HIGHWAY_MATCH_MILES:g} miles, "
                "is treated as at an exit on the route (no detour)"
            ),
            "detour_cost": "other stations cost 2 x their distance from the route in extra fuel",
        },
        "notes": _notes(trip),
        "meta": {
            "external_api_calls": len(trip.external_calls),
            "external_calls": [
                {"service": c.service, "purpose": c.purpose, "duration_ms": c.duration_ms, "outcome": c.outcome}
                for c in trip.external_calls
            ],
            "routing_provider": trip.route.provider,
            "routing_profile": trip.route.profile,
            "candidate_stations": trip.candidate_count,
            "cache_hit": False,
            "route_cache_hit": trip.route_cache_hit,
            "timings_ms": trip.timings_ms,
        },
        "route": _route_geojson(trip, start, finish, stops),
    }


def _route_geojson(trip: TripPlan, start: dict, finish: dict, stops: list[dict]) -> dict:
    lat, lng = trip.geometry.lat, trip.geometry.lng
    if len(lat) < 2:  # start == finish: a LineString needs two positions
        lat, lng = lat.repeat(2), lng.repeat(2)
    properties = {
        "distance_miles": round(trip.geometry.total_miles, 1),
        "provider": trip.route.provider,
        "profile": trip.route.profile,
    }
    return route_feature_collection(lat, lng, start, finish, stops, properties)


def cached_response(stored: dict, calls: list, timings_ms: dict[str, float]) -> dict:
    """A stored answer served again (spec 07, R2): this request's calls and timings, the original kept."""
    first = stored["meta"]
    meta = {
        **first,
        "cache_hit": True,
        "external_api_calls": len(calls),
        "external_calls": [
            {"service": c.service, "purpose": c.purpose, "duration_ms": c.duration_ms, "outcome": c.outcome}
            for c in calls
        ],
        "timings_ms": timings_ms,
        "first_computed": {
            "external_api_calls": first["external_api_calls"],
            "timings_ms": first["timings_ms"],
        },
    }
    return {**stored, "meta": meta}
