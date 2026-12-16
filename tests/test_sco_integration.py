"""Integration tests against the running SCO instance (skipped if it is unreachable).

They check that what SCO serves equals the independent pandas reference computed by
scripts/audit_dataset.py from the raw CSVs.
"""
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "python"))
sys.path.insert(0, str(ROOT / "scripts"))
from freshopt import kpi  # noqa: E402
from freshopt.reconcile import reconcile  # noqa: E402
from freshopt.sco_client import SCOClient, SCOError  # noqa: E402
import audit_dataset as A  # noqa: E402

DATASET = Path(os.environ.get("FRESHOPT_DATASET", ROOT / "vendor/sc-developer-contest-setup/dataset"))
CUTOFF = pd.Timestamp("2026-12-11 23:59:59")


@pytest.fixture(scope="module")
def client():
    c = SCOClient()
    try:
        c.get("scdata", "backend-version")
    except (SCOError, urllib.error.URLError, OSError) as e:
        pytest.skip(f"SCO not reachable: {e}")
    return c


@pytest.fixture(scope="module")
def T():
    return A.load_dataset(DATASET)


def api(client, path):
    req = urllib.request.Request(f"{client.base}/api/freshopt/v1/{path}", headers={"Authorization": client._auth})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def test_sc_data_reconciles_with_csv(client):
    df = reconcile(client, DATASET)
    assert df.ok.all(), df[~df.ok].to_string()


def test_reload_of_header_objects_is_idempotent_and_keeps_lines(client, T):
    """Regression: PUT on orders/shipments requires lineItems; the loader must PATCH instead."""
    from freshopt.loader import build_records, derive
    from freshopt.mapping import LOAD_ORDER

    tables = {t: T[t] for t in LOAD_ORDER}
    for table, coll, lines, key in [("purchaseOrders", "purchaseorders", "purchaseOrderLines", "OrderId"),
                                    ("supplyShipments", "supplyshipments", "supplyShipmentLines", "ShipmentId")]:
        types = client.attribute_types({"purchaseOrders": "PurchaseOrder", "supplyShipments": "SupplyShipment"}[table])
        uid, rec = build_records(table, derive(table, T[table].head(1), tables), types)[0]
        assert client.upsert(coll, uid, rec) == "updated"
        got = client.get("scdata", f"{coll}/{uid}")
        assert len(got["lineItems"]) == int((T[lines][key] == uid).sum())


@pytest.mark.parametrize("name,flag", [("SupplierOnTimeDelivery", "committed"),
                                       ("SupplierOnTimeVsRequested", "requested")])
def test_supplier_otd_kpi_matches_reference(client, T, name, flag):
    ss = A.supply_shipments_enriched(T, CUTOFF)
    d = ss[ss.delivered]
    names = T["suppliers"].set_index("ID")["Name"]
    ok = (d.late_vs_committed_days <= 0) if flag == "committed" else (d.late_vs_requested_days <= 0)
    ref = pd.DataFrame({"sup": d.SupplierId.map(names), "ok": ok}).groupby("sup").ok.agg(["sum", "size"])
    got = {v["label"]: v["details"] for v in kpi.values(client, name, "supplier")}
    assert set(got) == set(ref.index)
    for sup, r in ref.iterrows():
        assert got[sup]["rawValue"] == r["sum"], sup
        assert got[sup]["baseValue"] == r["size"], sup
    total = kpi.values(client, name)[0]["details"]
    assert (total["rawValue"], total["baseValue"]) == (int(ref["sum"].sum()), int(ref["size"].sum()))


def test_next_expiring_lot_api_matches_reference_for_every_part(client, T):
    inv = A.inventory_lots(T, CUTOFF, 21)
    for p in sorted(T["products"].loc[T["products"].Type == "Part", "ID"]):
        status, body = api(client, f"lots/next-expiring?item={p}")
        assert status == 200, body
        ref = A.next_expiring_lot(inv, p)
        if ref is None:
            assert body["lot"] is None, p
        else:
            assert body["lot"]["uid"] == ref["id"], p
            assert body["lot"]["quantity"] == ref["Quantity"], p


