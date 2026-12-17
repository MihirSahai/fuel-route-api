"""The cheapest fuel plan along a fixed route. Spec: specs/04-fuel-optimizer.md. Pure Python, no Django.

Model: positions are miles along the route; fuel is measured in miles of range (gallons x mpg).
Stopping at a station `detour_miles` off the route costs 2 x detour_miles of extra driving.

Key fact (Khuller, Malekian & Mestre, "To fill or not to fill", 2007): for a fixed sequence of
stops there is an optimal plan where, at every stop, the truck either fills the tank or buys just
enough to reach the next stop empty. So the fuel on arrival at a stop is either 0 or
`tank - dist(i, j)` for an earlier stop i where it filled up, and a dynamic programme over
(stop, arrival fuel) finds the minimum over every choice of stops and amounts.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from trips.errors import TripError

TOLERANCE_MILES = 1e-6
STOP_PENALTY = 1e-7  # dollars: breaks exact cost ties in favour of fewer stops (D-06)
CENT = Decimal("0.01")
GALLON_STEP = Decimal("0.001")

FILL_UP = "fill_up"
BUY_TO_NEXT = "buy_to_next_stop"


class NoFuelInRange(TripError):
    status = 422
    code = "NO_FUEL_IN_RANGE"

    def __init__(self, gap_start_mile: float, gap_end_mile: float, tank_miles: float) -> None:
        super().__init__(
            f"No fuel station is reachable between mile {gap_start_mile:.0f} and mile {gap_end_mile:.0f} "
            f"of the route: that stretch is longer than the truck's {tank_miles:.0f}-mile range."
        )
        self.gap_start_mile = gap_start_mile
        self.gap_end_mile = gap_end_mile


@dataclass(frozen=True, slots=True)
class StopOption:
    mile: float
    detour_miles: float
    price_per_gallon: Decimal
    ref: object = None  # whatever the caller wants back (e.g. the station)


@dataclass(frozen=True, slots=True)
class PlannedStop:
    option: StopOption
    arrival_fuel_gallons: float
    gallons_purchased: Decimal
    departure_fuel_gallons: float
    cost: Decimal
    action: str  # FILL_UP or BUY_TO_NEXT


@dataclass(frozen=True, slots=True)
class FuelPlan:
    stops: list[PlannedStop]
    total_cost: Decimal
    total_gallons_purchased: Decimal
    route_miles: float
    detour_miles: float  # extra driving for the detours of the chosen stops (both ways)
    fuel_burned_gallons: float
    start_fuel_gallons: float
    finish_fuel_gallons: float
    options_considered: int
    options_after_pruning: int


def prune_same_spot(options: list[StopOption]) -> list[StopOption]:
    """At one spot keep only stations not beaten on both price and detour (a town's stations share a point)."""
    by_spot: dict[float, list[StopOption]] = {}
    for option in options:
        by_spot.setdefault(round(option.mile, 3), []).append(option)
    kept = []
    for group in by_spot.values():
        group.sort(key=lambda o: (o.price_per_gallon, o.detour_miles))
        best_detour = math.inf
        for option in group:
            if option.detour_miles < best_detour - TOLERANCE_MILES:
                kept.append(option)
                best_detour = option.detour_miles
    kept.sort(key=lambda o: (o.mile, o.detour_miles, o.price_per_gallon))
    return kept


def plan_fuel(
    options: list[StopOption],
    route_miles: float,
    tank_miles: float = 500.0,
    mpg: float = 10.0,
    start_fuel_miles: float | None = None,
    stop_cost: float = 0.0,
) -> FuelPlan:
    """Cheapest plan. Raises NoFuelInRange if some stretch of the route can't be covered.

    `stop_cost` (dollars) is charged per stop while choosing stops, standing in for the driver's time,
    so the plan doesn't stop to save a few cents. It is not part of the fuel cost reported.
    """
    per_stop = stop_cost + STOP_PENALTY
    start_fuel = tank_miles if start_fuel_miles is None else start_fuel_miles
    usable = [o for o in options if -TOLERANCE_MILES <= o.mile <= route_miles + TOLERANCE_MILES]
    stations = prune_same_spot(usable)
    # Node 0 is the start, 1..n the stations in mile order, n + 1 the finish.
    mile = [0.0, *(o.mile for o in stations), route_miles]
    detour = [0.0, *(o.detour_miles for o in stations), 0.0]
    price_per_mile = [0.0, *(float(o.price_per_gallon) / mpg for o in stations), 0.0]
    finish = len(mile) - 1

    def dist(i: int, j: int) -> float:
        return detour[i] + (mile[j] - mile[i]) + detour[j]

    # states[j][key] = (arrival fuel, min cost so far, back-pointer (i, key at i, action at i))
    states: list[dict[float, tuple[float, float, tuple | None]]] = [{} for _ in mile]
    states[0][_key(start_fuel)] = (start_fuel, 0.0, None)
    best_finish: tuple[float, tuple | None] = (math.inf, None)

    def relax(j: int, fuel: float, cost: float, back: tuple) -> None:
        key = _key(fuel)
        current = states[j].get(key)
        if current is None or cost < current[1] - 1e-12:
            states[j][key] = (fuel, cost, back)

    for i in range(finish):
        if not states[i]:
            continue
        arrivals = sorted(states[i].values(), key=lambda s: s[0])
        fuels = [s[0] for s in arrivals]
        if i == 0:  # the start: nothing to buy, the truck leaves with start_fuel
            for j in range(1, finish + 1):
                if mile[j] > start_fuel + TOLERANCE_MILES:
                    break
                leg = dist(0, j)
                if leg <= start_fuel + TOLERANCE_MILES:
                    back = (0, _key(start_fuel), None)
                    if j == finish:
                        best_finish = min(best_finish, (0.0, back), key=lambda b: b[0])
                    else:
                        relax(j, max(start_fuel - leg, 0.0), per_stop, back)
            continue

        p = price_per_mile[i]
        # cost - p * fuel is what matters for any purchase at i; keep running minima over sorted fuel.
        adjusted = [s[1] - p * s[0] for s in arrivals]
        prefix_best, prefix_arg = [], []
        for k, value in enumerate(adjusted):
            if not prefix_best or value < prefix_best[-1]:
                prefix_best.append(value)
                prefix_arg.append(k)
            else:
                prefix_best.append(prefix_best[-1])
                prefix_arg.append(prefix_arg[-1])
        fill_arg = prefix_arg[-1]
        fill_cost = prefix_best[-1] + p * tank_miles  # fill up, whatever the arrival fuel

        for j in range(i + 1, finish + 1):
            if mile[j] - mile[i] > tank_miles + TOLERANCE_MILES:
                break
            leg = dist(i, j)
            if leg > tank_miles + TOLERANCE_MILES:
                continue
            # Buy just enough at i to reach j empty: needs arrival fuel <= leg.
            pos = bisect_right(fuels, leg + TOLERANCE_MILES) - 1
            if pos >= 0:
                k = prefix_arg[pos]
                cost = prefix_best[pos] + p * leg
                back = (i, _key(fuels[k]), BUY_TO_NEXT)
                if j == finish:
                    if cost < best_finish[0]:
                        best_finish = (cost, back)
                else:
                    relax(j, 0.0, cost + per_stop, back)
            # Fill up at i, arrive at j with what's left. (Never useful for the last leg.)
            if j != finish:
                relax(j, tank_miles - leg, fill_cost + per_stop, (i, _key(fuels[fill_arg]), FILL_UP))

    if best_finish[1] is None:
        start, end = _coverage_gap(mile, dist, start_fuel, tank_miles)
        raise NoFuelInRange(start, end, tank_miles)
    return _build_plan(
        best_finish[1], states, stations, mile, detour, dist, finish, tank_miles, mpg, start_fuel, len(usable)
    )


def _key(fuel_miles: float) -> float:
    return round(fuel_miles, 6)


def _coverage_gap(mile, dist, start_fuel, tank_miles) -> tuple[float, float]:
    """Furthest reachable point (filling up everywhere) and the next station or finish beyond it."""
    reachable = [False] * len(mile)
    reachable[0] = True
    for j in range(1, len(mile)):
        reachable[j] = any(
            reachable[i] and dist(i, j) <= (start_fuel if i == 0 else tank_miles) + TOLERANCE_MILES
            for i in range(j)
            if mile[j] - mile[i] <= tank_miles + TOLERANCE_MILES
        )
    furthest = max(mile[i] for i in range(len(mile)) if reachable[i])
    beyond = min(m for m in mile if m > furthest + TOLERANCE_MILES)
    return furthest, beyond


def _build_plan(
    back, states, stations, mile, detour, dist, finish, tank_miles, mpg, start_fuel, considered
) -> FuelPlan:
    path = []  # (node, arrival fuel, action at node), finish-first
    next_node = finish
    node, key, action = back
    while node != 0:
        fuel, _, previous = states[node][key]
        path.append((node, fuel, action, next_node))
        next_node = node
        node, key, action = previous
    path.reverse()

    stops = []
    total_cost = Decimal(0)
    total_gallons = Decimal(0)
    for node, arrival, action, next_node in path:
        leg = dist(node, next_node)
        buy_miles = tank_miles - arrival if action == FILL_UP else max(leg - arrival, 0.0)
        gallons = Decimal(str(buy_miles / mpg)).quantize(GALLON_STEP, rounding=ROUND_HALF_UP)
        option = stations[node - 1]
        cost = (gallons * option.price_per_gallon).quantize(CENT, rounding=ROUND_HALF_UP)
        stops.append(
            PlannedStop(
                option=option,
                arrival_fuel_gallons=arrival / mpg,
                gallons_purchased=gallons,
                departure_fuel_gallons=(arrival + buy_miles) / mpg,
                cost=cost,
                action=action,
            )
        )
        total_cost += cost
        total_gallons += gallons

    detour_miles = 2 * sum(detour[node] for node, *_ in path)
    burned_miles = mile[finish] + detour_miles
    finish_fuel = start_fuel + sum(float(s.gallons_purchased) * mpg for s in stops) - burned_miles
    return FuelPlan(
        stops=stops,
        total_cost=total_cost,
        total_gallons_purchased=total_gallons,
        route_miles=mile[finish],
        detour_miles=detour_miles,
        fuel_burned_gallons=burned_miles / mpg,
        start_fuel_gallons=start_fuel / mpg,
        finish_fuel_gallons=max(finish_fuel, 0.0) / mpg,
        options_considered=considered,
        options_after_pruning=len(stations),
    )
