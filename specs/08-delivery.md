# Spec 08: Delivery

| | |
|---|---|
| **Status** | Built and checked. Loom and submission are Mihir's |
| **Serves** | N4, DL1, DL2, DL3 (spec 00) |
| **Last updated** | 2026-12-18 |

## 1. Requirements

| ID | Requirement |
|---|---|
| R1 | README a reviewer can act on in minutes: what it does, setup in a few commands, the API, how it works, why the plan is optimal, the call budget, assumptions, measured performance, tests, limitations |
| R2 | Postman collection covering the happy path, caching, the cheapest variant, the map, and error cases, with assertions |
| R3 | A fresh clone, following only the README, installs, loads data, serves the first request and passes all tests |
| R4 | A Loom script of 5 minutes or less: Postman demo, then a code tour (kept out of the repo) |
| R5 | No secrets or private notes in the repository |

## 2. Results (2026-12-18)

**Fresh clone (macOS, Python 3.13), following the README word for word:**

| Step | Result |
|---|---|
| `pip install -r requirements.txt` | 9 s |
| `migrate` + `load_fuel_stations` | 8 s; 6,626 stations, 0 left out |
| `runserver` | `Ready: 6626 stations and offline place data loaded in 350 ms` |
| First request, New York → Los Angeles | HTTP 200 in 1.1 s, 6 stops, $709.19, 1 external call |

**Python 3.12 (isolated interpreter via uv):** install, load and all 173 tests pass; ruff clean.

**Postman collection under Newman**, against a freshly started server: 10 requests, 31 assertions, 0 failures.

**Repository contents checked:** no `.env`, database, virtual environment, `notes/` or private brief in the clone. The Django secret key is generated per process unless `DJANGO_SECRET_KEY` is set.

Docker was not used for the check (the Docker service wasn't running on the build machine); the Python 3.12 run covers the oldest supported version instead.

## 3. Submission checklist (Mihir)

- [ ] Record the Loom using `notes/loom-script.md` (restart the server first so request 1 shows one routing call).
- [ ] Make the GitHub repo public: Settings → General → Danger Zone → Change visibility.
- [ ] Open the repo link in a private browser window to confirm it is visible without logging in.
- [ ] Submit the GitHub link and the Loom link through the company's email form before **Sat 19 Dec 2026, 12:40 IST**.
