# Submission checklist: InterSystems Holiday Rush Supply Chain contest

Sources:
- Contest announcement: https://community.intersystems.com/post/intersystems-programming-contest-holiday-rush-supply-chain
- Technology bonuses: https://community.intersystems.com/post/technology-bonuses-intersystems-programming-contest-holiday-rush-supply-chain
- Open Exchange docs: https://docs.openexchange.intersystems.com/

Deadlines (11:59 PM ET):
- **Dec 20, 2026:** last code change, including code for bonus claims.
- **Dec 21-27:** voting. Only non-code bonuses (article, video, survey) may still be added.

## Mandatory requirements

| Requirement | Status | Evidence |
|---|---|---|
| Fully functional | ✅ tested | Fresh `git clone` + fresh container, 2026-12-13: `setup.sh` green in 2:25, 42/42 tests, smoke test of every documented call green, dashboard signed in and rendered by headless Chrome |
| Original, not a wrapper or import of an existing library | ✅ | README "What is FreshOpt's own work and what SCO provides". The only external solver library (HiGHS) solves FreshOpt's own model. Nothing copied from other contestants. |
| SCO CE image `intersystems/supplychainorchestrator-community:2026.1-1.7.3` | ✅ | `setup.sh` (`SCO_IMAGE=containers.intersystems.com/intersystems/supplychainorchestrator-community:2026.1-1.7.3`) via the official CE compose |
| Four tasks | ✅ | Task 1: KPIs `SupplierOnTimeDelivery` / `SupplierOnTimeVsRequested` on `SupplyShipmentCube`. Task 2: `/lots/next-expiring` with the 21-day guard. Task 3: Business Service + `WarehouseHumidityRisk` KPI + SCO Issues. Task 4: `/freshopt/` |
| Reference date 2026-12-11 | ✅ | Default `asOf` of every API, KPI and the optimizer |
| Open source on GitHub | ✅ | MIT `LICENSE`. Public at https://github.com/jxliujessie/holiday-rush-supply-chain since 2026-12-16; GitHub detects the MIT license |
| Published on Open Exchange | ⏳ **you** | Draft fields in `docs/open_exchange_listing.md` |
| English README with TL;DR, step-by-step install, how it works or video | ✅ | README: TL;DR, install, verify, try it, architecture, demo guide (`docs/demo.md`) |
| Same README (TL;DR) on GitHub and Open Exchange | ⏳ **you** | Populate the OEx full description from GitHub. Re-sync after README edits. |
| Bonus Table in README (Bonus Title / Proof / Added) | ✅ | 12 official rows in the official order. Claimed: Embedded Python, Docker Container Usage |
| Clean clone in a fresh container; dataset fetched by the setup script; no dataset or row-level CSVs committed | ✅ | Dataset pinned to `sc-developer-contest-setup@90f15b9`. Row-level outputs are git-ignored; the 8 committed CSVs in `outputs/eda/` are aggregates (column profiles, weekly totals, per-supplier OTD, key and leakage checks; ≤ 170 rows each). History audited (see below). |
| Platform requirements and sudo steps documented | ✅ | README "Requirements" (tested: macOS 15.1 / Apple M3 / Docker Desktop; Linux and WSL2 not tested). No sudo. |
| At most 3 submissions per developer | n/a | One app |

## Repository audit (2026-12-13)

- **Commit author and committer:** `Jiaxin LIU <151713823+jxliujessie@users.noreply.github.com>` from 2026-12-16; the five earlier commits carry the name `Jessie Liu` with the same noreply address (public history not rewritten) (GitHub noreply, from the public user id). The earlier commit carrying the machine hostname was amended, and its unreachable objects were pruned.
- **Tracked files:**
  - no local paths, hostnames, personal emails, tokens or keys;
  - the only credential is the documented CE default `SuperUser` / `SYS`, for the local instance only.
