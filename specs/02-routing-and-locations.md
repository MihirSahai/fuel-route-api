# Spec 02: Locations and routing

| | |
|---|---|
| **Status** | Verified (all acceptance tests pass; OpenRouteService live check pending a key) |
| **Serves** | F1, F2, N3, D-07, D-08, D-10, D-11 (spec 00) |
| **Last updated** | 2026-12-18 |

## 1. Context

A request names a start and a finish. Before any fuel planning we need (a) both as coordinates, checked to be in the contiguous USA, and (b) the road route between them. The brief allows one external call ideally and three at most, so **everything that can be done offline is done offline**, and every external call is counted.

## 2. Requirements

| ID | Requirement |
|---|---|
| R1 | Accept a location as text `"City, ST"`, `"City, State name"`, `"City ST"`, or as coordinates: `{"lat": 40.71, "lng": -74.0}` or the text `"40.71,-74.0"` |
| R2 | Resolve `"City, ST"` **offline** from the same Census data as spec 01 (places, townships, saved lookups). Case and spacing don't matter (`"  chicago , il "` works) |
| R3 | Text that can't be resolved offline (a landmark, an unknown spelling, a city with no state) goes to an **online geocoder**: OpenRouteService if a key is set, otherwise OpenStreetMap Nominatim. Each lookup counts as one external call |
| R4 | Every location must be in the **contiguous 48 states or DC**. Coordinates and online results are checked against US Census state boundaries (offline). Rejections: Canadian province or Mexican location → `LOCATION_OUTSIDE_USA`; Alaska or Hawaii → `LOCATION_OUTSIDE_USA` with a message explaining the contiguous-US scope; unknown text → `LOCATION_NOT_FOUND`; malformed input → `INVALID_LOCATION`. All are HTTP 400 and name the field (`start` or `finish`) |
| R5 | **One** routing call returns the full road geometry, distance (miles) and duration (hours) |
| R6 | Provider: **OpenRouteService `driving-hgv`** (truck profile) when `ORS_API_KEY` is set; otherwise **OSRM** public server (`driving`), which needs no key. If OpenRouteService fails (bad key, quota, timeout, route over its 6,000 km limit, or no truck route) the request falls back to OSRM, budget permitting |
| R7 | **Call budget:** at most 3 external calls per request (`MAX_EXTERNAL_CALLS`). Every call is recorded with service, purpose, duration and outcome, so the response can report them. A call that would exceed the budget is not made |
| R8 | Errors: no road route → `NO_ROUTE_FOUND` (422); provider down or timed out → `ROUTING_UNAVAILABLE` (503). Timeouts are bounded (5 s connect, 25 s read) |
| R9 | HTTP connections are reused across requests (one `requests.Session` per process) |

## 3. Call budget by input type

| Start and finish given as | Geocoding calls | Routing calls | Total |
|---|---|---|---|
| Coordinates, or `"City, ST"` found offline (the normal case) | 0 | 1 | **1** |
| One location needs the online geocoder | 1 | 1 | 2 |
| Both need it | 2 | 1 | 3 |
| Normal case, but OpenRouteService fails and OSRM is used | 0 | 2 | 2 |

## 4. Design

| File | Responsibility |
|---|---|
| `trips/us_boundary.py` | Point → state, offline. Census 1:5M state outlines; 2-mile tolerance for generalised coastlines, never applied on Canadian or Mexican land (Natural Earth outlines) |
| `trips/locations.py` | Parse the input, resolve offline first, then online; validate the result is in the contiguous US |
| `trips/geocoding.py` | Online geocoders (OpenRouteService, Nominatim), used only for R3 |
| `trips/routing.py` | `Route` value; `OsrmProvider`, `OpenRouteServiceProvider`; `FallbackRouter` |
| `trips/polyline.py` | Decode OSRM's encoded polyline (precision 6) |
| `trips/external_calls.py` | `CallBudget`: counts, times and caps external calls |
| `trips/errors.py` | Error types with an error code, HTTP status and field |

Coordinates are `(lat, lng)` everywhere inside the code. Only GeoJSON output (spec 06) uses `[lng, lat]`.

### Provider facts (checked 2026-12-18)

| | OpenRouteService | OSRM public server |
|---|---|---|
| Key | Free sign-up | None |
| Profile | `driving-hgv` (truck) | `driving` (car) |
| Limits | 6,000 km per route; about 2,000 routes/day and 40/minute on the free plan | Demo server, no uptime promise, fair use |
| Measured | Not yet (no key) | New York → Los Angeles: 2,794 mi, 1.1 s, 165 KB |

## 5. Acceptance tests

| Test | Checks |
|---|---|
| Offline text | `"Chicago, IL"`, `"  chicago , il "`, `"Chicago, Illinois"`, `"Chicago IL"` resolve with **0** external calls |
| Coordinates | `{"lat","lng"}` and `"lat,lng"` resolve with 0 calls; the state is filled in |
| Outside the USA | `"Toronto, ON"`, Toronto coordinates, Tijuana coordinates, mid-Atlantic coordinates → `LOCATION_OUTSIDE_USA` |
| Not contiguous | `"Anchorage, AK"`, Honolulu coordinates → `LOCATION_OUTSIDE_USA` with the contiguous-US message |
| Border edge cases | Chicago lakefront and San Ysidro accepted; Windsor ON rejected |
| Online fallback | Unknown text calls the geocoder once; a geocoder result outside the US is rejected |
| Routing | OSRM and OpenRouteService responses parse to the same `Route`; OpenRouteService failure falls back to OSRM (2 calls); no route → 422; timeout → 503 |
| Budget | A 4th call is never made |
| Live smoke check | New York → Los Angeles through the real OSRM server: 1 call |

## 6. Results (2026-12-18)

| Measure | Value |
|---|---|
| `"City, ST"` resolved offline | under 0.1 ms, 0 external calls |
| Coordinates checked against state outlines | under 1 ms, 0 external calls |
| Offline data loaded once per process | about 0.3 s (Census places, townships, state outlines) |
| Live New York → Los Angeles through OSRM | **1 external call**, 2,810 miles, 35,390 route points; 0.9 to 2 s typical, one outlier of 11 s (the public demo server's speed varies, so spec 07 caches routes) |
| Tests | 65 new (`test_us_boundary.py`, `test_locations.py`, `test_routing.py`), 101 in total, no network used |

### What we found while building

- **A plain coastal allowance lets foreign border towns in.** Accepting points within 2 miles of a state (needed for the Chicago lakefront, which the 1:5M outline misses) also accepted Windsor, Ontario and Tijuana. Adding Canada and Mexico outlines from Natural Earth and never applying the allowance on their land fixed it; both cases are tests.
- **Route crossing into Canada (D-13)** is detected in spec 03, where the route is resampled by mile anyway; only US stations can ever be fuel stops, because spec 01 dropped the Canadian rows.
- OpenRouteService has not been tested live yet (no key). Its parsing, errors and the fallback to OSRM are covered by tests with recorded response shapes.