def test_next_expiring_lot_respects_as_of_and_guard(client):
    _, b = api(client, "lots/next-expiring?item=PART013&asOf=2027-01-20")
    assert b["lot"] is None and b["counts"]["eligible"] == 0
    _, b0 = api(client, "lots/next-expiring?item=PART003&guardDays=0")
    _, b21 = api(client, "lots/next-expiring?item=PART003")
    assert b0["lot"]["expirationDate"] <= b21["lot"]["expirationDate"]


@pytest.mark.parametrize("path,code", [("lots/next-expiring?item=NOPE", 404),
                                       ("lots/next-expiring", 400),
                                       ("lots/next-expiring?item=PART003&asOf=bad", 400),
                                       ("lots/next-expiring?item=PART003&guardDays=-1", 400)])
def test_next_expiring_lot_errors(client, path, code):
    assert api(client, path)[0] == code


# ---------------------------------------------------------------- Phase 2: Task 4 KPIs, parts, humidity, UI

GUARD = 21


def _inv(T):
    return A.inventory_lots(T, CUTOFF, GUARD)


def test_expiring_inventory_kpi_matches_reference(client, T):
    inv = _inv(T)
    inv = inv[inv.Quantity > 0]
    bad = inv.loc[inv.days_to_expiry <= GUARD, "Quantity"].sum()
    got = kpi.values(client, "ExpiringInventoryShare")[0]["details"]
    assert (got["rawValue"], got["baseValue"]) == (int(bad), int(inv.Quantity.sum()))


def test_late_sales_orders_kpi_matches_reference(client, T):
    _, so = A.so_reconciliation(T, CUTOFF)
    assert kpi.values(client, "LateSalesOrders")[0]["value"] == int(so.late_open_vs_committed_ship.sum())
    names = T["customers"].set_index("ID")["Name"]
    ref = so[so.late_open_vs_committed_ship].CustomerId.map(names).value_counts().to_dict()
    got = {v["label"]: v["value"] for v in kpi.values(client, "LateSalesOrders", "customer")}
    assert got == ref


def test_revenue_kpi_matches_reference(client, T):
    sol, _ = A.so_reconciliation(T, CUTOFF)
    assert kpi.values(client, "RevenueByProduct")[0]["value"] == pytest.approx(sol.Value.sum(), abs=0.01)
    names = T["products"].set_index("ID")["Name"]
    ref = sol.groupby(sol.ProductId.map(names)).Value.sum()
    got = {v["label"]: v["value"] for v in kpi.values(client, "RevenueByProduct", "product")}
    assert set(got) == set(ref.index)
    for k, v in got.items():
        assert v == pytest.approx(ref[k], abs=0.01), k


def test_inventory_parts_matches_reference(client, T):
    code, body = api(client, "inventory/parts")
    assert code == 200 and body["asOf"] == "2026-12-11"
    inv = _inv(T)
    inv = inv[inv.Quantity > 0]
    sol, _ = A.so_reconciliation(T, CUTOFF)
    bom = T["BOM"].assign(Quantity=lambda d: A._num(d.Quantity))
    open_by_prod = sol.groupby("ProductId").open_qty.sum()
    need = bom.assign(n=bom.ProductId.map(open_by_prod).fillna(0) * bom.Quantity).groupby("ItemId").n.sum()
    lo = T["inventoryThresholds"].set_index("ProductId")["LowerThreshold"].astype(float)
    for p in body["parts"]:
        i = inv[inv.ProductId == p["productId"]]
        assert p["onHand"] == i.Quantity.sum()
        assert p["shippable"] == i.loc[i.days_to_expiry > GUARD, "Quantity"].sum()
        assert p["expired"] == i.loc[i.days_to_expiry <= 0, "Quantity"].sum()
        assert p["tooSoon"] == i.loc[(i.days_to_expiry > 0) & (i.days_to_expiry <= GUARD), "Quantity"].sum()
        assert p["backlogNeed"] == need.get(p["productId"], 0)
        assert p["belowMin"] == (p["shippable"] < lo[p["productId"]])
        ref = A.next_expiring_lot(_inv(T), p["productId"])
        assert (p["nextLot"] or {}).get("uid") == (None if ref is None else ref["id"])


