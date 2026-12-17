# Spec 00: Problem statement

| | |
|---|---|
| **Status** | Agreed (2026-12-18). D-01, D-02, D-04, D-10 decided by Mihir; the rest adopted as recommended unless a later spec changes them |
| **Last updated** | 2026-12-18 |
| **Deadline** | Submit by Sat 19 Dec 2026, 12:40 IST (3 days from the email of Wed 16 Dec, 12:43 IST) |
| **Next spec** | `01-data.md`: importing, cleaning and locating the fuel stations |

This document says *what* we are solving and *how we will know it is solved*. It deliberately contains no implementation design; each later spec designs one part and points back to the requirement IDs here (F1, N2, D-04, …).

---

## 1. The problem in one paragraph

A truck needs to drive between two places in the USA. It can drive 500 miles on a full tank and gets 10 miles per gallon. We have a list of about 6,600 US truck stops with their diesel prices. Given a start and a finish, the service must find the road route, decide **where to stop for fuel and how much to buy at each stop** so that the fuel bill is as low as possible without ever running dry, and return the route, the stops and the total cost in a form that can be drawn on a map. It must respond quickly and call the external routing service as little as possible: once per request is the goal.

## 2. The brief, verbatim

Copied from the company's email (also recorded in `SPOTTER_TAKEHOME_SPEC.md`).

**Assignment:**
- Build an API that takes inputs of start and finish location both within the USA
- Return a map of the route along with optimal location to fuel up along the route -- optimal mostly means cost effective based on fuel prices
- Assume the vehicle has a maximum range of 500 miles so multiple fuel ups might need to be displayed on the route
- Also return the total money spent on fuel assuming the vehicle achieves 10 miles per gallon
- Use the attached file below for a list of fuel prices
- Find a free API yourself for the map and routing

**Requirements:**
- Build the app in latest stable Django
- Send your results for this project within 3 days of receiving the exercise
- The API should return results quickly, the quicker the better
- The API shouldn't need to call the free map/routing API you found too much. One call to the map/route API is ideal, two or three is acceptable
- Make a Loom where you use Postman or similar API platform to demonstrate the API working while also giving a quick overview of your code (5 minutes max)
- Share the Github code with us

## 3. Requirements, each with a test we can run

### 3.1 Functional

| ID | Requirement | From the brief | Accepted when |
|---|---|---|---|
| F1 | Accept a start and a finish location, both in the USA | "inputs of start and finish location both within the USA" | `"Chicago, IL"`-style text and `{lat, lng}` both work; a location outside the USA gets a 400 response with a clear message |
| F2 | Find the driving route between them using a free routing API | "Find a free API yourself for the map and routing" | Response contains the route geometry and its total distance in miles |
| F3 | Choose fuel stops that make the trip as cheap as possible | "optimal location to fuel up … cost effective based on fuel prices" | On small generated cases, our total cost equals a brute-force solver's minimum (see section 7, trap T1) |
| F4 | Never let the truck run out: at most 500 miles between fills | "maximum range of 500 miles so multiple fuel ups might need to be displayed" | For every returned plan, fuel never goes below zero and never above tank capacity; trips that need 0, 1 or many stops all work |
| F5 | Say how many gallons to buy at each stop | Implied by F3 and F6: the cost can't be computed without it | Each stop lists gallons, price and cost |
| F6 | Return the total money spent on fuel at 10 mpg | "return the total money spent on fuel assuming … 10 miles per gallon" | `total_fuel_cost` equals the sum of the stop costs, to the cent |
| F7 | Return a map of the route with the stops on it | "Return a map of the route along with optimal location to fuel up" | The response includes map-ready data, and a URL that draws the route and stops in a browser without another routing call |
| F8 | Use only the provided file for prices | "Use the attached file below for a list of fuel prices" | Every price in a response can be traced to a row of the CSV |

### 3.2 Non-functional

| ID | Requirement | From the brief | Accepted when |
|---|---|---|---|
| N1 | Latest stable Django | "Build the app in latest stable Django" | Pinned to the latest release on PyPI at submission time (**6.1.4** on 2026-12-16; re-check on 18 Dec) |
| N2 | Fast | "return results quickly, the quicker the better" | Our own processing takes < 100 ms per request (routing call excluded), and a repeated request returns in < 50 ms. Timings are included in every response |
| N3 | Few external calls | "One call … is ideal, two or three is acceptable" | Exactly **1** external call when the inputs are coordinates or known US cities; never more than 3. The count is returned in every response and checked by a test |
| N4 | Runs for a reviewer with no surprises | Implied by "Share the Github code" | Fresh clone → setup → first request in under 5 minutes; the only network access needed at runtime is the routing call; no secrets in the repo |

