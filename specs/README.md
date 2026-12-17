# Specs

This project is built spec-first. Each part of the system gets a short spec **before** any code is written for it; the code and its tests then follow the spec, and the spec is updated if reality disagrees.

## How a spec moves

`Draft` → `Agreed` (decisions signed off) → `Built` (code and tests merged) → `Verified` (acceptance checks pass)

Each spec has the same sections: **Context** (which requirement IDs from spec 00 it serves) · **Requirements** · **Design** · **Acceptance tests** · **Open questions**.

## Index

| # | Spec | Covers | Serves | Status |
|---|---|---|---|---|
| 00 | [Problem statement](00-problem.md) | What we are solving, the data, decisions, traps, priorities | all | Agreed |
| 01 | [Data](01-data.md) | Import the CSV: clean, deduplicate, drop Canada, place each station on the map offline | F8, D-02, D-03, D-04 | Verified |
| 02 | [Routing and locations](02-routing-and-locations.md) | Turn inputs into coordinates offline, the one routing call, provider fallback, call counting | F1, F2, N3, D-07, D-08, D-10, D-11 | Verified |
| 03 | [Stations along the route](03-stations-along-route.md) | Find the stations near the route and where each one sits along it, fast | F3, N2, D-05, D-13 | Verified |
| 04 | [Fuel optimizer](04-fuel-optimizer.md) | The algorithm, its proof by brute force, detours, gaps in coverage, cost per stop | F3 to F6, D-01, D-06, D-12, T1, T2, T5 | Verified |
| 05 | [API contract](05-api.md) | Request, response and error shapes, assumptions block, timings | F1 to F7, N2 | Verified |
| 06 | [Map](06-map.md) | GeoJSON output and the HTML map page | F7, D-09 | Verified |
| 07 | [Speed and caching](07-speed-and-caching.md) | Warm start, answer/route/geocoder caches, gzip, measured numbers | N2, N3 | Verified |
| 08 | [Delivery](08-delivery.md) | README, Postman collection, Loom script, final clean-clone check, submission | N4, DL1 to DL3 | Built; Loom and submission pending |
