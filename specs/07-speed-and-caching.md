# Spec 07: Speed and caching

| | |
|---|---|
| **Status** | Verified (all acceptance tests pass) |
| **Serves** | N2, N3 (spec 00) |
| **Last updated** | 2026-12-18 |

## 1. Context

The brief: "return results quickly, the quicker the better", and call the routing API as little as possible. After specs 02 to 06, a request is about 40 ms of our own work plus one routing call (0.2 to 1.5 s on the free OSRM server). Two things are left: the **first** request of a process pays about 0.3 s to load offline data, and **repeat** work (same trip, or the same trip with a different stop cost) still calls the routing API again.

## 2. Requirements

| ID | Requirement |
|---|---|
| R1 | **Warm start.** When the server starts (`runserver` or any WSGI server), load the place data, state outlines, routing clients and station index before the first request. Never fail start-up because of it: if stations aren't loaded yet, log a warning |
| R2 | **Answer cache.** The same trip (same coordinates to 5 decimals, same stop cost, same station data) returns the stored answer with **0 external calls**. `meta.cache_hit` is `true`, `meta.timings_ms` describes this request, and `meta.first_computed` keeps the original calls and timings |
| R3 | **Route cache.** The same start and finish reuse the stored route, so a new stop cost needs no routing call. `meta.route_cache_hit` says so |
| R4 | **Geocoder cache.** Free text that needed the online geocoder is remembered (found: 30 days; not found: 1 hour) |
| R5 | **Data version.** The station data's fingerprint is part of the plan ID, so reloading prices never serves a stale plan |
| R6 | **Cache backend:** in-process memory by default (nothing to install). `REDIS_URL` switches to Redis, so several server processes share one cache |
| R7 | **Compression:** responses are gzipped when the client accepts it |
| R8 | **Measured numbers:** `scripts/benchmark.py` runs real routes against a running server and prints first-request and repeat timings for the README |

## 3. Design

- `trips/services.py`: `warm_up()`, called from `config/wsgi.py` (which both `runserver` and production WSGI servers import at start-up, and tests don't). `CachedRouter` and `CachedGeocoder` wrap the real clients using Django's cache.
- `trips/views.py`: resolve locations (offline, or cached geocoder), compute the plan ID, return the stored answer if there is one, otherwise plan and store.
- `trips/corridor.py`: `StationIndex.version`, a short hash of every station's ID, price and position.
- `config/settings.py`: `CACHES` from `REDIS_URL` or local memory; `GZipMiddleware`.

## 4. Acceptance tests

| Test | Checks |
|---|---|
| Answer cache | Second identical request: `cache_hit` true, 0 external calls, router not called, same stops and totals |
| Route cache | Same trip with another stop cost: new plan, `route_cache_hit` true, 0 external calls |
| Geocoder cache | The same free text twice: one online lookup |
| Data version | A different station index gives a different plan ID |
| Warm start | `warm_up()` with no stations loaded logs a warning and doesn't raise |
| Compression | A request with `Accept-Encoding: gzip` gets a gzipped response |

## 5. Results (2026-12-18, `scripts/benchmark.py` against a freshly started `runserver`, free OSRM server)

Start-up: `Ready: 6626 stations and offline place data loaded in 341 ms`.

| Route | Miles | Stops | Fuel cost | Calls | First request | Our compute | Repeat (cached) | New stop cost (cached route) | Gzipped size |
|---|---|---|---|---|---|---|---|---|---|
| New York, NY → Los Angeles, CA | 2,810 | 6 | $709.19 | 1 | 1,256 ms | 41 ms | 5 ms (0 calls) | 60 ms (0 calls) | 26 KB |
| Seattle, WA → Miami, FL | 3,326 | 7 | $847.17 | 1 | 348 ms | 46 ms | 5 ms (0 calls) | 63 ms (0 calls) | 26 KB |
| Boston, MA → San Diego, CA | 3,050 | 7 | $785.58 | 1 | 524 ms | 45 ms | 5 ms (0 calls) | 64 ms (0 calls) | 29 KB |
| Chicago, IL → Houston, TX | 1,083 | 2 | $168.86 | 1 | 301 ms | 13 ms | 2 ms (0 calls) | 19 ms (0 calls) | 8 KB |
| Atlanta, GA → Denver, CO | 1,396 | 3 | $260.54 | 1 | 263 ms | 20 ms | 3 ms (0 calls) | 26 ms (0 calls) | 11 KB |
| San Francisco, CA → Salt Lake City, UT | 762 | 1 | $87.46 | 1 | 235 ms | 6 ms | 3 ms (0 calls) | 16 ms (0 calls) | 8 KB |
| Dallas, TX → Houston, TX | 238 | 0 | $0.00 | 1 | 198 ms | 5 ms | 3 ms (0 calls) | 8 ms (0 calls) | 2 KB |

- "First request" is wall-clock time seen by the client, dominated by the one routing call. "Our compute" is everything else.
- Tests: 6 new in `tests/test_caching.py`, 173 in total. Every test starts with an empty cache (`tests/conftest.py`).
