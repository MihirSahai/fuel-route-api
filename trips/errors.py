"""Errors a trip request can end with. Each carries a stable code, an HTTP status and the input field."""

from __future__ import annotations


class TripError(Exception):
    status = 400
    code = "BAD_REQUEST"

    def __init__(self, message: str, field: str | None = None, details: dict | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.field = field
        self.details = details

    def as_dict(self) -> dict:
        body: dict = {"code": self.code, "message": self.message}
        if self.field:
            body["field"] = self.field
        if self.details:
            body["details"] = self.details
        return body


class InvalidLocation(TripError):
    code = "INVALID_LOCATION"


class LocationNotFound(TripError):
    code = "LOCATION_NOT_FOUND"


class LocationOutsideUsa(TripError):
    code = "LOCATION_OUTSIDE_USA"


class NoRouteFound(TripError):
    status = 422
    code = "NO_ROUTE_FOUND"


class RoutingUnavailable(TripError):
    status = 503
    code = "ROUTING_UNAVAILABLE"


class GeocodingUnavailable(TripError):
    status = 503
    code = "GEOCODING_UNAVAILABLE"


class CallBudgetExceeded(RoutingUnavailable):
    code = "EXTERNAL_CALL_BUDGET_EXCEEDED"


class StationsNotLoaded(TripError):
    status = 503
    code = "STATIONS_NOT_LOADED"
