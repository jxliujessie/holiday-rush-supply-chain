# FreshOpt development plan

Code freeze: **Sun Dec 20, 2026, 11:59 PM ET**. Today: Wed Dec 9. Buffer of one day kept
before the freeze for clean-clone verification.

## Reproducible installation plan (target for the final README)

Requirements: Docker Desktop (or Docker Engine + compose v2), git, ~8 GB free disk
(SCO CE image is 6.5 GB unpacked), ports 52773, 1972, 3000 free. No sudo needed on macOS.

```bash
git clone <freshopt repo> && cd freshopt
./setup.sh            # phase 1: starts SCO CE 2026.1-1.7.3, fetches the CrunchCo CSVs from the
                      # starter repo release/commit (not committed here), installs the IPM package,
                      # loads SC_Data, compiles cubes, loads KPI JSON, starts the weather mock
scripts/check_environment.sh   # all PASS expected
python -m pytest -q tests
```

Phase 1 (implemented): `./setup.sh` (or `./setup.sh --no-start` against a running SCO) does steps 1-7:
start SCO CE if needed, clear the forced password change, fetch the dataset at the pinned commit,
create the venv, deploy classes + web app, load and reconcile SC_Data, build cubes, sync KPIs.

Audit only (Phase 0):

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-host.txt
git clone https://github.com/isc-chlangle/sc-developer-contest-setup vendor/sc-developer-contest-setup
(cd vendor/sc-developer-contest-setup && git checkout 90f15b9)
.venv/bin/python -I scripts/audit_dataset.py --dataset vendor/sc-developer-contest-setup/dataset --out outputs/eda
.venv/bin/python -I scripts/build_data_dictionary.py
.venv/bin/python -m pytest -q tests
scripts/check_environment.sh
```

## Phases

| Phase | Dates | Deliverables | Exit criteria |
|---|---|---|---|
| 0 Audit | Dec 9 | docs/*, audit + env scripts, EDA, tests | ✅ done |
| 1 Platform + Tasks 1-2 | Dec 9 (done except: own compose file → reuses official CE setup; IPM packaging moved to phase 4) | Resolve U1; own `docker-compose.yml`; IPM module skeleton; CSV loader into `SC_Data` (incl. derived `SupplyShipment.purchaseOrder`, `lotNumber := id`); row-count reconciliation test (SC_Data counts = CSV counts); Task 1 KPI JSON on SupplyShipmentCube (+ custom cube only if needed); Task 2 `%CSP.REST` endpoint + tests against the reference FEFO | KPI values per supplier match `outputs/eda/supplier_otd.csv`; API matches `task2_reference_next_expiring_lot.csv` for all 16 parts |
| 2 Tasks 3-4 | Dec 9 ✅ done (dashboard is an IRIS-served HTML page on SCO KPI/REST, not Power BI/Tableau: no BI-tool bonus) | Weather mock container + Business Service; humidity readings stored; issue creation (KPI-driven or Data API); BI dashboard v1 (expiring %, late SOs, revenue by product, supplier OTD, humidity issues) | Issue appears in `SC_Data.Issue` when mock RH > threshold; dashboard loads from clean setup |
| 3 Optimizer | Dec 11 ✅ done (results + limitations in docs/optimizer.md; own stress dataset not built; no Dec-4 re-cut, data has no mass balance) | `src/python/freshopt`: deterministic MILP (HiGHS) for assembly, lot allocation (FEFO-with-guard as constraint), reorder; supplier-delay scenarios from empirical lateness; CVaR/quantile risk term; results written to `FreshOpt.Plan.*` and surfaced on dashboard; Embedded Python entry point; own stress dataset (bonus) | Solves full horizon < 30 s; beats FEFO+reorder-point baseline on expiry waste and fill rate in a backtest that re-cuts at Dec 4 |
| 4 Hardening | Dec 11 (clean install tested in a fresh SCO container; IPM 0.10.11 `zpm "load"` verified on a stripped test instance; registry publish and Open Exchange listing pending, user actions) | README (TL;DR, install, Bonus Table), clean-clone test in a fresh Docker context, IPM publish, Open Exchange listing | Clean clone → working app following README verbatim |
| 4b Submission prep | Dec 13 ✅ fresh git clone + fresh container: setup 2:25, 42/42 tests, 23-check smoke test of every documented call, IPM load; issue-creation race found and fixed; MIT license; README/OEx/checklist (docs/submission_checklist.md) | | |
| 5 Non-code | Dec 20-27 | Video ≤5 min, DC article(s), survey | Bonus table updated |

## Engineering rules

- No optimizer work until Phase 1 shows loaded `SC_Data` counts equal CSV counts (data model verified in IRIS, not only in pandas).
- Every KPI/API has a test that compares against the pandas reference in `outputs/eda`.
- Parameters the data lacks (shelf life, costs, lead time) live in one config file with source/assumption notes and appear in the UI.
- HiGHS (`highspy`) is the default solver; no commercial solvers.
- No code copied from other contestants; Workbench-generated classes, if used, are disclosed as generated.

## Risks

| Risk | Mitigation |
|---|---|
| REST auth/IPM/KPI JSON behave differently than docs | Round-trip each API early in Phase 1; keep a direct-SQL fallback |
| Dashboard tooling learning curve | Start with Workbench/BI Analyzer; export definitions to repo |
| Optimizer over-engineering vs 11-day window | Ship deterministic model first (Phase 3 day 1), add risk layer only after it works end to end |
| Data inconsistencies (no mass balance) undermine "savings" claims | Report relative improvements on the given snapshot only; state assumptions |