MOCK = os.environ.get("FRESHOPT_WEATHER_MOCK", "http://localhost:8089")


def _mock(scenario, **kw):
    req = urllib.request.Request(f"{MOCK}/scenario", data=json.dumps({"name": scenario, **kw}).encode(), method="POST")
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read())


def _poll(client):
    req = urllib.request.Request(f"{client.base}/api/freshopt/v1/humidity/poll", method="POST",
                                 headers={"Authorization": client._auth})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())


@pytest.fixture
def mock_weather(client):
    try:
        _mock("calm")
    except (urllib.error.URLError, OSError) as e:
        pytest.skip(f"weather mock not reachable: {e}")
    if _poll(client)["source"] != "mock":
        pytest.skip("SCO weather feed is configured for live Open-Meteo, not the mock")
    yield
    _mock("storm-incoming", startsInHours=18)
    _poll(client)


def _issue(client, uid):
    return client.get("scdata", f"issues/{uid}")


def test_humidity_issue_lifecycle(client, mock_weather):
    """dry -> no issue; storm in 18 h -> issue (urgency 2); storm now -> same issue, urgency 3;
    dry again -> closed as noLongerValid; next storm -> a new issue."""
    _mock("dry")
    _poll(client)  # closes anything left open by earlier runs
    r = _poll(client)
    assert r["source"] == "mock" and r["alert"]["level"] == "normal" and not r["alert"].get("issueUid")

    _mock("storm-incoming", startsInHours=18)
    a = _poll(client)["alert"]
    assert a["action"] == "created" and a["level"] in ("high", "critical")
    uid = a["issueUid"]
    iss = _issue(client, uid)
    assert (iss["status"], iss["triggerType"], iss["impactedObjectId"]) == ("open", "externalEvent", "LOC-WARE-001")
    assert iss["urgency"] == 2 and len(iss["description"]) <= 128 and len(iss["issueData"]) <= 512

    _mock("storm-now")
    a = _poll(client)["alert"]
    assert (a["action"], a["issueUid"]) == ("updated", uid)
    assert _issue(client, uid)["urgency"] == 3

    code, st = api(client, "humidity/status")
    assert code == 200 and st["openIssue"]["uid"] == uid and st["atRisk"]

    _mock("dry")
    a = _poll(client)["alert"]
    assert (a["action"], a["issueUid"]) == ("closed", uid)
    iss = _issue(client, uid)
    assert (iss["status"], iss["resolutionType"]) == ("closed", "noLongerValid")

    _mock("storm-now")
    a = _poll(client)["alert"]
    assert a["action"] == "created" and a["issueUid"] != uid


def test_concurrent_polls_open_one_issue(client, mock_weather):
    """The Business Service, POST /humidity/poll and setup.sh can poll at the same moment: still one open issue."""
    from concurrent.futures import ThreadPoolExecutor
    _mock("dry")
    _poll(client)
    _mock("storm-now")
    with ThreadPoolExecutor(6) as ex:
        actions = [r["alert"]["action"] for r in ex.map(lambda _: _poll(client), range(6))]
    n = client.query("SELECT COUNT(*) AS n FROM SC_Data.Issue WHERE issueCategory = 'Humidity' "
                     "AND impactedObjectId = 'LOC-WARE-001' AND status <> 'closed'")[0]["n"]
    assert int(n) == 1, actions
    assert actions.count("created") == 1, actions


def _kpi(client, name):
    req = urllib.request.Request(f"{client.base}/api/SC/scbi/v1/kpi/values/{name}", headers={"Authorization": client._auth})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())["values"][0]["value"]


