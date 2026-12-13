# SCO platform notes (verified on 2026.1-1.7.3, 2026-12-09)

Behaviour observed on the running Community Edition container while building Phase 1.
Each item was reproduced with curl or a test; nothing here is taken only from documentation.

## Data API (`/api/SC/scdata/v1`)

| Behaviour | Evidence / consequence |
|---|---|
| `POST /{collection}` creates; `uid` is the external key | Loader create path |
| `PUT /{collection}/{uid}` ("Sync") is a **full replace**, 404 if missing. On PurchaseOrder, SalesOrder, SupplyShipment, SalesShipment it fails with `lineItems is required for PUT` | Loader uses PATCH for these four |
| `PATCH /{collection}/{uid}` ("Update") is partial and keeps `lineItems`, 404 if missing | `test_reload_of_header_objects_is_idempotent_and_keeps_lines` |
| Timestamps must be ISO 8601 with `T`; `"2026-12-10 09:00:00"` → 400 "bad JSON body". Naive values are stored and returned as UTC (`...Z`) with wall-clock preserved | Loader converts; reconciliation checks min/max of every timestamp |
| Numbers must be JSON numbers; `"950.0"` (string) → 400 | Loader converts by live attribute type |
| **No foreign-key validation** (`productId: "NOPE"` accepted) | Loader refuses datasets that fail the PK/FK audit |
| `DemandPlan.DailyDemand` is computed by SCO (`quantity / timeFrameDays`) | Not loaded; read-only |
| Line objects are exposed nested under their header as `lineItems` | Useful for API consumers |
| `/bulkupload` exists (multipart, `targetObject`, `uploadType`, `priority`, `mapping`) but enum values are undocumented in the spec | Not used |

## Data model API (`/api/SC/scmodel/v1`)

`GET objects/{Name}` returns attribute names and types (`String`, `Numeric`, `Integer`, `DateTime`, `Boolean`). The loader uses it as the source of truth for type conversion and to reject unmapped attributes.

## KPI API (`/api/SC/scbi/v1/kpi`)

- `POST definitions`, `GET/PUT definitions/{name}` (GET → 404 "No Kpi with given name"), `GET values/{name}[?expandDimension=dim]`.
- `values` returns `{"label","value","details":{"rawValue","baseValue"}}`; for `percentage` KPIs `value` is an integer percent that appears **rounded up** (165/292 = 56.5 → 57; 153/267 = 57.30 → 58). Tests compare `rawValue/baseValue`.
- Threshold polarity (as interpreted by SCO Workbench): `warningThreshold < watchingThreshold` ⇒ higher is better.
- `kpiConditions` are ANDed MDX filters; an OR is written as a set `{member1, member2}` in one condition.

## Cubes

- 8 cubes compiled; **no PurchaseOrder cube** although the docs list one.
- SupplyShipmentCube `actualVsCommittedDelivery` / `actualVsRequestedDelivery`: `getHoursLateWithDefaultActual(target, actual)` bucketed `(,-8):Early; [-8,8]:OnTime; (8,):Late` (hours). In-transit shipments get a default actual (presumably the current time) - filter on `[actualTimeOfArrival].[H1].[value].&[Delivered]`.
- Cubes are not built automatically after a data load; `FreshOpt.Setup_BuildCubes()` builds them.

## Platform / security

- Fresh image: SuperUser, _SYSTEM, Admin have `ChangePassword=1` → REST 401 until cleared/changed. `setup.sh` clears it for SuperUser only (local dev).
- SQL over REST: `POST /api/atelier/v1/SC/action/query {"query","parameters"}`; classes deploy via Atelier `PUT doc/{Name}.cls` + `POST action/compile`.
- In SQL procedures, an empty string argument `''` arrives as `$char(0)`.
- The container clock is real time (2026-12-09), *before* the dataset snapshot (2026-12-11): anything that defaults to "now" must be pinned to the snapshot for the demo.

## Phase 2 findings

