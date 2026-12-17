"""Spec 04: the fuel optimizer finds the true minimum, and every plan it returns is drivable."""

import math
import random
import time
from decimal import Decimal

import pytest

from tests.conftest import recorded_route
from trips.corridor import RouteGeometry, find_candidates
from trips.optimizer import BUY_TO_NEXT, FILL_UP, NoFuelInRange, StopOption, plan_fuel

D = Decimal


def option(mile, price, detour=0.0, ref=None):
    return StopOption(mile, detour, D(str(price)), ref if ref is not None else f"@{mile}")


def brute_force_cost(options, route_miles, tank, start_fuel, stop_cost=0):
    """Exhaustive search over every set of stops and every whole-unit purchase (mpg = 1).

    Independent of the optimizer's theory: it does not assume "fill up or buy just enough".
    With integer distances, some optimal plan buys whole units, so this is the true minimum
    of (fuel cost + stop_cost per stop).
    """
    nodes = [(0, 0, 0)] + sorted((o.mile, o.detour_miles, int(o.price_per_gallon)) for o in options)
    nodes.append((route_miles, 0, 0))
    best = [[math.inf] * (tank + 1) for _ in nodes]
    best[0][start_fuel] = 0
    for i in range(len(nodes) - 1):
        m_i, d_i, price = nodes[i]
        for fuel_in in range(tank + 1):
            cost_in = best[i][fuel_in]
            if cost_in == math.inf:
                continue
            for bought in range(tank - fuel_in + 1) if i > 0 else [0]:
                fuel, cost = fuel_in + bought, cost_in + bought * price
                for j in range(i + 1, len(nodes)):
                    m_j, d_j, _ = nodes[j]
                    leg = d_i + (m_j - m_i) + d_j
                    arrival_cost = cost + (stop_cost if j < len(nodes) - 1 else 0)
                    if leg <= fuel and arrival_cost < best[j][fuel - leg]:
                        best[j][fuel - leg] = arrival_cost
    return min(best[-1])


def random_trip(rng):
    tank = rng.choice([10, 12, 15, 20])
    route = rng.randint(0, 4 * tank)
    count = rng.randint(0, min(8, max(route - 1, 0)))
    miles = sorted(rng.sample(range(1, route), count)) if route > 1 else []
    options = [option(m, rng.randint(1, 9), rng.choice([0, 0, 0, 1, 2, 3])) for m in miles]
    start_fuel = rng.choice([tank, tank, rng.randint(0, tank)])
    return options, route, tank, start_fuel


@pytest.mark.parametrize(("seed", "stop_cost"), [(0, 0), (1, 0), (2, 0), (3, 1), (4, 3), (5, 10)])
def test_matches_brute_force_on_random_trips(seed, stop_cost):
    rng = random.Random(seed)
    for _ in range(100):
        options, route, tank, start_fuel = random_trip(rng)
        expected = brute_force_cost(options, route, tank, start_fuel, stop_cost)
        if expected == math.inf:
            with pytest.raises(NoFuelInRange):
                plan_fuel(options, route, tank_miles=tank, mpg=1, start_fuel_miles=start_fuel, stop_cost=stop_cost)
            continue
        plan = plan_fuel(options, route, tank_miles=tank, mpg=1, start_fuel_miles=start_fuel, stop_cost=stop_cost)
        objective = plan.total_cost + stop_cost * len(plan.stops)
        assert objective == D(expected), (options, route, tank, start_fuel, stop_cost)
        assert_drivable(plan, route, tank, 1, start_fuel)


def assert_drivable(plan, route_miles, tank_miles, mpg, start_fuel_miles):
    """Fuel never below zero, never above the tank, and the books balance."""
    slack = 0.02  # purchases are rounded to 0.001 gal
    fuel, position, last_detour = start_fuel_miles, 0.0, 0.0
    for stop in plan.stops:
        fuel -= last_detour + (stop.option.mile - position) + stop.option.detour_miles
        assert fuel >= -slack, "ran dry before a stop"
        assert stop.arrival_fuel_gallons * mpg == pytest.approx(fuel, abs=slack)
        fuel += float(stop.gallons_purchased) * mpg
        assert fuel <= tank_miles + slack, "bought more than the tank holds"
        assert stop.gallons_purchased >= 0
        position, last_detour = stop.option.mile, stop.option.detour_miles
    fuel -= last_detour + (route_miles - position)
    assert fuel >= -slack, "ran dry before the finish"
    assert plan.total_cost == sum((s.cost for s in plan.stops), D(0))


def test_carries_cheap_fuel_past_an_expensive_station():
    """The counterexample to 'buy just enough each time' (spec 04, section 2)."""
    plan = plan_fuel([option(400, "3.00", ref="A"), option(800, "5.00", ref="B")], 1100)
    assert plan.total_cost == D("220.00")
    assert [(s.option.ref, s.gallons_purchased, s.action) for s in plan.stops] == [
        ("A", D("40.000"), FILL_UP),
        ("B", D("20.000"), BUY_TO_NEXT),
    ]


def test_spec_00_example_with_an_empty_tank():
    plan = plan_fuel([option(0, "3.00", ref="S"), option(400, "5.00", ref="E")], 600, start_fuel_miles=0)
    assert plan.total_cost == D("200.00")
    assert [s.gallons_purchased for s in plan.stops] == [D("50.000"), D("10.000")]


@pytest.mark.parametrize("route_miles", [0, 250, 500])
def test_trips_within_one_tank_need_no_stops(route_miles):
    plan = plan_fuel([option(100, "2.50")], route_miles)
    assert plan.stops == [] and plan.total_cost == 0
    assert plan.finish_fuel_gallons == pytest.approx(50 - route_miles / 10)


