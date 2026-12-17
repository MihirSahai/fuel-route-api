# Spec 01: Fuel station data

| | |
|---|---|
| **Status** | Verified (all acceptance tests pass) |
| **Serves** | F8, D-02, D-03, D-04, traps T4 and T6 (spec 00) |
| **Last updated** | 2026-12-18 |

## 1. Context

The API needs, for every US truck stop, **one price** and **one map position**. The company's CSV gives neither cleanly: stations repeat with different prices, 620 rows are Canadian, city names have stray spaces, and there are no coordinates at all (the `Address` column is highway and exit text such as `I-44, EXIT 283 & US-69`).

This spec turns that CSV into a clean `FuelStation` table, **once, offline**. Nothing in this spec runs during an API request.

## 2. Requirements

| ID | Requirement |
|---|---|
| R1 | Read the company's CSV exactly as delivered. No manual edits to the file |
| R2 | Trim whitespace in every text field; upper-case state codes |
| R3 | Drop rows whose state is a Canadian province or territory, and report how many |
| R4 | Merge rows that share an `OPIS Truckstop ID` into one station. **Price = mean of its rows' prices** (D-02), kept as an exact decimal (8 decimal places, banker's rounding). Name, address, city and rack come from the station's first row. Keep how many rows were merged |
| R5 | Give every station the coordinates of **its city's centre** (D-04), looked up in this order: (1) US Census places, (2) US Census county subdivisions (towns and townships), (3) a saved list of one-time geocoder lookups for the few small places the Census files don't list. Record which source placed each station |
| R6 | Match city names despite spelling differences: `St.`/`Saint`, `Ft.`/`Fort`, `Mt.`/`Mount`, `Mc Calla`/`McCalla`, `De Forest`/`DeForest`, and merged city-county governments (`Nashville-Davidson`, `Macon-Bibb County`, `Boise City`) |
| R7 | A station that cannot be placed is **left out and listed** in the report, never given a guessed position. Target: at least 99% of stations placed |
| R8 | Loading is **one command, fully offline, repeatable**: running it twice gives the same table. Under 10 seconds |
| R9 | The command prints a short report: rows read, Canadian rows dropped, duplicate rows merged, stations placed by each source, stations left out |

## 3. Design

### Data files (all committed)

| File | What it is |
|---|---|
| `data/fuel-prices-for-be-assessment.csv` | The company's file, unchanged |
| `data/reference/us_places.csv` | US Census 2025 Gazetteer, places (cities, towns, villages, CDPs): state, name, lat, lng, land area. Trimmed from the Census file by `scripts/prepare_census_gazetteer.py` |
| `data/reference/us_county_subdivisions.csv` | US Census 2025 Gazetteer, county subdivisions (townships, New England towns). Same columns, same script |
| `data/reference/geocoded_cities.json` | City → coordinates for the places the Census files don't list, looked up **once** from OpenStreetMap's Nominatim and saved. Only the command's `--fill-missing-online` flag ever calls the network |

The Census Gazetteer files are public domain. Reusing `us_places.csv` later (spec 02) lets the API resolve `"Chicago, IL"` without a network call.

### Code

| File | Responsibility |
|---|---|
| `stations/price_file.py` | Read and clean the CSV, drop Canada, merge duplicates. Pure Python, no Django |
| `stations/city_locator.py` | Normalise city names and look up a city centre from the reference files. Pure Python, no Django |
| `stations/models.py` | `FuelStation` model |
| `stations/management/commands/load_fuel_stations.py` | Ties the two together, writes the table in one transaction, prints the report |

### `FuelStation` fields

`opis_id` (primary key) · `name` · `address` · `city` · `state` · `rack_id` · `price_per_gallon` (decimal, 8 places) · `price_rows_merged` · `lat` · `lng` · `location_source` (`census_place`, `census_county_subdivision` or `geocoder`)

### Known limitation (stated in the README)

A station sits at its city's centre, not at its exact exit, so it can be a few miles off. Stations in big cities share one point. That is acceptable for choosing fuel stops along a 500-mile range, and it keeps every request free of geocoding calls. Snapping stations to the named interstate is future work.

## 4. Acceptance tests

| Test | Checks |
|---|---|
| Canadian rows dropped | No station with a province code is loaded; the count is reported |
| Duplicates merged | Station 105 (6 rows, prices $3.269 to $3.429) loads once, price = mean, `price_rows_merged = 6` |
| Whitespace | `"New Castle                 "` becomes `New Castle` |
| Name variants | `Saint Johns`/`St. Johns`, `Mc Calla`/`McCalla`, `Nashville`/`Nashville-Davidson` all resolve |
| No guessing | An unknown city is left out and reported, not placed |
| Positions are sane | Every loaded station lies inside the contiguous US and inside its own state's Census extent |
| Repeatable | Running the command twice leaves the same number of rows and the same prices |
| Offline | The command makes no network call without `--fill-missing-online` |

## 5. Results (2026-12-18)

| Measure | Value |
|---|---|
| Rows read | 8,151 |
| Canadian rows dropped | 620 |
| Duplicate rows merged | 905 (487 stations had more than one price; mean used) |
| US stations | 6,626 |
| Placed by Census place | 6,298 (95.0%) |
| Placed by Census town or township | 143 (2.2%) |
| Placed by saved one-time lookups | 185 stations in 141 small towns (2.8%) |
| Left out | **0** |
| Load time, fresh database | 0.42 s, no network |
| Tests | 36 passing (`tests/test_price_file.py`, `test_city_locator.py`, `test_load_fuel_stations.py`) |

### What we found while building

- **Same-name towns.** The geocoder put 7 of the 141 looked-up towns in the wrong same-name town in the same state (for example Liberty Exxon on US-15 went to Liberty near Pittsburgh, 167 miles from Liberty in Tioga County). Every looked-up town whose name occurs more than once in its state was checked against the station's highway and exit, and the 7 were corrected by hand. Each correction is marked `corrected_by_hand` in `geocoded_cities.json` with the reason.
- **County centres.** Two lookups resolved to a county rather than a town (`Chesterfield, VA` and `Saint Johns, FL`), so those stations may be 10 to 15 miles off. Listed as a known limitation.
- **Thin coverage.** After merging, California has only **8** stations and Oregon very few. Long trips inside the West Coast may have stretches longer than 500 miles with no station near the route. Spec 04 must detect and report this (trap T5), not hide it.
- **`Pryor, OK`** is officially "Pryor Creek" in the Census; the lookup resolved it correctly.
