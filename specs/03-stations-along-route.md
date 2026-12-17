# Spec 03: Stations along the route

| | |
|---|---|
| **Status** | Verified (all acceptance tests pass) |
| **Serves** | F3, N2, D-05, D-13 (spec 00) |
| **Last updated** | 2026-12-18 |

## 1. Context

The optimizer (spec 04) needs, for one route, the list of stations the truck could stop at, each with **where it is along the route** (a mile marker) and **how far off the route** it is (detour). This must take milliseconds, because it runs on every request.

The catch is spec 01's known limitation: stations sit at their **town centre**, while truck stops are at highway exits. Measured on New York → Los Angeles, 38 stations on I-80, I-70 and I-15 (highways the truck drives) look 5 to 14 miles off the route only because their town centre is away from the interstate. A plain distance rule would drop them or charge a detour that doesn't exist.

## 2. Requirements

| ID | Requirement |
|---|---|
| R1 | Compute cumulative miles along the route, scaled so the last point equals the provider's reported distance |
| R2 | A station is a candidate if **either** (a) its town centre is within `CORRIDOR_MILES` (default **5**) of the route, **or** (b) its address names a highway (`I-80`, `US-6`, `SR-28`) that the route uses within ±15 miles along the route, and its town centre is within `HIGHWAY_MATCH_MILES` (default **20**) of the route |
| R3 | Each candidate gets a **mile marker** (cumulative miles at the nearest route point) and a **one-way detour**: 0 for a highway match (it is at an exit on the route), otherwise its distance to the route. The optimizer charges `2 × detour` miles of fuel when it stops there (D-05) |
| R4 | Candidates come back sorted by mile marker, each station at most once |
| R5 | Routing makes the same **one** call, now asking for the highway name of each stretch (`steps=true` on OSRM, `instructions` on OpenRouteService). If a provider gives no highway names, rule (b) simply doesn't apply |
| R6 | Flag a route that passes through Canada or Mexico (D-13), e.g. Buffalo → Detroit through Ontario. Only US stations can be stops anyway (spec 01 dropped the Canadian rows) |
| R7 | Speed: under 30 ms for a coast-to-coast route. Station coordinates are held in memory, built once per process |

## 3. Design

`trips/corridor.py`

- **`StationIndex`**: all stations as numpy arrays (unit-sphere xyz, price, highways parsed from the address). Built once per process from the `FuelStation` table.
- **`RouteGeometry`**: route points as unit-sphere xyz, cumulative miles, and the highway names of each stretch.
- **`find_candidates(geometry, index)`**:
  1. Keep stations inside the route's bounding box plus 20 miles (numpy mask).
  2. Build a KD-tree over the route points (scipy `cKDTree`); one vectorised query gives every station's nearest route point and distance. Straight-line distance between unit vectors is converted to miles on the Earth's surface.
  3. Apply rule (a) or (b) and return `CandidateStop(station, mile, detour_miles, on_route_highway)`.
- **Highway names** are normalised on both sides: `I-80`, `I 80 Express` and `I 80; US 6` all give `I 80`; `US-6` gives `US 6`; state routes `SR-28` in PA give `PA 28`.
- **Canada/Mexico check**: sample a route point every 25 miles, test only samples north of 41.6° or south of 32.8° (the only latitudes where a neighbour is adjacent) against the Natural Earth outlines from spec 02.

New dependencies: `numpy`, `scipy`.

## 4. Acceptance tests

| Test | Checks |
|---|---|
| Mile markers | On a synthetic straight route, a station beside mile 100 gets mile ≈ 100 and the right detour |
| Corridor | A station 4 miles off is a candidate; 8 miles off is not, unless it's on a highway the route uses nearby |
| Highway match | A station on `I-80` 12 miles from the route counts as on the route (detour 0) only where the route is on I 80 |
| Normalisation | `I 80 Expr`, `I 80; US 6`, `SR-28` (PA) normalise as above |
| Sorted, unique | Candidates are sorted by mile and contain no station twice |
| Real route | New York → Los Angeles (recorded OSRM response, no network): hundreds of candidates, no gap between consecutive candidates over 500 miles, under 30 ms |
| Canada | Recorded Buffalo → Detroit route is flagged; New York → Los Angeles is not |

## 5. Results (2026-12-18)

| Route (live, 1 external call each) | Miles | Candidates | Routing call | Corridor search |
|---|---|---|---|---|
| New York, NY → Los Angeles, CA | 2,810 | 388 (282 on a route highway) | 1.2 s | 15 ms |
| Chicago, IL → Houston, TX | 1,083 | 170 | 0.2 s | 9 ms |
| Seattle, WA → Miami, FL | 3,326 | 427 | 0.6 s | 22 ms |

- Station index (6,626 stations into numpy arrays): 26 ms, once per process.
- On New York → Los Angeles, the longest stretch between candidates is 240 miles, well inside the 500-mile range.
- Asking OSRM for highway names (`steps=true`) grows the response from 165 KB to about 425 KB; it is still one call.
- Buffalo → Detroit is flagged as passing through Canada; New York → Los Angeles is not. The check takes under 2 ms.
- Tests: 19 new in `tests/test_corridor.py` (synthetic routes plus two recorded real OSRM responses in `tests/fixtures/`), 120 in total, no network.
