"""One error shape for every failure: {"error": {"code", "message", "field"?, "details"?}}. Never a stack trace."""

from __future__ import annotations

import logging

from rest_framework import exceptions
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

from trips.errors import TripError

logger = logging.getLogger("trips")


def api_exception_handler(exc, context):
    if isinstance(exc, TripError):
        return Response({"error": exc.as_dict()}, status=exc.status)
    response = drf_exception_handler(exc, context)
    if response is not None:
        if isinstance(exc, exceptions.ValidationError):
            body = {"code": "INVALID_REQUEST", "message": "The request is missing fields or has invalid values."}
            body["details"] = response.data
        else:
            body = {"code": getattr(exc, "default_code", "error").upper(), "message": str(exc.detail)}
        return Response({"error": body}, status=response.status_code)
    logger.exception("Unhandled error while planning a route", exc_info=exc)
    return Response(
        {"error": {"code": "INTERNAL_ERROR", "message": "Something went wrong while planning the route."}},
        status=500,
    )