def test_one_mile_over_needs_one_small_stop():
    plan = plan_fuel([option(250, "3.00")], 501)
    assert [(s.gallons_purchased, s.cost) for s in plan.stops] == [(D("0.100"), D("0.30"))]


@pytest.mark.parametrize(
    ("cheap_price", "uses_cheap"),
    [("3.00", False), ("2.80", True)],  # detour: 20 extra miles = 2 extra gallons
)
def test_detour_is_paid_for(cheap_price, uses_cheap):
    # 900 miles from full: 40 gal needed. Beside the route at $3.10: $124.
    # 10 miles off the route: 42 gal. At $3.00 that's $126 (worse); at $2.80 it's $117.60 (better).
    plan = plan_fuel([option(450, cheap_price, detour=10, ref="off"), option(450.5, "3.10", ref="on")], 900)
    assert [s.option.ref for s in plan.stops] == (["off"] if uses_cheap else ["on"])
    assert plan.total_cost == (D("117.60") if uses_cheap else D("124.00"))


def test_cheapest_station_at_the_same_spot_wins():
    plan = plan_fuel([option(450, "3.50", ref="dear"), option(450, "3.20", ref="cheap")], 900)
    assert [s.option.ref for s in plan.stops] == ["cheap"]
    assert plan.options_after_pruning == 1


def test_equal_cost_prefers_fewer_stops():
    plan = plan_fuel([option(300, "3.00"), option(450, "3.00"), option(600, "3.00")], 900)
    assert len(plan.stops) == 1
    assert plan.total_cost == D("120.00")


def test_gap_longer_than_the_range_is_reported():
    with pytest.raises(NoFuelInRange) as error:
        plan_fuel([option(400, "3.00"), option(1000, "3.00")], 1300)
    assert (error.value.gap_start_mile, error.value.gap_end_mile) == (400, 1000)
    assert error.value.status == 422


def test_random_real_scale_plans_are_drivable():
    rng = random.Random(7)
    for _ in range(50):
        route = rng.uniform(0, 3000)
        options = [
            option(rng.uniform(0, route), round(rng.uniform(2.7, 4.5), 3), detour=rng.choice([0, 0, rng.uniform(0, 5)]))
            for _ in range(rng.randint(0, 300))
        ]
        try:
            plan = plan_fuel(options, route)
        except NoFuelInRange:
            continue
        assert_drivable(plan, route, 500, 10, 500)


def test_new_york_to_los_angeles(real_station_index):
    geometry = RouteGeometry.from_route(recorded_route("osrm_new_york_los_angeles.json"))
    candidates = find_candidates(geometry, real_station_index)
    options = [StopOption(c.mile, c.detour_miles, c.station.price_per_gallon, c.station) for c in candidates]
    started = time.perf_counter()
    plan = plan_fuel(options, geometry.total_miles)
    elapsed_ms = (time.perf_counter() - started) * 1000
    assert len(plan.stops) >= 5
    assert_drivable(plan, geometry.total_miles, 500, 10, 500)
    assert plan.total_gallons_purchased == pytest.approx(
        D(str((geometry.total_miles + plan.detour_miles - 500) / 10)), abs=D("0.05")
    )
    assert elapsed_ms < 200  # measured well under 100 ms; generous bound against slow machines


def arrive_empty_cost(options, route_miles, tank, start_fuel):
    """The common approach: a shortest path in which every stop buys exactly the next leg."""
    nodes = [(0, 0, 0)] + sorted((o.mile, o.detour_miles, int(o.price_per_gallon)) for o in options)
    nodes.append((route_miles, 0, 0))
    best = [math.inf] * len(nodes)
    best[0] = 0
    for i in range(len(nodes)):
        for j in range(i + 1, len(nodes)):
            leg = nodes[i][1] + (nodes[j][0] - nodes[i][0]) + nodes[j][1]
            if leg <= (start_fuel if i == 0 else tank):
                best[j] = min(best[j], best[i] + (0 if i == 0 else leg * nodes[i][2]))
    return best[-1]


def test_brute_force_check_catches_the_arrive_empty_approach():
    """The oracle is strong enough to matter: the common approach fails it on many random trips."""
    rng = random.Random(0)
    feasible = wrong = 0
    for _ in range(200):
        options, route, tank, start_fuel = random_trip(rng)
        expected = brute_force_cost(options, route, tank, start_fuel)
        if expected == math.inf:
            continue
        feasible += 1
        wrong += arrive_empty_cost(options, route, tank, start_fuel) != expected
    assert feasible > 50
    assert wrong / feasible > 0.25


def test_stop_cost_avoids_tiny_top_ups_for_almost_no_money(real_station_index):
    geometry = RouteGeometry.from_route(recorded_route("osrm_new_york_los_angeles.json"))
    options = [
        StopOption(c.mile, c.detour_miles, c.station.price_per_gallon, c.station)
        for c in find_candidates(geometry, real_station_index)
    ]
    cheapest = plan_fuel(options, geometry.total_miles, stop_cost=0)
    practical = plan_fuel(options, geometry.total_miles, stop_cost=10)
    assert len(cheapest.stops) > 10  # pure minimum tops up a gallon here and there
    assert len(practical.stops) <= 7  # 5 is the fewest possible for 2,794 miles on a 500-mile tank
    assert practical.total_cost <= cheapest.total_cost * D("1.02")
    assert min(s.gallons_purchased for s in practical.stops) > 10