### 3.3 Deliverables

| ID | Deliverable | Accepted when |
|---|---|---|
| DL1 | GitHub repository | Public, README explains setup, design and assumptions, tests pass, history is a series of small commits |
| DL2 | Loom video, 5 minutes or less | Shows the API working in Postman (or similar) *and* a walk through the code |
| DL3 | On-time submission | Repo link + Loom link submitted through the company's email form before the deadline |

## 4. Numbers that follow from the brief

- Tank capacity = 500 miles ÷ 10 mpg = **50 gallons**.
- A trip of *L* miles burns *L* ÷ 10 gallons.
- New York → Los Angeles is roughly 2,800 road miles, so about 280 gallons and at least 5 fuel stops (with a full tank at the start).
- At the CSV's median US price ($3.40/gal), that trip costs roughly $950 in fuel if every gallon is bought on the way; an optimal plan should come in under that.

## 5. The data: what the CSV really contains

Measured from `fuel-prices-for-be-assessment.csv` on 2026-12-16.

Columns: `OPIS Truckstop ID, Truckstop Name, Address, City, State, Rack ID, Retail Price`

| Fact | Number | Why it matters |
|---|---|---|
| Data rows | 8,151 | |
| Unique station IDs | 6,738 | The same station appears more than once |
| Station IDs with more than one price | 597 | Rows for one station differ **only** in price (same name, rack and city) and have no date, so we can't tell which price is current. Spread is up to $0.90 at one station. Needs a rule (D-02) |
| Rows in Canada (ON, AB, BC, MB, SK, QC, NS, NB, YT) | 620 | Out of scope for a US-only trip (D-03). They are also dearer: median $4.45 vs $3.40 in the US |
| US rows / unique US stations | 7,531 / 6,626 | The working set |
| US states with stations | 48 | **Alaska, Hawaii and DC have none.** California has only 16 rows; Oregon has 29 |
| City values with stray spaces | 1,256 | Must be cleaned before any lookup |
| Unique US (city, state) pairs | 3,808 | Small enough to locate every city once, offline |
| `Address` content | Highway and exit text, e.g. `I-44, EXIT 283 & US-69` | **There are no coordinates and no street addresses.** Normal geocoders do badly on this text. How we place stations on a map is a decision (D-04) |
| US price range | $2.69 to $6.40, many with 8 decimals | Money maths must not use floats |

## 6. What the brief leaves open, and the decisions we need

Each item is a question the brief does not answer. "Recommended" is a proposal; it becomes a decision when signed off. Every decision is also stated in the README and returned in the API response under `assumptions`.

| ID | Question | Options | Recommended | Status |
|---|---|---|---|---|
| D-01 | How much fuel is in the tank at the start? | (a) full, (b) empty, (c) let the caller choose | **Always full.** One fixed rule for every request; no option. The truck arrives with as little fuel as possible. Trips of 500 miles or less need no stops and cost $0 in fuel bought; the response says so and also reports total trip gallons | **Decided** |
| D-02 | Which price to use when a station has several? | lowest, mean, median | **Mean.** No row is marked as current, so an average is the neutral estimate; the lowest would quietly understate cost | **Decided** |
| D-03 | What about the Canadian rows? | drop, keep | **Drop on import, and log how many.** Both ends are in the USA by definition | Adopted |
| D-04 | Where is each station on the map? | (a) centre of its city, from an offline US places file; (b) geocode every station once with a free geocoder (6,600 stations at 1 request/second is about 2 hours, and poor on highway text); (c) (a) plus snapping to the named interstate | **(a) now, (c) if time allows.** Free, fast, deterministic, no runtime calls. Accuracy is "within a few miles"; stations in big cities share one point. Documented as a known limitation | **Decided** |
| D-05 | How far off the route can a station be, and does the detour cost fuel? | ignore detours, exclude far stations, or count the detour | **Count it:** stopping at a station *d* miles off the route costs about 2*d* miles of fuel. Look within a few miles of the route (exact width set in spec 03) | Adopted |
| D-06 | What does "optimal" mean exactly? | cheapest, fewest stops, fastest | **Lowest total fuel cost, with each stop charged $10 of driver time while choosing stops** (changed in spec 04: without it the cheapest plan makes 15 stops coast to coast, topping up a gallon to save cents). The $10 is never added to the fuel cost reported; a request can set it to 0. Time is not otherwise optimised | **Decided** (every response also shows the cheapest possible fuel bill and its stop count, so the trade-off is visible) |
| D-07 | What input formats are accepted? | city text, coordinates, full street addresses | **`"City, ST"` text and `{lat, lng}`.** Anything else falls back to the routing provider's geocoder, which uses up the call budget | Adopted |
| D-08 | What counts as a call to the routing API? | | **Every request our server makes to any external routing or geocoding service.** Map tiles loaded by the reviewer's browser when viewing the map page are not calls made by our API; the README says so | Adopted |
| D-09 | What does "return a map" mean? | static image, map data, an HTML page | **Both of:** GeoJSON (route plus stops) in the JSON response, and a `map_url` that draws it in a browser from cached data | Adopted |
| D-10 | Which free routing provider? | OpenRouteService (free key, truck profile, daily quota), OSRM public demo (no key, cars only, no uptime promise), others | **OSRM when no key is set** (so a reviewer can run it with zero sign-up), **OpenRouteService with the truck profile when `ORS_API_KEY` is set.** Current free limits written down in spec 02 | **Decided** |
| D-11 | Which parts of the USA? | all 50 states, contiguous 48 | **Contiguous 48 states plus DC as an endpoint.** Alaska and Hawaii are rejected with a clear message: the data has no stations there and Hawaii has no road link | Adopted |
| D-12 | Can the truck buy any amount? | any amount, whole gallons, full fills only | **Any amount.** Money is kept exact and rounded to cents only in the output | Adopted |
| D-13 | What if the provider's route crosses into Canada (Buffalo → Detroit is shortest through Ontario)? | allow it, forbid it | **Allow the route, but only US stations can be fuel stops**, and flag it in the response | Adopted |

