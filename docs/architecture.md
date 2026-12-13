# FreshOpt architecture (Phase 0 design)

Status: design only. Nothing below except the SCO platform facts has been implemented yet.
Platform facts are tagged **[verified]** (inspected on the running 2026.1-1.7.3 container),
**[docs]** (SCO 2026.1 documentation), or **[workbench]** (read from the SCO Workbench
source, commit 2e003fb). Anything untagged is our design.

## 1. Goal

One screen that answers Sam's Monday-morning questions, backed by native SCO objects,
plus a differentiator: a **multi-period, risk-aware replenishment and allocation engine**
(MILP, HiGHS) that decides what to pack, what to reorder and which lots to use first,
given supplier lateness risk and lot expiry.

## 2. Native SCO surfaces we will use

| Concern | SCO surface | Evidence |
|---|---|---|
| Data store | `SC_Data.*` persistent classes in namespace `SC` (33 tables, all empty at install) | [verified] `INFORMATION_SCHEMA` dump, `outputs/eda/sco_sc_data_schema.psv` |
| Data API | `/api/SC/scdata/v1` → `datamodelAPI.disp`: CRUD per object (`/salesorders`, `/issues`, ...), `backend-version` | [verified] `Security.Applications`; [docs] `SCAPI_data` |
| Data model API | `/api/SC/scmodel/v1` → `scmodelAPI.disp`: `objects`, `objects/{name}`, custom attributes | [verified]; [docs] `SCAPI_datamodel` |
| Analytics / KPI API | `/api/SC/scbi/v1` → `scbiAPI.disp`: `kpi/definitions`, `kpi/values/{name}`, `kpi/listings/{name}`, `kpiissues`, `runissueanalysis/{id}`, `closeissue/{id}` | [verified] web app; [docs] `SCAPI_kpi`, `SCAPI_issue`; [workbench] `kpi-rest-client.ts`, `scbi-issue-client.ts` |
| Other SCO APIs | `/api/SC/scai/v1` (AI), `/api/SC/scsam/v1` (scenario analysis), `/api/SC/sccs/v1` (cloud services) | [verified] web apps registered |
| Cubes | Shipped: SupplyShipmentCube, SalesOrderCube, SalesOrderLineCube, SalesShipmentCube, ProductInventoryCube, ConsolidatedInventoryCube, PredictedInventoryCube, IssueCube | [verified] `^DeepSee.Cubes` |
| Supplier lateness measure | SupplyShipmentCube already has `actualVsCommittedDelivery` = hours late of `actualTimeOfArrival` vs `committedTimeOfArrival` (`CubeUtil.getHoursLateWithDefaultActual`) | [verified] cube XData |
| Business KPI | JSON `KpiDefinition` (`type: DeepSee`, `baseObject`, `deepseeKpiSpec{cube, kpiMeasure, valueType, kpiConditions, baseConditions, kpiDimensions}`, two thresholds, `issueKpi`) | [docs] `SCAPI_kpi`, `SCINTRO_kpiconfig` |
| Issues | `SC_Data.Issue` (severity, urgency, issueCategory, impactedObjectType/Id, triggerType, processName, status ...); created by POST `/scdata/v1/issues` or by issue-enabled KPIs | [verified] columns; [docs] `SCAPI_issue` |
| Integration runtime | Interoperability production `SC.Core.BP.SCDefaultProduction` is running in `SC` | [verified] |
| Data Integration (file/JDBC → SC_Data) | Workbench generates Request + DTL + BPL + (file) Business Service classes under `SC.Workbench.Integration*` and deploys them into the production | [workbench] `backend/src/integration/integration-generator.ts` |
| Dashboards | IRIS BI (DeepSee) dashboards / User Portal; Workbench also renders its own dashboards from cubes and KPI values | [docs] BI pages (titles only); [workbench] `backend/src/dashboard/*` |
| Web | Web Gateway container publishes 52773 → IRIS; superserver 1972 | [verified] compose file |

The docs list PurchaseOrder/PurchaseOrderLine cubes, but **no PurchaseOrder cube is
compiled in this image** [verified]. Task 1 therefore uses SupplyShipmentCube (shipment
grain) or a custom cube we add.

## 3. Component view

```
                    ┌─────────────────────── IRIS / SCO (namespace SC) ───────────────────────┐
 CrunchCo CSVs ──►  │ Loader (DTL/BPL or Data API)  ──►  SC_Data.*  ──► cubes ──► Business KPIs │
 (from release      │                                        │             │          │       │
  artifact)         │ Weather BS (HTTP) ─► Humidity obs ─────┤             │          ▼       │
 Weather feed ────► │   (custom SC_Data ext or own table)    │             │   issue-enabled  │
 (mock or real)     │                                        ▼             │    KPI → Issue   │
                    │  FreshOpt REST (%CSP.REST)   /api/freshopt/...       │                  │
                    │   - GET lots/next-expiring?item=PART003  (Task 2)    │                  │
                    │   - GET plan/latest, POST plan/run                   │                  │
                    │   - Embedded Python → optimizer (HiGHS) ─────────────┘                  │
                    │  Results tables FreshOpt.Plan.*  ──► PlanCube ──► KPIs/dashboard        │
                    └──────────────────────────────────────────────────────────────────────────┘
                                         ▲
                              IRIS BI dashboard (Task 4) / SCO Workbench
```

