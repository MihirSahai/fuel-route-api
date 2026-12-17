"""Thin HTTP layer: validate, call the planner, render. Spec: specs/05-api.md."""

from __future__ import annotations

from django.conf import settings
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiExample, OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from stations.models import FuelStation
from trips import services
from trips.planner import plan_trip
from trips.serializers import RoutePlanRequestSerializer, route_plan_response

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
        ],
        responses=ROUTE_RESPONSES,
    )
    def get(self, request: Request) -> Response:
        return self._plan(request.query_params)

    def _plan(self, data) -> Response:
        serializer = RoutePlanRequestSerializer(data=data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        trip = plan_trip(data["start"], data["finish"], data["stop_cost_usd"])
        return Response(route_plan_response(trip))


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
