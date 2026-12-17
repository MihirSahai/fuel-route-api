# Spec 05: API contract

| | |
|---|---|
| **Status** | Verified (all acceptance tests pass) |
| **Serves** | F1 to F6, N2, N3, D-06, D-08 (spec 00) |
| **Last updated** | 2026-12-18 |

## 1. Endpoints

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/api/v1/route/` | Plan a trip: route, fuel stops, total fuel cost |
| `GET` | `/api/v1/route/?start=…&finish=…` | The same, from query parameters (easy in a browser or Postman) |
| `GET` | `/api/health/` | Stations loaded, routing provider in use |
| `GET` | `/api/docs/` | Swagger UI (OpenAPI schema at `/api/schema/`) |
| `GET` | `/` | A short index of the endpoints |

The map endpoint and the GeoJSON in the response come in spec 06; caching in spec 07.

## 2. Request

```json
{
  "start": "New York, NY",
  "finish": {"lat": 34.0522, "lng": -118.2437},
  "stop_cost_usd": 10
}
```

| Field | Required | Meaning |
|---|---|---|
| `start`, `finish` | yes | `"City, ST"` text, `"lat,lng"` text, or `{"lat": …, "lng": …}` (spec 02) |
| `stop_cost_usd` | no | Charged per stop while choosing stops (D-06). Default 10; 0 gives the cheapest fuel bill. 0 to 500 |

## 3. Response (200)

```json
{
  "plan_id": "3f9c2a7b1d04",
  "start":  {"query": "New York, NY", "label": "New York, NY", "lat": 40.6635, "lng": -73.9387, "state": "NY", "resolved_by": "census_place"},
  "finish": {"query": "34.0522,-118.2437", "label": "34.05220, -118.24370 (CA)", "lat": 34.0522, "lng": -118.2437, "state": "CA", "resolved_by": "coordinates"},
  "summary": {
    "total_distance_miles": 2794.2,
    "estimated_drive_time_hours": 49.8,
    "fuel_stop_count": 6,
    "total_fuel_cost_usd": 703.98,
    "total_gallons_purchased": 229.4,
    "average_price_per_gallon_usd": 3.069,
    "fuel_burned_gallons": 279.4,
    "start_fuel_gallons": 50.0,
    "finish_fuel_gallons": 0.0,
    "detour_miles": 0.0,
    "cheapest_possible": {"total_fuel_cost_usd": 697.28, "fuel_stop_count": 15}
  },
  "fuel_stops": [
    {
      "sequence": 1, "opis_id": 1234, "name": "SHEETZ #639", "address": "I-80, EXIT 224", "city": "Youngstown", "state": "OH",
      "lat": 41.1, "lng": -80.6, "mile_marker": 390.8, "detour_miles": 0.0, "on_route_highway": true,
      "price_per_gallon_usd": 3.059, "fuel_on_arrival_gallons": 10.9, "gallons_purchased": 35.175,
      "fuel_on_departure_gallons": 46.1, "cost_usd": 107.6, "purchase": "buy_to_next_stop"
    }
  ],
  "assumptions": {"tank_range_miles": 500, "miles_per_gallon": 10, "tank_capacity_gallons": 50, "start_fuel": "full", "stop_cost_usd": 10, "…": "…"},
  "notes": ["The route passes through Canada; fuel stops are only chosen at US stations."],
  "meta": {
    "external_api_calls": 1,
    "external_calls": [{"service": "osrm", "purpose": "route", "duration_ms": 1021.4, "outcome": "ok"}],
    "routing_provider": "osrm", "routing_profile": "driving",
    "candidate_stations": 388,
    "timings_ms": {"locations": 0.1, "routing": 1021.4, "stations_along_route": 14.9, "optimizer": 18.2, "total": 1062.0}
  }
}
```

- `total_fuel_cost_usd` is exactly the sum of the stops' `cost_usd` (F6). It never includes the stop cost.
- `cheapest_possible` is present when `stop_cost_usd` > 0 and changes the plan, so the trade-off is always visible.
- `summary` reports total trip gallons and start and finish fuel, so the numbers can be checked by hand.

## 4. Errors

Every error has one shape, never a stack trace:

```json
{"error": {"code": "LOCATION_OUTSIDE_USA", "message": "\"Toronto, ON\" is in Canada. …", "field": "start"}}
```

| HTTP | Code | When |
|---|---|---|
| 400 | `INVALID_REQUEST` | Missing field, wrong type, `stop_cost_usd` out of range (`details` lists the fields) |
| 400 | `INVALID_LOCATION`, `LOCATION_NOT_FOUND`, `LOCATION_OUTSIDE_USA` | Spec 02 |
| 422 | `NO_ROUTE_FOUND` | No road route between the points |
| 422 | `NO_FUEL_IN_RANGE` | A stretch of the route has no station within range; `details` gives both mile markers and their coordinates |
| 503 | `ROUTING_UNAVAILABLE`, `GEOCODING_UNAVAILABLE`, `EXTERNAL_CALL_BUDGET_EXCEEDED` | Provider down, timed out, or budget spent |
| 503 | `STATIONS_NOT_LOADED` | `load_fuel_stations` has not been run |
| 500 | `INTERNAL_ERROR` | Anything unexpected (logged, generic message) |

## 5. Design

| File | Responsibility |
|---|---|
| `trips/planner.py` | Runs one request end to end: resolve → route → stations along the route → optimizer; collects timings and calls. Returns a `TripPlan` |
| `trips/serializers.py` | Request validation (DRF serializer); `TripPlan` → response JSON |
| `trips/views.py` | Thin views: validate, call the planner, render. No business logic |
| `trips/api_errors.py` | DRF exception handler producing the error shape above |

- **Start = finish** (same point within 0.1 mile): no routing call, 0 miles, 0 stops.
- `plan_id` is a hash of the rounded coordinates and stop cost, so the same trip gets the same ID (used by the cache and the map page later).
- No authentication: this is a public demo API.

## 6. Acceptance tests (routing faked with recorded responses, no network)

| Test | Checks |
|---|---|
| Happy path, POST and GET | 200; `external_api_calls` = 1; stops sorted by mile; total = sum of stop costs; gallons add up |
| Stop cost | Default 10 gives fewer stops than 0; `cheapest_possible` present; `stop_cost_usd: 0` gives the cheapest plan |
| Short trip | Under 500 miles: 0 stops, $0, a note saying so |
| Same start and finish | 0 external calls, 0 miles |
| Errors | Missing `finish` → 400 `INVALID_REQUEST`; Toronto → 400 `LOCATION_OUTSIDE_USA` with `field`; routing down → 503; no stations in range → 422 with mile markers; stations not loaded → 503 |
| Docs | `/api/schema/` and `/api/docs/` respond 200 |

## 7. Results (2026-12-18)

| Live request (1 external call each) | HTTP | Result | Time |
|---|---|---|---|
| `POST` New York, NY → Los Angeles, CA | 200 | 2,810 mi, 6 stops, $709.19 (cheapest possible: $702.49 with 15 stops) | 0.7 to 0.9 s warm |
| `GET` Chicago, IL → `29.7604,-95.3698` | 200 | 1,083 mi, 2 stops, $168.79 | 1.4 s (first request of the process) |
| Dallas, TX → Houston, TX | 200 | 238 mi, 0 stops, note explains why | |
| Chicago, IL → Chicago, IL | 200 | 0 mi, **0 external calls** | |
| Toronto, ON / Honolulu, HI | 400 | `LOCATION_OUTSIDE_USA`, names the field | |
| Missing `finish`, `finish: 12`, `stop_cost_usd: -5`, malformed JSON | 400 | `INVALID_REQUEST` / `PARSE_ERROR` with details | |

- Our own processing after the routing call: about 20 ms (stations along the route) + 10 to 25 ms (optimizer, including the second "cheapest possible" run).
- The very first request after starting the server took 37 s once (first load of numpy/scipy on this Mac) and 0.33 s of it is loading the offline Census data. Spec 07 loads everything at start-up instead.
- Tests: 18 new in `tests/test_api.py`, 159 in total. Writing them caught a real bug: a validation message containing `{"lat": …}` crashed because DRF formats messages with `str.format`.
- drf-spectacular 0.30 does not yet list Django 6.1 as supported, but the schema validates and Swagger UI works; it is only used for the docs page.