## 4. Mapping the four tasks

| Task | Data | Build |
|---|---|---|
| 1 Supplier OTD KPI | SupplyShipment (+ lines → PO) | KPI `SupplierOnTimeDelivery` on SupplyShipmentCube, `valueType: percentage`, condition = delivered and `actualVsCommittedDelivery <= 0`, dimension = supplier. Phase 1 must confirm the cube's bucket members for that measure. Fallback: custom `FreshOpt.Cube.SupplierDelivery` with an explicit `OnTime` dimension. |
| 2 Next-expiring lot API | ProductInventory | `%CSP.REST` endpoint; FEFO among lots with `quantity > 0` and `expirationDate > today + 21 days`; `today` configurable (default snapshot 2026-12-11). Reference logic + tests already in `scripts/audit_dataset.py` / `tests/`. |
| 3 Humidity alerts | Location coordinates of LOC-WARE-001 (40.264, -76.795) | **Built.** `FreshOpt.Weather.Service` (Ens.BusinessService, item "FreshOpt Weather Feed" in `SC.Core.BP.SCDefaultProduction`, every 900 s) → `Feed.Poll` (Open-Meteo `/v1/forecast` API; mock container by default, live with `WEATHER=live`) → `FreshOpt.Weather.Reading` (observed + hourly forecast) → `Alerts.Evaluate` creates/updates/closes one `SC.Data.Issue` per location. Cube `FreshOptWeather`, KPI `WarehouseHumidityRisk`. REST `/humidity/status`, `/humidity/poll`. |
| 4 Dashboard | All above + optimizer output | **Built (v1).** `/freshopt/` page (served by `FreshOpt.UI.Static` from `web/dashboard.html`), data only through authenticated APIs: SCO KPI API (SupplierOnTimeDelivery, SupplierOnTimeVsRequested, LateSalesOrders on cube `FreshOptBacklog`, ExpiringInventoryShare on cube `FreshOptExpiry`, RevenueByProduct on SalesOrderLineCube, WarehouseHumidityRisk) + `/api/freshopt/v1/inventory/parts`, `/humidity/status`. Recommended actions panel shows the latest optimizer run (`/plans/latest`) and can re-run it in IRIS. |

## 5. Optimizer (differentiator) - Phase 0 outline; as built: see docs/optimizer.md

Decision horizon: daily or weekly buckets from 2026-12-12 to 2027-01-31.

- Sets: components *i* (16), baskets *p* (8), lots *l* (on hand + expected receipts), periods *t*.
- Decisions: baskets assembled *x[p,t]*, lot consumption *u[l,t]*, order shortfall *s[p,t]*,
  new purchase quantities *q[i,t]* (optional), scrap *w[l]*.
- Constraints: BOM coupling Σ u[l∈i,t] = Σ_p BOM[p,i]·x[p,t]; lot usable only while
  `expiry - t > 21 d` for outbound; inventory balance; open sales-order commitments.
- Risk: supplier receipt dates are uncertain (empirical lateness distribution from
  supply shipments, 59.6 % on-time vs committed). Plan with a scenario set
  (sampled delays) and a CVaR term on shortfall, or a chance-constraint via a
  delay quantile per supplier. Expiry waste carries a cost (unit value from PO line value / qty).
- Solver: HiGHS via `highspy` (v1.16.1 installed in `.venv`).
- Runtime placement: Python package callable from IRIS Embedded Python, also runnable standalone.

**Data limitations that shape the model** (see `data_audit.md` §6): no shelf life, lot
receipt date, lead time, or unit cost in the master data; inventory is not reconcilable with
flows; demand plan disagrees with order intake. The model must treat on-hand lots as
ground truth and parameters it cannot read as explicit, documented assumptions.

## 6. Proposed repository layout

```
freshopt/
├── README.md                    TL;DR, install, run, bonus table
├── docker-compose.yml           SCO CE 2026.1-1.7.3 + webgateway + (mock weather)  [phase 1]
├── iris.script / module.xml     IPM package: classes + web app + data load        [phase 1]
├── src/
│   ├── cls/FreshOpt/            ObjectScript: REST, BS/BP, cubes, KPI loaders      [phase 1+]
│   └── python/freshopt/         optimizer (HiGHS), data access, scenarios          [phase 2]
├── kpi/                         KPI JSON definitions (version-controlled)          [phase 1]
├── dashboards/                  exported BI dashboards                              [phase 1]
├── weather-mock/                tiny HTTP container serving humidity readings      [phase 1]
├── scripts/                     check_environment.sh, audit_dataset.py, build_data_dictionary.py
├── tests/                       pytest (data invariants, FEFO, optimizer)
├── docs/                        requirements, dictionary, audit, architecture, plan
├── outputs/eda/                 reproducible audit outputs
└── vendor/                      (gitignored) clone of the starter repo for the dataset
```

Organizer guidance (contest page comments) asks entries to run from a clean clone, fetch
the dataset in the setup script rather than committing CSVs, and to mark any sudo step.