## 7. Traps: things that look right but are wrong

**T1. "Buy just enough to reach the next stop" is not optimal.** Several public solutions model the trip as a shortest path where the truck arrives empty at every stop. Counterexample (empty tank at the start, 50-gallon tank):

| Place | Mile | Price |
|---|---|---|
| Station S | 0 | $3.00 |
| Station E | 400 | $5.00 |
| Finish | 600 | |

- Arrive-empty plan: buy 40 gal at S ($120), then 20 gal at E ($100). Total **$220**.
- Better plan: fill all 50 gal at S ($150), reach E with 10 gal left, buy 10 gal at E ($50). Total **$200**.

The right model lets the truck carry cheap fuel past expensive stations. Our algorithm must be checked against a brute-force solver on many small random cases.

**T2. Ignoring detours.** A station 10 miles off the route costs about 20 extra miles (2 gal, about $7). It can still be worth it if it is $0.30/gal cheaper on a 45-gallon fill ($13.50 saved). So far stations can't simply be ignored or excluded; the detour has to be costed (D-05).

**T3. Coordinate order.** GeoJSON uses `[lng, lat]`; encoded polylines and most people use `(lat, lng)`. A swap puts the route in Antarctica.

**T4. Double-counting duplicate stations.** Without deduplication the same station appears several times as candidates and can be "chosen" twice.

**T5. Gaps in coverage.** With thin data in some states, a route can have a stretch of more than 500 miles with no reachable station. The service must detect this and say where the gap is, not return an impossible plan.

**T6. Floating-point money.** `0.1 + 0.2 != 0.3`. Use exact decimals for prices and totals.

## 8. Out of scope

Live fuel prices, hours-of-service rules for drivers, truck restrictions beyond what the routing profile provides (bridge heights, hazmat), waypoints or multi-stop trips, user accounts and auth, a front-end beyond a single map page, Alaska, Hawaii and US territories.

## 9. Priorities

With under three days, the order is:

1. **Must** (without these, the submission fails): F1 to F8, N1, N3, DL1 to DL3. It runs first time from a clean clone.
2. **Should** (this is what moves a submission from "works" to "strong"): optimality proven by a brute-force test (T1), detours costed (T2), N2 measured and shown, honest data handling (section 5), clear errors, README with design decisions and assumptions.
3. **Could** (only after everything above is done): Swagger docs, Postman collection, Docker, station snapping to interstates, Redis.

## 10. Done means

- [x] Every row of section 3 passes its "Accepted when" check (specs 01 to 07, 173 tests).
- [x] Every decision in section 6 is Decided or Adopted, and appears in the README and in `assumptions`.
- [x] Traps T1 to T6 each have a test: T1 `test_carries_cheap_fuel_past_an_expensive_station` and the brute-force tests, T2 `test_detour_is_paid_for`, T3 `test_response_has_geojson_in_lng_lat_order`, T4 `test_duplicate_station_merged_with_mean_price`, T5 `test_gap_longer_than_the_range_is_reported`, T6 `test_new_york_to_los_angeles` (total = sum of stops).
- [x] A fresh clone runs and answers New York → Los Angeles with exactly 1 external call (spec 08).
- [ ] Loom recorded at 5:00 or less and submitted with the repo link before the deadline.
