<p align="center"><img src="docs/images/logo-wordmark.png" alt="FreshOpt logo" width="480"></p>

# FreshOpt: Risk-Aware Supply Chain Optimization for SCO

**TL;DR:** FreshOpt is a decision-support application for perishable supply chains built on InterSystems Supply Chain Orchestrator (SCO). It combines optimization, expiration-aware inventory allocation, supplier risk assessment, and humidity monitoring to support more reliable and sustainable fulfillment decisions during peak-demand periods.

It runs on the SCO Community Edition image `intersystems/supplychainorchestrator-community:2026.1-1.7.3` for CrunchCo's warehouse manager, as of the dataset date 2026-12-11, and covers all four contest tasks:
- **Task 1:** supplier on-time-delivery Business KPIs on SCO's SupplyShipmentCube.
- **Task 2:** a REST API that returns the next lot to pack, skipping expired lots and lots expiring within 3 weeks.
- **Task 3:** a humidity feed. An IRIS Business Service in SCO's production reads an external weather source, feeds a KPI, and opens, escalates and closes SCO Issues.
- **Task 4:** a one-screen warehouse dashboard.

**Try the dashboard without installing:** [Demo Mode](https://jxliujessie.github.io/holiday-rush-supply-chain/demo/) (GitHub Pages, no credentials). It replays real API responses recorded from a local install, read-only: nothing is computed in the browser, and "Replay storm" switches to the recorded Task 3 storm state. The live app, with the optimizer and the weather poll, runs on your own SCO instance (install below); its dashboard asks for your SCO user.

On top of these, FreshOpt adds its own **risk-aware optimizer**: a two-stage stochastic MILP solved with HiGHS inside IRIS through Embedded Python. It says which open PO lines to cut and which orders to place, under lot expiry, the 21-day ship-life rule and supplier-delay scenarios learned from SCO's delivery history. On held-out supplier delays it is about $340-400k cheaper per 35 days than a reorder-point policy, and ships at least 99.6 % on time.

`git clone` + `./setup.sh` does the whole install: SCO, data, code, KPIs and a first plan.

![FreshOpt dashboard](docs/images/dashboard.png)

**Contents**
- [What it does](#what-it-does)
- [Architecture](#architecture)
- [What is FreshOpt's own work and what SCO provides](#what-is-freshopts-own-work-and-what-sco-provides)
- [Requirements](#requirements)
- [Install](#install-from-a-clean-clone)
- [Verify](#verify)
- [Try it](#try-it)
- [Optimizer](#the-optimizer)
- [IPM package](#ipm-package)
- [Security notes](#security-notes)
- [Limitations](#limitations)
- [Layout](#layout)
- [Bonus Table](#bonus-table)

## What it does

| Task | What FreshOpt builds | SCO features used |
|---|---|---|
| 1. Supplier performance KPI | `SupplierOnTimeDelivery` (delivered by committed date, ±8 h) and `SupplierOnTimeVsRequested`, by supplier | Native `SupplyShipmentCube` (Analytics Cube), Business KPI definitions (`kpi/*.json`, synced through the SCO KPI API) |
| 2. Next-expiring lot API | `GET /api/freshopt/v1/lots/next-expiring?item=PART003`: the in-stock lot of the item that expires next, among lots that expire more than 21 days after the as-of date (default 2026-12-11; `asOf` and `guardDays` are parameters) | SC_Data `ProductInventory`, IRIS REST (`%CSP.REST`) |
| 3. Humidity alerts | `FreshOpt.Weather.Service` polls an Open-Meteo-compatible source every 15 min: a mock container by default, or live Open-Meteo. It stores observed + 48 h forecast humidity, computes the alert level, and opens / escalates / closes **SCO Issues**. KPI `WarehouseHumidityRisk` | Interoperability production (SCO's own), Issue Management (SC_Data `Issue`), Analytics Cube + Business KPI |
| 4. Warehouse dashboard | `/freshopt/`: one screen with expiring inventory, late sales orders, revenue by product, supplier OTD, humidity risk + open issue, component ship-life table and the optimizer's recommended actions | Business KPIs via the SCO KPI API (`/api/SC/scbi/v1/kpi`), FreshOpt REST API |
| Optimizer | Plan: PO-line cuts + timed new orders, stored in `FreshOpt.Plan.*`, evaluated against reorder-point baselines on held-out supplier delays | Embedded Python, SC_Data |

How the dashboard is used, step by step: [docs/demo.md](docs/demo.md).

## Architecture

![Architecture](docs/images/architecture.svg)

Data flow:
1. `setup.sh` fetches the official CrunchCo CSVs (pinned commit) and loads them into SC_Data through SCO's Data API. It then reconciles counts and sums against the CSVs: 174 checks.
2. SCO's cubes and three FreshOpt cubes (backlog, expiry, weather) feed six Business KPIs.
3. The weather Business Service runs inside SCO's production and creates SCO Issues.
4. The optimizer runs in the IRIS process (Embedded Python) on SC_Data and stores plans.
5. The dashboard is a static page served by IRIS. The browser fetches all data with the user's own SCO credentials.

## What is FreshOpt's own work and what SCO provides

| SCO / IRIS provides | FreshOpt adds (this repo) |
|---|---|
| SC_Data model and Data API | Loader with upsert and reconciliation (`src/python/freshopt/loader.py`, `reconcile.py`) |
| Analytics cubes on SC_Data (e.g. `SupplyShipmentCube`) | KPI definitions for Tasks 1, 3 and 4; three extra cubes (`FreshOpt.Cube.*`) |
| Business KPI engine and KPI API | The KPI JSONs (`kpi/`) and their sync |
| Issue Management | Humidity rule: thresholds, forecast onset, hysteresis, severity and urgency; issue lifecycle (`FreshOpt.Weather.*`) |
| Interoperability production | The weather Business Service and its mock source |
| IRIS REST, Embedded Python | REST API (`FreshOpt.API.Dispatch`), lot logic (`FreshOpt.Inventory.Lots`), dashboard |
| - (SCO has no replenishment or lot-allocation optimizer) | **The optimizer**: model, scenario generation from SCO delivery history, executor/simulator, baselines and held-out evaluation (`src/python/freshopt/opt/`, about 750 lines). The only external library is the MILP solver HiGHS (`highspy`), which solves the model FreshOpt builds. |

## Requirements

| | |
|---|---|
| Tested on | macOS 15.1, Apple M3, 16 GB RAM; Docker Desktop (engine 29.10.1) with 8 CPUs and 7.7 GB of memory for the Docker VM |
| Should work, **not tested** | Linux x86_64 or arm64 with Docker Engine (the SCO image is published for linux/amd64 and linux/arm64); Windows only through WSL2, because `setup.sh` is a bash script |
| Software | Docker with compose v2, git, bash, curl, Python ≥ 3.9 on the host |
| Hardware | ≥ 4 GB RAM for Docker (the SCO container uses about 1.3 GB in normal use); about 10 GB of disk (SCO image 6.5 GB) |
| Network | containers.intersystems.com (SCO image), github.com (CE compose + dataset), pypi.org (host packages; `highspy` inside IRIS) |
| Ports | 52773 (web gateway), 1972 (IRIS), 8089 (weather mock) |
| sudo | Not needed anywhere |

The official CE compose file fixes the container name `webgateway` and port 52773. Stop any other SCO CE stack on the same Docker host first.

## Install from a clean clone

```bash
git clone https://github.com/jxliujessie/holiday-rush-supply-chain.git
cd holiday-rush-supply-chain
./setup.sh
```

`setup.sh` is idempotent and prints each step. It:
1. Starts SCO CE `2026.1-1.7.3` from the official [sco-community-setup-example](https://github.com/intersystems-community/sco-community-setup-example) compose, pinned to a commit. Skipped if SCO is already running.
2. Clears the image's forced password change for `SuperUser`. This applies to this local instance only.
3. Fetches the CrunchCo dataset from the official [sc-developer-contest-setup](https://github.com/isc-chlangle/sc-developer-contest-setup) repo, pinned to a commit, into `vendor/`. No dataset files are committed here.
4. Creates a host Python virtual environment (`.venv`, from `requirements-host.txt`).
5. Deploys the ObjectScript classes and creates the web apps `/api/freshopt/v1` and `/freshopt`.
6. Loads SC_Data and reconciles it with the CSVs.
7. Starts the weather mock, adds the Business Service to SCO's production and polls once.
8. Builds the cubes and syncs the KPI definitions.
9. Installs the optimizer's Python side into IRIS (`highspy` + the `freshopt` package) and stores a first plan.

It took 2 min 25 s from a fresh `git clone` on a fresh container (SCO image already pulled; tested 2026-12-13), and about 1.5 minutes on a re-run.

Options:

```bash
./setup.sh --no-start                 # use an SCO instance already running on localhost:52773
WEATHER=live ./setup.sh --no-start    # live Open-Meteo instead of the mock
```

Default local credentials are `SuperUser` / `SYS`. Override them with the environment variables `IRIS_USER` / `IRIS_PASSWORD` (and `SCO_WEB`).

Manual steps: none.

## Verify

```bash
.venv/bin/python -m pytest -q tests     # 49 tests
scripts/check_environment.sh
```

The tests cover:
- data invariants;
- KPI values and the lot API against an independent pandas reference built from the CSVs;
- the humidity rule and issue lifecycle, including concurrent polls (one open issue per location);
- the optimizer: tiny cases with known answers, model vs simulator, and the plan beating both baselines;
- live SCO integration, including the optimizer running inside IRIS.

Then open the dashboard and sign in with `SuperUser` / `SYS`:

```
http://localhost:52773/freshopt/
```

## Try it

A guided walkthrough with expected results is in [docs/demo.md](docs/demo.md). The individual calls:

```bash
# Task 1 - supplier on-time delivery (vs committed and vs requested dates), by supplier
curl -u SuperUser:SYS "http://localhost:52773/api/SC/scbi/v1/kpi/values/SupplierOnTimeDelivery?expandDimension=supplier"
curl -u SuperUser:SYS "http://localhost:52773/api/SC/scbi/v1/kpi/values/SupplierOnTimeVsRequested?expandDimension=supplier"

# Task 2 - next lot to pack: in stock, not expired, expiring more than 21 days after the as-of date
curl -u SuperUser:SYS "http://localhost:52773/api/freshopt/v1/lots/next-expiring?item=PART003"
curl -u SuperUser:SYS "http://localhost:52773/api/freshopt/v1/items/PART003/next-expiring-lot"
curl -u SuperUser:SYS "http://localhost:52773/api/freshopt/v1/lots/next-expiring?item=PART003&asOf=TODAY&guardDays=21"
```

`asOf` defaults to the dataset snapshot (2026-12-11), which the organizers allow to be treated as "today". `TODAY` uses the server date.

```bash
# Task 3 - humidity: status (now, 48 h forecast, onset, peak, level, sensitive stock, open SCO issue); poll now
curl -u SuperUser:SYS "http://localhost:52773/api/freshopt/v1/humidity/status"
curl -u SuperUser:SYS -X POST "http://localhost:52773/api/freshopt/v1/humidity/poll"
# drive the mock: calm | dry | storm-incoming (startsInHours) | storm-now
curl -X POST localhost:8089/scenario -d '{"name":"storm-now"}'
curl -u SuperUser:SYS "http://localhost:52773/api/SC/scdata/v1/issues"
curl -u SuperUser:SYS "http://localhost:52773/api/SC/scbi/v1/kpi/values/WarehouseHumidityRisk"

# Task 4 - dashboard (sign in with an SCO user) and its KPIs
open http://localhost:52773/freshopt/
curl -u SuperUser:SYS "http://localhost:52773/api/SC/scbi/v1/kpi/values/ExpiringInventoryShare?expandDimension=category"
curl -u SuperUser:SYS "http://localhost:52773/api/SC/scbi/v1/kpi/values/LateSalesOrders"
curl -u SuperUser:SYS "http://localhost:52773/api/SC/scbi/v1/kpi/values/RevenueByProduct"
curl -u SuperUser:SYS "http://localhost:52773/api/freshopt/v1/inventory/parts"
```

```bash
# Optimizer - run inside IRIS (Embedded Python) and read the plan; or from the host
curl -u SuperUser:SYS -X POST "http://localhost:52773/api/freshopt/v1/plans/run?scenarios=12&evaluate=100"
curl -u SuperUser:SYS "http://localhost:52773/api/freshopt/v1/plans/latest"
PYTHONPATH=src/python .venv/bin/python -m freshopt.opt plan --publish
.venv/bin/python scripts/run_optimizer_experiments.py --source sco   # regenerates outputs/opt/experiments.md
```

Humidity rule (config `^FreshOpt.Config("humidity",…)`):
- High is ≥ 80 %, critical is ≥ 90 %, over a 48 h horizon.
- There is one open Issue per location (category `Humidity`, trigger `externalEvent`).
- Severity is 2 for high and 3 for critical.
- Urgency is 3 if humidity is high now or reaches the threshold within 12 h, 2 within 24 h, else 1.
- The Issue is closed as `noLongerValid` once both current humidity and the forecast peak are below high − 5 % (hysteresis).

Readings are outdoor humidity at the warehouse coordinates: a proxy for storage risk, not an indoor sensor.

## The optimizer

The full model is in [docs/optimizer.md](docs/optimizer.md): data facts, sets, decision variables, constraints, objective, assumptions, evaluation design and limitations.

- **Why.** CrunchCo is not short of stock overall. Its pipeline holds about 140k units in transit or on open POs, against roughly 40-330 units per component per day and ≤ 50 days of shelf life. Much of it would arrive and become unshippable (less than 21 days of life left) before it is needed, while a few components run short. So the main lever is cutting open PO lines and timing a few new orders, not buying more.
- **Decisions (first stage):**
  - how much to keep on each changeable open PO line;
  - new orders per component, supplier and day, with binary on/off and a 50-500 unit line size.
- **Recourse (per scenario):**
  - daily basket assembly;
  - lot use by expiry cohort, only within the ship-life window;
  - backlog;
  - waste;
  - terminal stock.
- **Risk.** 12 scenarios sample each supplier's own lateness and ETA error from deliveries before 2026-12-01. The objective is (1 − λ)·E[cost] + λ·CVaR₉₀[cost].
- **Cost terms:**
  - purchases;
  - cancellation fee (assumption 10 %);
  - waste;
  - late cost (assumption 2 % of price per day);
  - lost sales;
  - terminal shortfall below SCO's LowerThreshold.
- **Evaluation.** The same simulator executes every policy against 200 scenarios drawn only from deliveries on Dec 1-11, which the optimizer never sees.

Results (from `outputs/opt/experiments.md`; costs over 35 days, USD):

| | Reorder point (time-phased) | **FreshOpt** |
|---|---:|---:|
| Demand follows SCO's demand plan: total cost | 1,201k | **802k** (−400k ± 2k) |
| … on time | 84.6 % | **99.6 %** |
| Demand at the recent order-intake rate: total cost | 1,112k | **775k** (−337k ± 3k) |
| … on time | 99.0 % | **100 %** |

What the experiments show, stated plainly:
- **Supplier-delay scenarios help:** they save about $26-28k compared with planning on median delays.
- **The robust forecast helps:** it keeps the plan on time if demand runs above the plan. This default was chosen after seeing the evaluation; docs/optimizer.md discloses it.
- **The CVaR weight made no measurable difference** on this data.

![Optimizer panel](docs/images/optimizer-panel.png)

## IPM package

`module.xml` (repo root) installs the code part of FreshOpt into SCO's `SC` namespace:
- the classes;
- the REST API and dashboard web apps;
- default config and the TLS config;
- the dashboard page;
- the `freshopt` Python package and `highspy`. These are installed with `--no-deps`, so IRIS's own numpy is used. This needs PyPI access.

IPM does not load the CrunchCo data, cubes, KPIs or the weather service, because they need the dataset and Docker. `./setup.sh --no-start` adds them.

IPM is not preinstalled in SCO CE. The steps below are tested with IPM 0.10.11 on the SCO CE image. In an IRIS terminal:

```bash
docker exec -it sco-ce-setup-sco-1 iris session IRIS     # container name may differ: docker ps
```

```
zn "%SYS"
set r=##class(%Net.HttpRequest).%New(),r.Server="pm.community.intersystems.com",r.SSLConfiguration="ISC.FeatureTracker.SSL.Config",r.Https=1
do r.Get("/packages/zpm/latest/installer"),$system.OBJ.LoadStream(r.HttpResponse.Data,"c")
zpm "enable -map -repos -ns SC"
zn "SC"
zpm "load /path/to/holiday-rush-supply-chain"
```

Without the `enable` step, `load` fails with "User defined document 'freshopt.ZPM' not supported". The path must be readable by the IRIS process. For Docker, copy the clone into the container first:

```bash
docker cp . <container>:/tmp/freshopt
```

Once the package is published to the community registry, install it by name instead:

```
zpm "repo -r -n registry -url https://pm.community.intersystems.com/"
zpm "install freshopt"
```

To verify (returns `{"status":"ok",...}`):

```bash
curl -u SuperUser:SYS http://localhost:52773/api/freshopt/v1/health
```

## Security notes

- `SuperUser` / `SYS` is the CE image's default. `setup.sh` only clears its forced password change on this local instance. Do not expose this setup beyond localhost.
- `/api/freshopt/v1` uses IRIS password authentication. Reading needs an SCO read role.
- Storing or running plans (`POST /plans`, `POST /plans/run`) needs `%All` or one of SCO's write roles (`SC_SC_API_CRUD`, `SC_SC_Developer`, `SC_SC_Sys_Admin`). Otherwise it returns 403.
- The `/freshopt/` page is static. It contains no data and calls the APIs with the credentials the user types into it. The app gets a role that can only read the code database.

## Limitations

- **The optimizer's numbers rest on assumptions** with no data behind them: shelf life of new receipts, cancellation fee, late cost, lost-sale cost, and no capacity limits.
- **Evaluation is open-loop.** There is no daily re-planning in the simulation.
- **Demand is fixed within a scenario.**
- **No PO rescheduling action.** The model can only cut lines or place new orders.

See [docs/optimizer.md §9](docs/optimizer.md#9-limitations-open).

Humidity is outdoor weather at the warehouse location, not an indoor sensor.

The dashboard is an IRIS-served HTML page, not Power BI or Tableau.

## Layout

| Path | Contents |
|---|---|
| `setup.sh` | One-step, idempotent setup |
| `module.xml` | IPM module (code, web apps, Python side) |
| `docker-compose.yml`, `weather-mock/` | Open-Meteo-compatible weather mock (scenarios: calm, dry, storm-incoming, storm-now) |
| `src/cls/FreshOpt/` | ObjectScript: REST API (`API.Dispatch`), lot logic (`Inventory.Lots`), weather ingest and issues (`Weather.*`), cubes (`Cube.*`), plan storage (`Plan.*`), Embedded Python runner (`Opt.Runner`), dashboard serving (`UI.Static`), setup procedures (`Setup`) |
| `src/python/freshopt/` | SCO client, loader, reconciliation, class deploy, KPI sync; `opt/`: optimizer inputs, MILP, simulator, CLI |
| `web/` | Dashboard page (live mode on SCO; Demo Mode when a recorded `snapshot.json` sits next to it) |
| `kpi/` | KPI definitions (JSON) |
| `scripts/` | Environment check, dataset audit, data dictionary, optimizer experiments, README screenshots, Demo Mode build (`build_demo.py`) |
| `tests/` | Data invariants, optimizer tests, Demo Mode checks, live SCO integration tests |
| `docs/` | GitHub Pages site (`docs/demo/`: Demo Mode page + recorded snapshot), optimizer model, demo guide, architecture, data dictionary and audit, SCO platform notes, contest requirements, Open Exchange listing, submission checklist |
| `outputs/` | Aggregate audit results, optimizer experiment results (row-level outputs are regenerated, not committed) |

## AI assistance

AI tools were used to assist in the development of FreshOpt. All reported results are based on actual runs on the SCO instance described in this repository.

## License

MIT, see [LICENSE](LICENSE). The CrunchCo dataset and the SCO image are not part of this repository. They are fetched from their official sources under their own terms.

## Bonus Table

"+" in *Added* marks a claimed bonus. Bonuses not marked are not claimed.

| Bonus Title | Proof | Added |
|---|---|---|
| Build Your Own Dataset | Not done: FreshOpt uses the official CrunchCo dataset only. | |
| Business Intelligence Visualization | Not done: the dashboard is an IRIS-served page, not Power BI or Tableau. | |
| Embedded Python | [`FreshOpt.Opt.Runner`](src/cls/FreshOpt/Opt/Runner.cls) (`[Language = python]`) runs the HiGHS optimizer inside IRIS on SC_Data (`iris.sql`) and stores the plan. Try: `POST /api/freshopt/v1/plans/run`, or the dashboard's *Re-run optimizer* button. | + |
| Docker Container Usage | [`setup.sh`](setup.sh) starts SCO CE from the official compose and the weather mock from [`docker-compose.yml`](docker-compose.yml), then loads data and deploys. Commands under [Install](#install-from-a-clean-clone) and [Try it](#try-it). | + |
| IPM Package Deployment | [`module.xml`](module.xml); install and verify steps under [IPM package](#ipm-package). `zpm "load"` tested with IPM 0.10.11. Not yet published to the community registry. | |
| Online Demo | Not done. | |
| Implement an InterSystems Community Idea | Not done. | |
| Find a Bug in Supply Chain Orchestrator | Not done. | |
| Complete the Survey | Not yet. | |
| First Article on Developer Community | Not yet. | |
| Second Article on Developer Community | Not yet. | |
| Video | Not yet. | |