- `SC.Data.Issue.resolutionType` VALUELIST is `,manual,bpl,noLongerValid` (camel case); the property description and docs say `nolongervalid`, which fails validation (ERROR #7205).
- IRIS SQL `GROUP BY` on a string column returns the collated (uppercase) value (`CANDY`); use `%EXACT()` to keep the stored case.
- ObjectScript: `null` is valid only inside a JSON literal; use `obj.%Set(key, "", "null")`.
- The shipped `SalesOrderCube` lateness levels need a shipment: unshipped orders land in `Unknown`, so "late open orders" needs its own cube (`FreshOptBacklog`).
- The shipped `ProductInventoryCube.expirationStatus` uses a 7-day window against the server clock; FreshOpt's `FreshOptExpiry` uses the Task 2 rule (21 days after the as-of date).
- An unauthenticated web app runs as UnknownUser (no roles on this image), so even static content served by a class needs `%DB_SC:R` via the app's role (`FreshOpt_UI`).
- REST 401 responses carry no `WWW-Authenticate` header, so browsers never prompt: the dashboard has its own sign-in form and sends Basic auth with `fetch`.
- Containers reach each other through SCO's compose network; setup attaches the weather mock as `freshopt-weather` (portable, unlike `host.docker.internal`).

## Candidate SCO bug reports (bonus: up to 3 points) - verify once more before filing

1. **PATCH `/scdata/v1/demandplans/{uid}` always fails** with `<CANNOT SET THIS PROPERTY>%JSONImportInternal+190^SC.Data.DemandPlan.1`, even with body `{"quantity":60}`; PUT with the same data succeeds. Repro: create any DemandPlan, PATCH one field.
2. **OpenAPI spec of the Data API disagrees with the implementation**: spec says `Location.locationName`, `SalesShipment.customerID`, `DemandPlan.unitOfMeasure`; the API stores and returns `name`, `customerId`, `quantityUom`/`timeFrameDays` (spec from `GET /api/mgmnt/v2/SC/datamodelAPI`).
3. `Issue.resolutionType` documentation says `nolongervalid`; the model only accepts `noLongerValid` (see above).
4. (Weaker) Percentage KPI `value` rounds up instead of to nearest; docs list a PurchaseOrder cube that is not in the image.

## Phase 3 findings (Embedded Python)

- IRIS 2026.1 in this image ships Python 3.12, with numpy 2.5.1 and pandas 2.2.2 in `/usr/irissys/mgr/python`. That folder is read-only for `irisowner`, and so is `/usr/irissys/mgr` itself.
- `irispython -m pip install --target <dir>` works (network allowed). Use `--no-deps`, otherwise pip pulls a second numpy that shadows the one pandas was built against. With durable %SYS (`ISC_DATA_DIRECTORY=/external/dur`, as in the official CE compose), the manager directory is `/external/dur/mgr/`: writable, persistent across container restarts, and `/external/dur/mgr/python` is already on Embedded Python's `sys.path`. `FreshOpt.Setup.InstallPython` installs there (falls back to `/home/irisowner/freshopt-python`, container layer only) and records the path in `^FreshOpt.Config("opt","pythonPath")`.
- IPM is **not** preinstalled in SCO CE 2026.1-1.7.3 (`%IPM.Main` and `%ZPM.PackageManager` do not exist). SCO itself is IPM-shaped, though: once IPM is installed, `zpm "list"` in SC shows `isc-supply-chain 1.7.3-202610011325` and `isc-supply-chain-ai-assistant 1.0.1`.
- After installing IPM 0.10.11 in %SYS (README one-liner), `zpm "load"` in SC fails with ERROR #5844 "User defined document 'freshopt.ZPM' not supported". The fix is `zpm "enable -map -repos -ns SC"` in %SYS. After that, `zpm "load /path"` compiled the module and ran its Activate hook (verified 2026-12-11 on a test instance stripped of FreshOpt: health, dashboard page, lot API and an in-IRIS optimizer run all worked).
- An IPM module at the repo root would pip-install a root `requirements.txt` into IRIS; the host-side requirements are therefore in `requirements-host.txt`.
- The highspy 1.16.1 aarch64 wheel runs inside the IRIS process. A 125k-variable MILP solves in 4-5 s there.
- `[Language = python]` methods: a parameter without a default after one with a default is a Python compile error (ERROR #2605), even though ObjectScript allows it.

## Phase 4 findings (clean install)

- The official CE compose file fixes `container_name: webgateway` and host port 52773: two SCO stacks cannot run side by side on one Docker host. The clean-install test therefore paused the working stack (`docker compose stop`), ran `setup.sh` from a clean copy under a separate compose project, then removed it and restarted the original.
- `setup.sh` now pins the CE setup repo (`sco-community-setup-example@6e01194`) as well as the starter repo.
- Attaching the weather mock to SCO's network: if the mock is already on that network (same compose project), `docker network connect --alias` fails and the alias is missing. `setup.sh` now disconnects first and retries the first poll.

## Submission hardening findings (2026-12-13)

- **Race in issue creation (fixed).** `setup.sh`'s first poll ran at the same moment as the Business Service's own first poll. Both saw "no open issue" and both created one, so two Humidity issues were open for one location. `FreshOpt.Weather.Alerts.Evaluate` now serialises per location with an IRIS lock and closes older duplicate open issues. `test_concurrent_polls_open_one_issue` (6 parallel polls) failed on the old code and passes on the new one.
- The SCO Data API's `GET /api/SC/scdata/v1/issues` returns a JSON array. The category field is `issueCategory`.
- The IPM 0.10.11 installer pip-installs its own Python dependencies (requests, urllib3, jsonschema, oras, ...) into the manager's `python` directory (`/external/dur/mgr/python` with durable %SYS). FreshOpt's tests still pass with them present.
- Fresh-clone install time: 2 min 25 s (`git clone` → `./setup.sh` on a new container, image already pulled).
