"""Optimizer tests (offline, from the CSVs): inputs vs an independent pandas reference, model logic on tiny
hand-made instances, model/simulator consistency, and the headline result as a regression check."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "python"))
sys.path.insert(0, str(ROOT / "scripts"))
import audit_dataset as A  # noqa: E402
from freshopt.opt.data import Inflow, Inputs, build_inputs, tables_from_csv  # noqa: E402
from freshopt.opt.model import Params, Scenario, expected_scenario, sample_scenarios, solve  # noqa: E402
from freshopt.opt.simulate import evaluate, simulate  # noqa: E402

DATASET = ROOT / "vendor/sc-developer-contest-setup/dataset"
CUTOFF = pd.Timestamp("2026-12-11 23:59:59")


@pytest.fixture(scope="module")
def T():
    if not DATASET.exists():
        pytest.skip("dataset not fetched (run setup.sh)")
    return tables_from_csv(DATASET)


@pytest.fixture(scope="module")
def I(T):
    return build_inputs(T, forecast="plan")


# ---------------------------------------------------------------- inputs vs reference

def test_onhand_lots_follow_task2_guard(T, I):
    inv = A.inventory_lots(A.load_dataset(DATASET), CUTOFF, 21)
    inv = inv[inv.Quantity > 0]
    usable_today = inv.loc[inv.days_to_expiry > 21, "Quantity"].sum()
    assert sum(q for _, _, last, q in I.onhand if last >= 0) == usable_today
    assert sum(I.sunk.values()) == inv.loc[inv.days_to_expiry <= 21, "Quantity"].sum()


def test_pipeline_matches_reference(T, I):
    t = A.load_dataset(DATASET)
    ssl = t["supplyShipmentLines"].assign(q=lambda d: A._num(d.Quantity))
    ss = t["supplyShipments"]
    intransit = ssl[ssl.ShipmentId.isin(ss.loc[ss.Status == "Shipped", "ID"])].q.sum()
    assert sum(f.qty for f in I.inflows if f.kind == "intransit") == intransit
    pol = t["purchaseOrderLines"].assign(q=lambda d: A._num(d.Quantity))
    po = t["purchaseOrders"]
    open_lines = pol[pol.OrderId.isin(po.loc[po.Status.isin(["Open", "PartialShip"]), "ID"])]
    rem = (open_lines.q - open_lines.ID.map(ssl.groupby("OrderLineId").q.sum()).fillna(0)).clip(lower=0).sum()
    assert sum(f.qty for f in I.inflows if f.kind == "openpo") == rem


def test_demand_is_booked_plus_nonnegative_forecast(I):
    sol, so = A.so_reconciliation(A.load_dataset(DATASET), CUTOFF)
    commit = so.set_index("ID").CommittedShipDate
    d = sol[sol.open_qty > 0]
    in_h = (d.OrderId.map(commit).dt.normalize() - I.as_of).dt.days < I.horizon
    assert I.booked.sum() == d.loc[in_h, "open_qty"].sum()
    assert (I.demand >= I.booked - 1e-9).all()


def test_costs_and_prices_come_from_order_lines(I):
    assert I.price["PROD007"] == pytest.approx(89.99)
    assert I.cost["PART005"] == pytest.approx(12.0)
    assert (I.moq["PART001"], I.max_line["PART001"]) == (50, 500)


# ---------------------------------------------------------------- tiny instances (known answers)

def tiny(demand_per_day=0.0, onhand=(), inflows=(), horizon=10, shelf=30, guard=21, lower=0.0):
    I = Inputs(
        as_of=pd.Timestamp("2026-12-11"), horizon=horizon, guard=guard, products=["P"], parts=["C"], suppliers=["S"],
        names={}, bom={("P", "C"): 1.0}, price={"P": 50.0}, cost={"C": 5.0}, lower={"C": lower}, upper={"C": 100.0},
        shelf={"C": shelf}, lead={("S", "C"): 3}, moq={"C": 50.0}, max_line={"C": 500.0},
        onhand=list(onhand), sunk={}, demand=np.full((1, horizon), demand_per_day), booked=np.zeros((1, horizon)),
        inflows=list(inflows), late_insample={"S": np.array([0.0])}, late_holdout={"S": np.array([0.0])},
        eta_insample={"S": np.array([0.0])}, eta_holdout={"S": np.array([0.0])})
    return I


def test_no_demand_cuts_every_reducible_line_and_buys_nothing():
    I = tiny(inflows=[Inflow("openpo", "L1", "PO1", "C", "S", 200.0, 5, False)])
    plan = solve(I, Params(horizon=10, order_days=3, n_scenarios=2))
    assert plan["status"] == "Optimal"
    assert plan["po_changes"][0]["keepQty"] == 0 and plan["new_orders"] == []


def test_guard_rule_lot_unusable_after_last_day():
    # lot usable through day 2 only; demand from day 0: 10/day -> at most 30 units from it
    I = tiny(demand_per_day=10.0, onhand=[("C", "lot", 2, 100.0)])
    sc = Scenario(np.array([], dtype=int), {("C", "S", t): t + 3 for t in range(10)})
    m = simulate(I, Params(horizon=10), sc)
    assert m["shipped"] == 30 and m["waste_units"] == 70 and m["lost_units"] == 70


def test_model_buys_moq_when_short_and_respects_lead_time():
    I = tiny(demand_per_day=10.0, horizon=10)
    plan = solve(I, Params(horizon=10, order_days=3, n_scenarios=1), scenarios=[expected_scenario(I, 3)])
    assert plan["new_orders"], "a short part with valuable demand should be ordered"
    assert all(50 <= o["qty"] <= 500 for o in plan["new_orders"])
    assert plan["new_orders"][0]["orderDay"] == 0


# ---------------------------------------------------------------- full data

@pytest.fixture(scope="module")
def plan(T):
    I = build_inputs(T, forecast=Params().forecast)
    return I, solve(I, Params())


def test_full_solve_is_optimal_and_fast(plan):
    _, p = plan
    assert p["status"] == "Optimal" and p["solve_seconds"] < 30


def test_model_and_simulator_agree_on_insample_scenarios(plan):
    """The executor is greedy and integer, the model continuous: costs agree within 3 %."""
    I, p = plan
    P = Params()
    S = sample_scenarios(I, P.n_scenarios, P.seed, order_days=I.horizon)
    keep = {x["poLine"]: x["keepQty"] for x in p["po_changes"]}
    sim = np.mean([simulate(I, P, sc, keep=keep, new_orders=p["new_orders"])["total_cost"] for sc in S])
    assert sim == pytest.approx(p["objective"], rel=0.03)


def test_plan_beats_both_baselines_on_holdout(plan):
    I, p = plan
    for fc in ("plan", "intake"):
        Ie = build_inputs(tables_from_csv(DATASET), forecast=fc)
        E = evaluate(Ie, Params(), {"freshopt": p}, n=40)["policies"]
        for b in ("baseline_classic", "baseline_phased"):
            assert E["freshopt"]["total_cost"] < E[b]["total_cost"]
        assert E["freshopt"]["on_time_pct"] >= 99.0
