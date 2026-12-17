# Spec 06: Map

| | |
|---|---|
| **Status** | Verified (all acceptance tests pass) |
| **Serves** | F7, D-08, D-09, trap T3 (spec 00) |
| **Last updated** | 2026-12-18 |

## 1. Context

The brief says "return a map of the route along with optimal location to fuel up along the route". We return the map two ways (D-09): **data** any mapping tool can draw, and a **link** that draws it in a browser. Neither may cost another routing call.

## 2. Requirements

| ID | Requirement |
|---|---|
| R1 | The response includes `route`: a GeoJSON FeatureCollection with the route as a LineString, plus Point features for start, finish and each fuel stop (with the stop's details as properties) |
| R2 | Coordinates are GeoJSON order, `[lng, lat]`, rounded to 5 decimals (about 1 m) (T3) |
| R3 | The line is simplified (Douglas-Peucker, 0.02-mile tolerance, about 30 m) so a coast-to-coast response stays small; the full-resolution route is still used for all calculations |
| R4 | The response includes `map_url`, an HTML page with an interactive map (Leaflet, OpenStreetMap tiles), the totals, the "cheapest possible" comparison and the list of stops |
| R5 | The map page reads the plan stored when it was computed (Django cache, 24 hours). It makes **no external call** of its own. Map tiles are loaded by the viewer's browser from OpenStreetMap, not by our server, so they are not calls made by the API (D-08) |
| R6 | `include_geometry=false` leaves `route` out of the response for a lighter payload; `map_url` still works |
| R7 | An unknown or expired plan shows a friendly 404 page explaining how to get a new map |
| R8 | Text from the price file (station names, addresses) is escaped on the page: Django auto-escaping in the template, an escape function in the popups, and the GeoJSON embedded with `json_script` |

## 3. Design

| File | Responsibility |
|---|---|
| `trips/geojson.py` | Douglas-Peucker simplification (numpy) and the FeatureCollection |
| `trips/plan_store.py` | Save and load a computed plan by `plan_id` |
| `trips/templates/trips/route_map.html` | The map page: side panel (totals, comparison, stops) and Leaflet map with numbered stop markers and popups. Leaflet is loaded from unpkg with Subresource Integrity hashes |
| `trips/views.py` → `route_map` | Renders a stored plan |

`plan_id` is a hash of the rounded coordinates and stop cost, so asking for the same trip again gives the same map URL.

## 4. Acceptance tests (`tests/test_map.py`)

| Test | Checks |
|---|---|
| Simplification | Straight line → 2 points; an L-shaped route keeps its corner; the real route shrinks more than 5× and keeps both ends |
| GeoJSON | First line coordinate is New York as `[lng, lat]`; features are route, start, finish, then one per stop with matching coordinates; under 150 KB |
| `include_geometry=false` | No `route` key; `map_url` present |
| Map page | 200; shows the first stop's name and the total cost; the routing provider is **not** called again |
| Unknown plan | 404 with an explanation |
| 0-mile trip | The LineString still has 2 positions; map page renders |

## 5. Results (2026-12-18)

- New York → Los Angeles: 35,390 route points → 3,305 on the map; response 78 KB including the GeoJSON; simplification about 25 ms.
- Checked in a real (headless) Chrome: the cross-country and short-trip maps render, with numbered stops and fitted bounds.
- **Found while building:** Leaflet only zooms in whole steps by default, so a coast-to-coast route filled half the map (level 5 would be too wide). Fractional zoom (`zoomSnap: 0.25`) lets it fill the view.
- Tests: 8 new, 167 in total.
