"""Time real routes against a running server and print a Markdown table (spec 07, R8).

    python manage.py runserver            # in one terminal (a fresh start, so caches are empty)
    python scripts/benchmark.py           # in another

Each route is requested three times: first (computed, one routing call), again (answer cache),
and with stop_cost_usd=0 (a new plan on the cached route).
"""

from __future__ import annotations

import argparse
import time

import requests

ROUTES = [
    ("New York, NY", "Los Angeles, CA"),
    ("Seattle, WA", "Miami, FL"),
    ("Boston, MA", "San Diego, CA"),
    ("Chicago, IL", "Houston, TX"),
    ("Atlanta, GA", "Denver, CO"),
    ("San Francisco, CA", "Salt Lake City, UT"),
    ("Dallas, TX", "Houston, TX"),
]


def timed_post(session: requests.Session, url: str, body: dict) -> tuple[float, dict, int]:
    started = time.perf_counter()
    response = session.post(url, json=body, headers={"Accept-Encoding": "gzip"}, timeout=60)
    elapsed_ms = (time.perf_counter() - started) * 1000
    wire_bytes = int(response.raw.tell()) if response.raw else len(response.content)
    return elapsed_ms, response.json(), wire_bytes


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    args = parser.parse_args()
    url = f"{args.base_url.rstrip('/')}/api/v1/route/"
    session = requests.Session()

    print(
        "| Route | Miles | Stops | Fuel cost | Calls | First request | Our compute | Repeat (cached) "
        "| New stop cost (cached route) | Gzipped size |"
    )
    print("|---|---|---|---|---|---|---|---|---|---|")
    for start, finish in ROUTES:
        body = {"start": start, "finish": finish}
        first_ms, first, wire = timed_post(session, url, body)
        if "error" in first:
            print(f"| {start} → {finish} | | | {first['error']['code']} | | {first_ms:.0f} ms | | | | |")
            continue
        repeat_ms, repeat, _ = timed_post(session, url, body)
        restop_ms, restop, _ = timed_post(session, url, {**body, "stop_cost_usd": 0})
        meta, summary = first["meta"], first["summary"]
        compute_ms = meta["timings_ms"]["total"] - meta["timings_ms"].get("routing", 0)
        assert repeat["meta"]["cache_hit"] and repeat["meta"]["external_api_calls"] == 0
        print(
            f"| {start} → {finish} | {summary['total_distance_miles']:,.0f} | {summary['fuel_stop_count']} "
            f"| ${summary['total_fuel_cost_usd']:,.2f} | {meta['external_api_calls']} | {first_ms:,.0f} ms "
            f"| {compute_ms:.0f} ms | {repeat_ms:.0f} ms ({repeat['meta']['external_api_calls']} calls) "
            f"| {restop_ms:.0f} ms ({restop['meta']['external_api_calls']} calls) | {wire / 1024:.0f} KB |"
        )


if __name__ == "__main__":
    main()
