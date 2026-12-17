# Fuel Route API

A Django API that plans a truck trip between two places in the USA and picks **where to refuel and how much to buy** so the fuel bill is as low as possible. The truck has a 500-mile range and does 10 mpg; prices come from the provided price file. Each answer has the route, the itemised fuel stops, the total fuel cost and a link to an interactive map. It is built from **one external routing call**, or none for a repeat.

![New York to Los Angeles: 6 fuel stops, $709.19](docs/images/map-new-york-los-angeles.jpg)

- **One routing call per request**, shown in every response (`meta.external_api_calls`) and checked by tests. Everything else (place lookups, station positions, US borders) is precomputed and offline.
- **Provably cheapest plan.** An exact dynamic programme, checked against an exhaustive search on 600 random trips. The common "arrive nearly empty at every stop" approach gets 45% of those trips wrong.
- **Stations matched to the highways the route actually uses**, so a truck stop on I-80 is never treated as a detour just because its town centre is off the interstate.
- **Fast:** 5 to 46 ms of our own work per request; a repeated request returns in 2 to 5 ms.

## Quick start

Python 3.12 or newer (tested on 3.12 and 3.13). No API key needed. Setup takes under a minute.

```bash
git clone https://github.com/MihirSahai/fuel-route-api.git
cd fuel-route-api
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py load_fuel_stations      # reads the price file, offline, about half a second
python manage.py runserver
```

Then try it:

```bash
curl -s -X POST http://127.0.0.1:8000/api/v1/route/ \
  -H "Content-Type: application/json" \
  -d '{"start": "New York, NY", "finish": "Los Angeles, CA"}'
```

- **Map:** open the `map_url` from the response in a browser.
- **Swagger UI:** http://127.0.0.1:8000/api/docs/
- **Postman:** import [`postman/Fuel-Route-API.postman_collection.json`](postman/Fuel-Route-API.postman_collection.json). It has the happy path, the cache, the cheapest-fuel variant and the error cases, each with tests.
- **Optional:** copy `.env.example` to `.env` and set `ORS_API_KEY` (free at openrouteservice.org) to route with OpenRouteService's truck profile. Without a key the API uses the public OSRM server.

## The API

`POST /api/v1/route/` (or `GET /api/v1/route/?start=…&finish=…`)

```json
{"start": "New York, NY", "finish": {"lat": 34.0522, "lng": -118.2437}, "stop_cost_usd": 10}
```

`start` and `finish` accept `"City, ST"`, `"lat,lng"` or `{"lat": …, "lng": …}`. Both must be in the contiguous 48 states or DC.

The response (abridged):

```json
{
  "plan_id": "8c073798bd60",
  "map_url": "http://127.0.0.1:8000/api/v1/route/8c073798bd60/map/",
  "summary": {
    "total_distance_miles": 2810.5, "fuel_stop_count": 6,
    "total_fuel_cost_usd": 709.19, "total_gallons_purchased": 231.048, "average_price_per_gallon_usd": 3.069,
    "fuel_burned_gallons": 281.049, "start_fuel_gallons": 50.0, "finish_fuel_gallons": 0.0,
    "cheapest_possible": {"total_fuel_cost_usd": 702.49, "fuel_stop_count": 15}
  },
  "fuel_stops": [
    {"sequence": 1, "name": "SHEETZ #639", "address": "I-80 Exit 223", "city": "Youngstown", "state": "OH",
     "mile_marker": 396.1, "on_route_highway": true, "price_per_gallon_usd": 3.059,
     "fuel_on_arrival_gallons": 10.386, "gallons_purchased": 35.705, "cost_usd": 109.22, "purchase": "buy_to_next_stop"}
  ],
  "assumptions": {"tank_range_miles": 500.0, "miles_per_gallon": 10.0, "start_fuel": "full", "stop_cost_usd": 10.0},
  "meta": {"external_api_calls": 1, "cache_hit": false, "routing_provider": "osrm",
           "timings_ms": {"locations": 0.2, "routing": 1075.4, "stations_along_route": 15.4, "optimizer": 25.4, "total": 1116.4}},
  "route": {"type": "FeatureCollection", "features": ["route line, start, finish and each stop as GeoJSON"]}
}
```

- `total_fuel_cost_usd` is exactly the sum of the stops' `cost_usd`.
- `start_fuel + gallons bought − fuel burned = fuel left`, so the numbers can be checked by hand.
- `include_geometry: false` leaves out the GeoJSON; the `map_url` still works.

Errors share one shape, `{"error": {"code", "message", "field"?, "details"?}}`, and never contain a stack trace:

