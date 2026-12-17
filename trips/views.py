"""Thin HTTP layer: validate, call the planner, render. Spec: specs/05-api.md."""

from __future__ import annotations

import time

from django.conf import settings
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.urls import reverse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiExample, OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from stations.models import FuelStation
from trips import plan_store, services
from trips.planner import plan_id_for, plan_trip, resolve_locations
from trips.serializers import RoutePlanRequestSerializer, cached_response, route_plan_response

ROUTE_RESPONSES = {
    200: OpenApiResponse(OpenApiTypes.OBJECT, description="Route, fuel stops, total fuel cost, assumptions, meta"),
    400: OpenApiResponse(OpenApiTypes.OBJECT, description="Invalid request or location outside the contiguous USA"),
    422: OpenApiResponse(OpenApiTypes.OBJECT, description="No road route, or no fuel station within range"),
    503: OpenApiResponse(OpenApiTypes.OBJECT, description="Routing or geocoding provider unavailable"),
}
EXAMPLES = [
    OpenApiExample("City names", value={"start": "New York, NY", "finish": "Los Angeles, CA"}, request_only=True),
    OpenApiExample(
        "Coordinates, cheapest fuel bill",
        value={"start": {"lat": 41.8781, "lng": -87.6298}, "finish": "29.7604,-95.3698", "stop_cost_usd": 0},
        request_only=True,
    ),
]


class RoutePlanView(APIView):
    """Plan a truck route between two US places with the cheapest fuel stops."""

    @extend_schema(
        summary="Plan a route with the cheapest fuel stops",
        request=RoutePlanRequestSerializer,
        responses=ROUTE_RESPONSES,
        examples=EXAMPLES,
    )
    def post(self, request: Request) -> Response:
        return self._plan(request.data)

    @extend_schema(
        summary="Plan a route (query parameters)",
        parameters=[
            OpenApiParameter("start", str, required=True, description='"City, ST" or "lat,lng"'),
            OpenApiParameter("finish", str, required=True, description='"City, ST" or "lat,lng"'),
            OpenApiParameter("stop_cost_usd", float, required=False, description="Default 10; 0 = cheapest fuel"),
            OpenApiParameter("include_geometry", bool, required=False, description="Default true"),
        ],
        responses=ROUTE_RESPONSES,
    )
    def get(self, request: Request) -> Response:
        return self._plan(request.query_params)

    def _plan(self, data) -> Response:
        started = time.perf_counter()
        serializer = RoutePlanRequestSerializer(data=data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        budget = services.new_call_budget()
        start, finish = resolve_locations(data["start"], data["finish"], budget)
        timings = {"locations": round((time.perf_counter() - started) * 1000, 1)}

        plan_id = plan_id_for(start, finish, data["stop_cost_usd"], services.station_index().version)
        stored = plan_store.load(plan_id)
        if stored is not None:  # same trip asked before: no routing call at all (spec 07)
            timings["total"] = round((time.perf_counter() - started) * 1000, 1)
            body = cached_response(stored, budget.calls, timings)
        else:
            trip = plan_trip(start, finish, data["stop_cost_usd"], budget, started, timings)
            map_url = self.request.build_absolute_uri(reverse("route-map", args=[trip.plan_id]))
            body = route_plan_response(trip, map_url)
            plan_store.save(trip.plan_id, body)  # serves repeats and the map page
        if not data["include_geometry"]:
            body = {key: value for key, value in body.items() if key != "route"}
        return Response(body)


def route_map(request: HttpRequest, plan_id: str) -> HttpResponse:
    """Interactive map of a plan computed earlier. Makes no external call of its own."""
    plan = plan_store.load(plan_id)
    if plan is None:
        return render(request, "trips/map_expired.html", {"plan_id": plan_id}, status=404)
    return render(request, "trips/route_map.html", {"plan": plan})


class HealthView(APIView):
    @extend_schema(summary="Service health", responses={200: OpenApiTypes.OBJECT})
    def get(self, request: Request) -> Response:
        return Response(
            {
                "status": "ok",
                "stations_loaded": FuelStation.objects.count(),
                "routing": services.routing_providers_description(),
                "max_external_calls_per_request": settings.MAX_EXTERNAL_CALLS,
            }
        )


class IndexView(APIView):
    @extend_schema(exclude=True)
    def get(self, request: Request) -> Response:
        return Response(
            {
                "service": "Fuel route planner",
                "endpoints": {
                    "plan a route": "POST /api/v1/route/  or  GET /api/v1/route/?start=New York, NY&finish=Chicago, IL",
                    "health": "GET /api/health/",
                    "docs": "GET /api/docs/",
                },
            }
        )
