# Contest requirements - InterSystems Programming Contest: Holiday Rush Supply Chain

> Phase 0 snapshot (2026-12-09), kept for the record: the "FreshOpt intent" column is the plan at that time.
> Current status and evidence: [submission_checklist.md](submission_checklist.md) and the README Bonus Table.
> Re-checked 2026-12-13: requirements unchanged; the image is `intersystems/supplychainorchestrator-community:2026.1-1.7.3`; the Bonus Table template lists the 12 bonuses (bug bonus = one row).

Sources read on 2026-12-09:
- Announcement: https://community.intersystems.com/post/intersystems-programming-contest-holiday-rush-supply-chain (incl. organizer comments up to Dec 4)
- Technology bonuses: https://community.intersystems.com/post/technology-bonuses-intersystems-programming-contest-holiday-rush-supply-chain (Dec 4)
- Starter repo: https://github.com/isc-chlangle/sc-developer-contest-setup @ `90f15b9` (`CONTEST_DESCRIPTION.md`, `README.md`, `setup.sh`)
- Contest page: https://openexchange.intersystems.com/contest/50 (not read; JS-rendered)

Wording below is paraphrased unless quoted.

## Timeline (all 11:59 PM ET)

| Date | Event |
|---|---|
| Dec 7, 2026 | Contest starts |
| **Dec 20, 2026** | **Last day for code changes** (and code-based bonus claims) |
| Dec 21-27, 2026 | Voting. No code updates; non-code bonuses (article, video) can still be added. Afterwards only blocking-issue fixes, no new functionality. |

Today is Dec 9 → **11 days of build time.**

## Scenario

Sam manages CrunchCo Distribution's single regional warehouse (Harrisburg, PA), buys
confectionery components, packs gift baskets, ships to stores. Pain points: late suppliers,
expiring stock, humidity damage. Judges' key question: *"would Sam use this on a Monday
morning in December?"*

Data: snapshot Friday **2026-12-11**, covering 2026-11-20 to 2027-01-31; up to Dec 11 is
history, afterwards open orders and forecast. Organizer comment: Dec 11 may be treated as
"today" for expiry and lateness.

## The four tasks

| # | Task | SCO features named | What to build |
|---|---|---|---|
| 1 | Supplier Performance KPI | Analytics Cube, Business KPI | On-time delivery KPI by supplier from purchase orders and supply shipments |
| 2 | Next-Expiring Lot API | SCO inventory data, IRIS REST API | API: item in → in-stock lot that expires next, skipping expired lots and lots expiring within the next 3 weeks |
| 3 | Humidity Alerts | Data Integration, Business KPI, Issue Management | Ingest humidity for the warehouse location from a weather source; create an issue when humidity is high |
| 4 | Warehouse Dashboard | Analytics Cube, Business KPI, Dashboard | One screen of the KPIs Sam cares about (e.g. % expiring inventory, # late sales orders, revenue by product) plus the above |

Open interpretation questions (unanswered on the contest page as of Dec 9):
- Task 2: is a lot expiring *exactly* 21 days out too soon? Reference to "today" or to ship date? → we use `expirationDate > today + 21d`, configurable.
- Task 3: may weather enter via an Interoperability business service before Data Integration? Organizer: source must be external to IRIS; a spoofing/mock container is fine.

## Mandatory rules

- Fully functional; open source on GitHub/GitLab; published on Open Exchange.
- Must use image `intersystems/supplychainorchestrator-community:2026.1-1.7.3`.
- Not a wrapper around an existing library in another language; not a copy of an existing app.
- Max 3 entries per developer/team; teams of 2-5 must link members' DC profiles.
- README in English with step-by-step install/run that works as written; TL;DR at the top, identical on GitHub and Open Exchange.
- Documentation must include a video demo **or** a description of how the app works.
- Bonus claims only via the **Bonus Table** in the README (columns Bonus Title / Proof / Added, "+" marks a claim).
- Organizer comments: must run from a clean clone in a fresh container; fetch the dataset in the setup script (keep CSVs out of the repo); document manual steps and platform requirements; mark sudo steps.
- Cash prizes require identity proof.

## Prizes

Experts: $4,000 / 3,000 / 1,500 / 500 / 300 / 6th-10th $100. Community: $600 / 400 / 100.
Freshmen (≤5 prior contests, never top-3): $600 / 400 / 100.

## Technology bonuses (max 29 points)

| Bonus | Pts | Requirement (paraphrased) | FreshOpt intent |
|---|---:|---|---|
| Build your own dataset | 3 | Own dataset used as input (e.g. other delivery records / lots) | Yes - stress scenario dataset generated from the audit (phase 3) |
| BI visualization | 3 | External BI tool on SCO data; moderator: **only Power BI or Tableau** qualify | Maybe - needs a licence/desktop app; decide later |
| Embedded Python | 3 | Use Embedded Python in IRIS for an SCO task | Yes - optimizer + lead-time stats |
| Docker | 2 | Docker config + commands to launch with SCO and try a warehouse task | Yes |
| IPM package | 2 | Publish IPM package; install command + how to verify in README | Yes |
| Online demo | 2 | Hosted working demo, URL + creds in README (20 Developer Cloud credits on request) | Maybe |
| Community idea | 4 | Implement an Ideas Portal item marked "Community Opportunity", link it | To investigate |
| Find SCO bug | 2+1 | Reproducible bug in the SCO bug-reports repo | Candidate: see `data_audit.md` §7 (to verify before filing) |
| Survey | 1 | Complete contest survey | User action |
| 1st article | 2 | New DC article about SCO / Workbench | User action |
| 2nd article | 1 | Second article or translation | User action |
| Video | 3 | ≤5 min demo of Sam's Monday morning with the working app | User action (phase 4) |

The starter repo's `CONTEST_DESCRIPTION.md` lists only 4 bonuses (dataset, survey, video,
article); the Dec 4 post supersedes it and is called the official reference by organizers.