| HTTP | Code | When |
|---|---|---|
| 400 | `INVALID_REQUEST`, `INVALID_LOCATION`, `LOCATION_NOT_FOUND`, `LOCATION_OUTSIDE_USA` | Bad input; Toronto, Tijuana, Alaska or Hawaii |
| 422 | `NO_ROUTE_FOUND`, `NO_FUEL_IN_RANGE` | No road route; a stretch with no station within 500 miles (`details` gives the mile markers and coordinates) |
| 503 | `ROUTING_UNAVAILABLE`, `GEOCODING_UNAVAILABLE`, `STATIONS_NOT_LOADED` | Provider down or timed out; `load_fuel_stations` not run |

Also `GET /api/health/` and `GET /api/docs/`.

## How it works

```
start, finish ──► 1. resolve places (offline) ──► 2. ONE routing call ──► 3. stations along the route
                                                                                      │
        map page ◄── 5. response + GeoJSON + cache ◄── 4. cheapest fuel plan ◄────────┘
```

1. **Places, offline** (`trips/locations.py`, `trips/us_boundary.py`). `"City, ST"` is looked up in the US Census place list; coordinates are checked against US Census state outlines, with Canada and Mexico outlines so border towns like Windsor and Tijuana are rejected. Only text that can't be resolved offline (a landmark) uses an online geocoder, and that call is counted.
2. **One routing call** (`trips/routing.py`). OSRM by default (no key), OpenRouteService `driving-hgv` when `ORS_API_KEY` is set, falling back to OSRM if it fails. The call returns the road geometry and the highway name of every stretch. Every external call goes through a per-request budget of 3 that refuses a fourth.
3. **Stations along the route** (`trips/corridor.py`). All 6,626 stations sit in memory as unit vectors; one KD-tree query gives each station's mile marker and distance from the route. A station counts if it is within 5 miles, or if its address names a highway the route uses nearby (`I-80, EXIT 47B` and route stretch `I 80`). Those are at an exit on the route, so no detour is charged; others cost 2 × their distance in extra fuel.
4. **Cheapest plan** (`trips/optimizer.py`, pure Python). See the next section.
5. **Response, map and caches** (`trips/serializers.py`, `trips/geojson.py`, `trips/views.py`). The route is simplified for the response (35,390 → about 3,300 points). The plan is stored so `map_url` and repeat requests need no new routing call.

## Why the plan is the cheapest

For a fixed sequence of stops there is always an optimal plan in which, at every stop, the truck either **fills the tank** or **buys just enough to reach the next stop empty** (Khuller, Malekian and Mestre, *To fill or not to fill*, 2007). So the fuel on arrival at a stop can only be 0, or the tank minus the distance from an earlier stop where it filled up. A dynamic programme over (stop, fuel on arrival) is therefore exact over every choice of stops and amounts. With sorted arrival levels and running minima it runs in milliseconds on 400 candidate stations.

Many solutions assume the truck should arrive empty at every stop. It shouldn't: with a $3.00 station at mile 400, a $5.00 one at mile 800 and the finish at mile 1,100, buying just enough each time costs $240, while filling up at the cheap station and topping up at the dear one costs $220.

How this is verified (`tests/test_optimizer.py`):
- An **exhaustive search** over every set of stops and every whole-gallon purchase agrees with the optimizer on 600 random trips.
- The same check catches the "arrive empty" approach on 45% of them.
- Every plan is checked to be drivable: never below empty, never above a full tank, and the money adds up to the cent.

**Stop cost.** Without a cost per stop, the cheapest New York → Los Angeles plan makes 15 stops, some buying a gallon to save a few cents, which no driver would do. Each stop is therefore charged **$10 of driver time while choosing stops** (`stop_cost_usd`; 0 turns it off). That gives 6 stops for 1% more fuel. The $10 is never added to the fuel cost reported, and every response shows the cheapest possible bill alongside, so the trade-off is visible.

## External calls per request

| Start and finish given as | Calls |
|---|---|
| `"City, ST"` or coordinates (the normal case) | **1** (the route) |
| The same trip again | **0** (answer cache) |
| The same trip with another `stop_cost_usd` | **0** (route cache) |
| Same start and finish | **0** |
| A landmark or unknown text, per location | +1 (online geocoder, then cached) |
| OpenRouteService configured but failing | +1 (fallback to OSRM) |

Map tiles on the map page are loaded by the viewer's browser from OpenStreetMap, not by the API.

## Assumptions

| | |
|---|---|
| Tank | 500 miles of range at 10 mpg, so 50 gallons |
| Start | Full tank; arrive with as little fuel as needed. Trips of 500 miles or less need no fuel |
| Optimal | Lowest fuel cost, with $10 per stop charged while choosing (configurable, 0 = pure cheapest) |
| Price | Stations listed several times in the file (597 have different prices, with no date) use the **mean** |
| Station position | Centre of the station's town (US Census). Stations on a highway the route uses are treated as at an exit on the route; others pay 2 × their distance as a detour |
| Area | Contiguous 48 states and DC. The file's Canadian rows (620) are dropped; Alaska and Hawaii have no stations |
| Purchases | Any amount, rounded to 0.001 gal; money is exact (`Decimal`), rounded to the cent per stop |

## The price file