- **Not committed:**
  - dataset CSVs (`vendor/`);
  - row-level re-exports (`outputs/eda/*enriched*`, `inventory_lots.csv`, `po_line_reconciliation.csv`, `task2_reference_next_expiring_lot.csv`);
  - per-PO-line plan outputs;
  - the dumped InterSystems OpenAPI spec;
  - load reports.

## Test results (fresh git clone, fresh SCO container, 2026-12-13)

| Check | Result |
|---|---|
| `./setup.sh` from `git clone` | exit 0, 2 min 25 s; 174 reconciliation checks, 0 mismatches; 9 cubes built; 6 KPIs created; first plan stored |
| `pytest -q tests` | 42 passed |
| Smoke test of every documented call | All pass: 6 KPIs, health, lot API (3 forms + 404), inventory/parts, 401 without login, humidity storm → issue open → dry → closed `noLongerValid`, `plans/run` (12 scenarios + 100-scenario evaluation, Optimal, 8-17 s), `plans/latest`, 404 / 400 cases, dashboard page |
| Dashboard in a browser | Headless Chrome signs in through the page and renders every panel (screenshots in `docs/images/`) |
| IPM | IPM 0.10.11 installed from the community registry; `zpm "enable -map -repos -ns SC"`; `zpm "load"` of the clone: all phases SUCCESS; health ok; 42 tests still pass |
| Bug found and fixed | Concurrent polls could open duplicate Humidity issues. Now serialised; regression test added. |
| Fixes 2026-12-16 (user's instance, not a fresh clone) | A manual poll (`POST /humidity/poll`, dashboard *Poll weather*) now refreshes the `FreshOptWeather` cube, so the humidity KPI updates at once; cube builds serialised. `/health` reported version 0.1.0, now 0.4.0 = `module.xml`. Two regression tests added (both failed before the fix); `pytest -q tests`: 44 passed. |
| Demo Mode 2026-12-16 | Dashboard entry screen: *Explore the demo* (GitHub Pages, `docs/demo/`, read-only replay of API responses recorded from the local install by `scripts/build_demo.py`, no credentials) or *Connect to SCO* (sign-in, unchanged live mode). Verified: demo renders the recorded values and the recorded storm state; on SCO only sign-in is offered and live mode works; Snapshot holds aggregates and FreshOpt results only: raw dataset identifiers the page does not show (lot, PO, PO-line ids, open PO quantities) are removed by `build_demo.py` and checked by a test. `pytest -q tests`: 49 passed. GitHub Pages must be enabled (Settings → Pages → main, `/docs`). |

## Manual steps (yours)

1. ~~Create the GitHub repo~~ done (private).
2. ~~Push~~ done 2026-12-16:
   ```bash
   git remote add origin https://github.com/jxliujessie/holiday-rush-supply-chain.git
   ```
   ```bash
   git push -u origin main
   ```
3. ~~Make the repo public~~ done 2026-12-16.
4. **Open Exchange:** New Application with the fields from `docs/open_exchange_listing.md`. Tick **Publish in Package manager**. Send for approval.
5. After approval:
   - check https://pm.community.intersystems.com/packages/freshopt;
   - test `zpm "install freshopt"` in a fresh SCO container (README "IPM package");
   - then mark *IPM Package Deployment* "+" in the Bonus Table, commit and push before Dec 20.
6. **Apply to the contest** at https://openexchange.intersystems.com/contest/50 ("Apply"), or from the app's Contest tab.
7. **Non-code bonuses (until Dec 27):**
   - video ≤ 5 min of the working app (script: `docs/demo.md`);
   - first and second Developer Community articles about SCO;
   - survey (https://forms.cloud.microsoft/r/AGuRKF5Jpn).

   Add each to the Bonus Table with its link, then re-sync the OEx description.
8. **Cash prizes** need proof of identity (contest terms).

## Not claimed, with reasons

- **Build Your Own Dataset:** none built.
- **BI Visualization:** organizers accept only Power BI or Tableau.
- **Online Demo:** no hosted instance.
- **Community Idea:** none implemented.
- **SCO bug:** none filed.

Each needs new work before Dec 20 (code) or Dec 27 (non-code).
