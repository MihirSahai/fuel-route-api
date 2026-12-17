# Spec 04: Fuel optimizer

| | |
|---|---|
| **Status** | Verified (all acceptance tests pass). Default stop cost awaiting Mihir's OK |
| **Serves** | F3, F4, F5, F6, D-01, D-05, D-06, D-12, traps T1, T2, T5, T6 (spec 00) |
| **Last updated** | 2026-12-18 |

## 1. The problem, precisely

A route of length *L* miles. The truck starts with a **full tank** (50 gallons, 500 miles of range) and burns 1 gallon per 10 miles. Along the route are candidate stations (spec 03), each with a mile marker *m*, a one-way detour *d* and a price *p* per gallon. Stopping at a station costs the extra 2*d* miles of driving. The truck may buy any amount at a stop, but never more than the tank holds, and must never run dry.

**Find the stops and the amount to buy at each so that the total spent on fuel is as low as possible.** Ties go to fewer stops (D-06).

**Stop cost (added while building, see section 6).** While choosing stops, each stop is charged `stop_cost_usd` (default **$10**, about 15 minutes of driver time). The reported fuel cost never includes it. A request can set it to 0 to get the pure cheapest fuel bill.

## 2. Why the common approach is wrong

Many solutions assume the truck arrives nearly empty at every stop and buys just enough for the next leg. Counterexample (full tank at the start):

| | Mile | Price |
|---|---|---|
| Station A | 400 | $3.00 |
| Station B | 800 | $5.00 |
| Finish | 1,100 | |

- "Just enough each time": arrive at A with 10 gal, buy 30 ($90); arrive at B empty, buy 30 ($150). **$240.**
- Optimal: fill up at A, buying 40 ($120); arrive at B with 10 gal, buy 20 ($100). **$220.**

The truck should carry cheap fuel past an expensive station.

## 3. The algorithm

**Key fact** (Khuller, Malekian and Mestre, *To fill or not to fill: the gas station problem*, 2007): for a fixed sequence of stops there is an optimal plan in which, at every stop, the truck either **fills the tank** or **buys just enough to reach the next stop with an empty tank**.

So the fuel the truck can have when it arrives at stop *j* is one of a few values: **0** (the previous stop bought just enough), or **500 − dist(i, j)** miles for some earlier stop *i* where it filled up (the start counts, as the truck leaves full). Here dist(i, j) = *d*ᵢ + (*m*ⱼ − *m*ᵢ) + *d*ⱼ, the drive from stop *i* back to the route, along it, and out to stop *j*.

A dynamic programme over (stop, arrival fuel), processing stops in mile order, gives the minimum cost over **every** choice of stops and amounts:

- **Fill up at *i*, go to *j*:** arrive with 500 − dist(i, j). Cost: the best value of (cost so far − *p*ᵢ × fuel on arrival) at *i*, plus *p*ᵢ × 500. This doesn't depend on *j*, so it is computed once per stop.
- **Buy just enough at *i* to reach *j* empty:** cost so far + *p*ᵢ × (dist(i, j) − arrival fuel), valid when the arrival fuel ≤ dist(i, j). With arrival fuels sorted and prefix minima, each (i, j) pair costs one binary search.

Pairs are only formed when dist(i, j) ≤ 500 miles. Roughly 70 stations lie within 500 miles of each other on a cross-country route, so the work is about *n* × 70 small steps: milliseconds.

**Before the DP:** stations at the same spot (spec 01 puts all of a town's stations at its centre) are reduced to those not beaten on both price and detour. Thirty Houston stations become one or two.

**Money:** the search runs on floats. The chosen plan is then priced exactly: gallons per stop rounded to 0.001 gal, times the `Decimal` price, rounded to the cent. The total is the sum of those stop costs, so it always matches the itemised stops (T6).

**Coverage gaps (T5):** if no plan exists, a reachability pass (filling up at every reachable station) finds the furthest mile the truck can reach and the next station or finish beyond it. That becomes a 422 `NO_FUEL_IN_RANGE` error naming both mile markers.

`trips/optimizer.py` is pure Python with no Django, so it can be read and tested on its own.

## 4. Acceptance tests

| Test | Checks |
|---|---|
| **Brute force** | On 600 random small trips (integer distances, detours and prices; stop costs $0, $1, $3, $10), the DP's cost equals an exhaustive search over every set of stops and every whole-unit purchase |
| The check has teeth | The same brute force catches the "arrive empty at every stop" approach on more than 25% of random trips |
| Counterexample (section 2) | Total $220; A buys 40 gal, B buys 20 gal |
| Never dry, never over-full | On every plan: fuel ≥ 0 on arrival everywhere, ≤ 50 gal on departure; start fuel + purchases − fuel burned = fuel left at the finish |
| Short trips | 0 miles and exactly 500 miles: 0 stops, $0. 501 miles: 1 stop |
| Detours | A cheaper station is skipped when its detour costs more than it saves, and used when it saves more |
| Same-spot duplicates | The cheaper of two stations at one spot is chosen |
| Ties | Equal prices → fewer stops |
| Gap | Stations more than 500 miles apart → `NO_FUEL_IN_RANGE` with the right mile markers |
| Real route | New York → Los Angeles (recorded): a valid plan with at least 5 stops, in under 100 ms |

## 5. Results (2026-12-18)

| Measure | Value |
|---|---|
| Brute-force agreement | 600 of 600 random trips (and every infeasible one is reported as infeasible by both) |
| "Arrive empty" approach on the same kind of trips | wrong on 109 of 242 feasible trips (45%) |
| New York → Los Angeles (recorded route) | 388 candidates → 208 after same-spot pruning; optimizer 12 to 25 ms |
| Tests | 21 in `tests/test_optimizer.py`, 141 in total |

## 6. Change found while building: a cost per stop

With no cost per stop, the true minimum for New York → Los Angeles is **$697.28 with 15 stops**, several of them buying 1 to 2 gallons to save a few cents, because a stop on the highway costs nothing in the model. No trucker would drive that plan. The brief says optimal "*mostly* means cost effective", which leaves room for this.

| Stop cost | Stops | Fuel bill | Smallest purchase |
|---|---|---|---|
| $0 | 15 | $697.28 | 1.1 gal |
| $2 | 7 | $701.21 | 11.1 gal |
| $5 to $15 | 6 | $703.98 | 17.4 to 27.4 gal |
| $25 | 5 | $723.41 | 35.2 gal |

**Default $10**: 6 stops instead of 15, for $6.70 (1%) more fuel. A fixed cost per stop keeps the algorithm exact (it is the same DP with a constant added on every transition into a stop) and the brute-force check covers it.