`load_fuel_stations` reads the company's CSV unchanged and reports what it did:

```
Rows read:                      8151
Canadian rows dropped:          620
Duplicate rows merged:          905 (487 stations had several prices; mean used)
US stations:                    6626
  placed by Census place:       6298
  placed by Census township:    143
  placed by saved lookups:      185
  left out (city not found):    0
Loaded 6626 stations (100.0%) in 0.42s
```

The file has no coordinates (the `Address` column is highway and exit text such as `I-44, EXIT 283 & US-69`). Stations are placed at their town's centre from US Census Gazetteer files, with spelling variants handled (`Mc Calla`/`McCalla`, `Nashville`/`Nashville-Davidson`). The 141 small towns the Census doesn't list were looked up once with OpenStreetMap and saved in `data/reference/geocoded_cities.json`. Seven of those lookups had picked a same-name town elsewhere in the state; they were checked against each station's highway and corrected by hand (marked `corrected_by_hand`).

## Performance

Measured with `scripts/benchmark.py` against a freshly started server and the free OSRM server:

| Route | Miles | Stops | Fuel cost | Calls | First request | Our compute | Repeat |
|---|---|---|---|---|---|---|---|
| New York, NY → Los Angeles, CA | 2,810 | 6 | $709.19 | 1 | 1,256 ms | 41 ms | 5 ms |
| Seattle, WA → Miami, FL | 3,326 | 7 | $847.17 | 1 | 348 ms | 46 ms | 5 ms |
| Boston, MA → San Diego, CA | 3,050 | 7 | $785.58 | 1 | 524 ms | 45 ms | 5 ms |
| Chicago, IL → Houston, TX | 1,083 | 2 | $168.86 | 1 | 301 ms | 13 ms | 2 ms |
| Atlanta, GA → Denver, CO | 1,396 | 3 | $260.54 | 1 | 263 ms | 20 ms | 3 ms |
| San Francisco, CA → Salt Lake City, UT | 762 | 1 | $87.46 | 1 | 235 ms | 6 ms | 3 ms |
| Dallas, TX → Houston, TX | 238 | 0 | $0.00 | 1 | 198 ms | 5 ms | 3 ms |

- **First request** is almost all the routing call. **Our compute** is everything else: stations along the route plus the optimizer, run twice (the chosen plan and the cheapest possible).
- The server loads stations and offline place data at start-up (about 0.35 s), so no request pays for it.
- Responses are gzipped: coast to coast is 78 KB raw, 26 KB on the wire.
- The cache is in-process memory by default; set `REDIS_URL` (and `pip install redis`) to share it between processes.

## Tests

```bash
pip install -r requirements-dev.txt
pytest          # 173 tests, about 6 seconds, no network
ruff check . && ruff format --check .
```

| Area | What is covered |
|---|---|
| Optimizer | Exhaustive-search agreement on 600 random trips, the counterexample, drivability, 0/500/501-mile trips, detours, ties, gaps |
| Price file | Counts, Canada, mean prices, whitespace, bad input |
| Places and borders | Name variants, ambiguity, Toronto, Windsor, Tijuana, Alaska, Hawaii, coastal points |
| Routing | OSRM and OpenRouteService parsing, fallback, timeouts, the call budget never exceeding 3 |
| Stations along the route | Mile markers, corridor, highway matching, two recorded real routes |
| API, map, caching | Every response field and error code, the map page making no routing call, cache hits with 0 calls, gzip |

Routing is replaced in tests by real OSRM responses recorded in `tests/fixtures/`.

## Project layout

```
config/            settings, URLs, WSGI (warm start)
stations/          FuelStation model, price-file reader, Census city matcher, load_fuel_stations command
trips/             the API: locations, routing, corridor, optimizer, planner, views, map page
data/              the company's price file and the offline reference data (US Census, Natural Earth)
scripts/           one-off data preparation, benchmark
specs/             the spec for each part, written before the code (see below)
tests/             173 tests and recorded routes
postman/           Postman collection
```

## How it was built

Spec first: each part has a short spec in [`specs/`](specs/) written before its code, with requirements, design, acceptance tests and the measured results. [`specs/00-problem.md`](specs/00-problem.md) restates the brief and records every decision the brief leaves open. The commit history follows the same steps.

## Limitations and next steps

- **Station positions are town centres.** The highway match covers stations on the route's highways; the next step is snapping each station to its exit using the exit number in its address.
- **Prices are a static file.** A real service would ingest a live price feed and refresh the in-memory index.
- **OSRM's public server routes cars, not trucks.** Set `ORS_API_KEY` for truck routing, or self-host OSRM or OpenRouteService with a truck profile for production.
- **Thin coverage in some states.** California has only 8 stations in the file; when a stretch has no station within range, the API returns `NO_FUEL_IN_RANGE` with its location rather than an impossible plan.
- **Hours of service, tolls, truck restrictions** and multi-stop trips are out of scope.
