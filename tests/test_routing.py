"""Spec 02, R5 to R9: routing providers, fallback and the external call budget. No network."""

import pytest
import requests

from trips import polyline
from trips.errors import CallBudgetExceeded, NoRouteFound, RoutingUnavailable
from trips.external_calls import CallBudget
from trips.routing import FallbackRouter, OpenRouteServiceProvider, OsrmProvider

NYC, LA = (40.7128, -74.0060), (34.0522, -118.2437)
POINTS = [NYC, (39.0, -90.0), LA]
TIMEOUT = (1.0, 1.0)


class FakeResponse:
    def __init__(self, status_code, body):
        self.status_code = status_code
        self._body = body

    def json(self):
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


class FakeSession:
    """Returns queued responses (or raises queued exceptions) and records each request."""

    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.requests = []

    def _next(self, method, url, **kwargs):
        self.requests.append((method, url, kwargs))
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    def get(self, url, **kwargs):
        return self._next("GET", url, **kwargs)

    def post(self, url, **kwargs):
        return self._next("POST", url, **kwargs)


def osrm_ok():
    body = {"code": "Ok", "routes": [{"geometry": polyline.encode(POINTS), "distance": 4_500_000, "duration": 180_000}]}
    return FakeResponse(200, body)


def ors_ok():
    coordinates = [[lng, lat] for lat, lng in POINTS]
    body = {
        "features": [
            {
                "geometry": {"coordinates": coordinates},
                "properties": {"summary": {"distance": 4_600_000, "duration": 190_000}},
            }
        ]
    }
    return FakeResponse(200, body)


def osrm(session):
    return OsrmProvider("https://osrm.test", session, TIMEOUT)


def ors(session):
    return OpenRouteServiceProvider("key", "https://ors.test", session, TIMEOUT)


def test_osrm_route_is_parsed():
    session = FakeSession(osrm_ok())
    budget = CallBudget(3)
    route = osrm(session).route(NYC, LA, budget)
    assert route.points == POINTS
    assert route.distance_miles == pytest.approx(2796.17, abs=0.01)
    assert route.duration_hours == pytest.approx(50.0)
    assert (route.provider, route.profile) == ("osrm", "driving")
    assert "-74.006000,40.712800;-118.243700,34.052200" in session.requests[0][1]  # lng,lat order
    assert [c.outcome for c in budget.calls] == ["ok"]


def test_openrouteservice_route_is_parsed_to_lat_lng():
    session = FakeSession(ors_ok())
    route = ors(session).route(NYC, LA, CallBudget(3))
    assert route.points == POINTS
    assert (route.provider, route.profile) == ("openrouteservice", "driving-hgv")
    sent = session.requests[0][2]["json"]["coordinates"]
    assert sent == [[NYC[1], NYC[0]], [LA[1], LA[0]]]


def test_osrm_no_route_is_422():
    with pytest.raises(NoRouteFound):
        osrm(FakeSession(FakeResponse(400, {"code": "NoRoute"}))).route(NYC, LA, CallBudget(3))


@pytest.mark.parametrize(
    "outcome",
    [requests.Timeout("slow"), requests.ConnectionError("down"), FakeResponse(502, ValueError("not json"))],
)
def test_osrm_failures_are_503(outcome):
    budget = CallBudget(3)
    with pytest.raises(RoutingUnavailable):
        osrm(FakeSession(outcome)).route(NYC, LA, budget)
    assert len(budget.calls) == 1 and budget.calls[0].outcome == "RoutingUnavailable"


def test_openrouteservice_failure_falls_back_to_osrm():
    ors_session = FakeSession(FakeResponse(403, {"error": "Access to this API has been disallowed"}))
    osrm_session = FakeSession(osrm_ok())
    budget = CallBudget(3)
    route = FallbackRouter([ors(ors_session), osrm(osrm_session)]).route(NYC, LA, budget)
    assert route.provider == "osrm"
    assert [(c.service, c.outcome) for c in budget.calls] == [
        ("openrouteservice", "RoutingUnavailable"),
        ("osrm", "ok"),
    ]


def test_route_too_long_for_openrouteservice_falls_back():
    too_long = FakeResponse(400, {"error": {"code": 2004, "message": "Request parameters exceed the limit"}})
    route = FallbackRouter([ors(FakeSession(too_long)), osrm(FakeSession(osrm_ok()))]).route(NYC, LA, CallBudget(3))
    assert route.provider == "osrm"


def test_no_route_anywhere_reports_no_route():
    unroutable = FakeResponse(404, {"error": {"code": 2010, "message": "Could not find routable point"}})
    router = FallbackRouter([ors(FakeSession(unroutable)), osrm(FakeSession(FakeResponse(400, {"code": "NoRoute"})))])
    with pytest.raises(NoRouteFound):
        router.route(NYC, LA, CallBudget(3))


def test_router_never_exceeds_the_budget():
    budget = CallBudget(3)
    for purpose in ("geocode start", "geocode finish"):
        with budget.call("geocoder", purpose):
            pass
    ors_session = FakeSession(FakeResponse(503, {}))
    osrm_session = FakeSession(osrm_ok())
    with pytest.raises(RoutingUnavailable):
        FallbackRouter([ors(ors_session), osrm(osrm_session)]).route(NYC, LA, budget)
    assert len(budget.calls) == 3
    assert osrm_session.requests == []  # the 4th call was never made


def test_budget_refuses_a_call_beyond_the_limit():
    budget = CallBudget(1)
    with budget.call("a", "x"):
        pass
    with pytest.raises(CallBudgetExceeded), budget.call("b", "y"):
        pass
    assert len(budget.calls) == 1


def test_polyline_matches_googles_reference_example():
    assert polyline.decode("_p~iF~ps|U_ulLnnqC_mqNvxq`@", precision=5) == [
        (38.5, -120.2),
        (40.7, -120.95),
        (43.252, -126.453),
    ]