def test_manual_poll_refreshes_humidity_kpi(client, mock_weather):
    """Regression: POST /humidity/poll (dashboard 'Poll weather') must update the WarehouseHumidityRisk KPI
    at once, not only on the Business Service's next 15-minute cycle."""
    _mock("dry")
    r = _poll(client)
    assert r["cube"].startswith("FreshOptWeather=OK"), r
    assert _kpi(client, "WarehouseHumidityRisk") == 0
    _mock("storm-now")
    assert _poll(client)["cube"].startswith("FreshOptWeather=OK")
    assert _kpi(client, "WarehouseHumidityRisk") > 0
    _mock("dry")
    _poll(client)
    assert _kpi(client, "WarehouseHumidityRisk") == 0


def test_health_version_matches_module_xml(client):
    import re
    want = re.search(r"<Version>([^<]+)</Version>", (ROOT / "module.xml").read_text()).group(1)
    code, h = api(client, "health")
    assert code == 200 and h["status"] == "ok" and h["version"] == want


def test_dashboard_page_is_served_and_apis_need_login(client):
    with urllib.request.urlopen(f"{client.base}/freshopt/", timeout=10) as r:
        assert r.status == 200 and r.read() == (ROOT / "web" / "dashboard.html").read_bytes()
    for path in ["/api/freshopt/v1/inventory/parts", "/api/SC/scbi/v1/kpi/values/LateSalesOrders"]:
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(client.base + path, timeout=10)
        assert e.value.code == 401


# ---------------------------------------------------------------- Phase 3: optimizer on SCO

def test_optimizer_inputs_from_sco_equal_csv(client):
    import numpy as np
    from freshopt.opt.data import build_inputs, tables_from_csv, tables_from_sco
    a = build_inputs(tables_from_sco(client))
    b = build_inputs(tables_from_csv(DATASET))
    assert np.allclose(a.demand, b.demand) and np.allclose(a.booked, b.booked)
    assert sorted(a.onhand) == sorted(b.onhand) and a.sunk == b.sunk
    key = lambda f: (f.kind, f.ref)  # noqa: E731
    assert [(f.kind, f.ref, f.qty, f.base_day) for f in sorted(a.inflows, key=key)] == \
           [(f.kind, f.ref, f.qty, f.base_day) for f in sorted(b.inflows, key=key)]
    assert (a.cost, a.price, a.lead, a.shelf, a.lower) == (b.cost, b.price, b.lead, b.shelf, b.lower)


def _post(client, path, body=b""):
    req = urllib.request.Request(f"{client.base}/api/freshopt/v1/{path}", data=body, method="POST",
                                 headers={"Authorization": client._auth, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def test_optimizer_runs_in_iris_and_plan_is_served(client):
    """Embedded Python: POST /plans/run solves inside IRIS and stores the plan; /plans/latest returns it."""
    code, run = _post(client, "plans/run?scenarios=6&evaluate=0")
    if code == 500 and "No module named" in run.get("error", ""):
        pytest.skip("optimizer not installed in IRIS (setup.sh step 9)")
    assert code == 201, run
    assert run["source"] == "iris-embedded" and run["status"] == "Optimal" and run["actions"]
    assert {a["type"] for a in run["actions"]} <= {"reducePO", "newPO"}
    code, latest = api(client, "plans/latest")
    assert code == 200 and latest["runId"] == run["runId"]
    code, one = api(client, f"plans/{run['runId']}")
    assert code == 200 and len(one["actions"]) == len(run["actions"])


@pytest.mark.parametrize("path,body,code", [("plans", b"not json", 400), ("plans/run?scenarios=0", b"", 400),
                                            ("plans/run?evaluate=x", b"", 400)])
def test_plan_endpoints_validate_input(client, path, body, code):
    assert _post(client, path, body)[0] == code


def test_unknown_plan_is_404(client):
    assert api(client, "plans/NOPE")[0] == 404
