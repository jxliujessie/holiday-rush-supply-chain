"""FreshOpt optimizer CLI.

    python -m freshopt.opt plan [--source sco|csv] [--evaluate 100] [--publish] [--out plan.json]

Reads SC_Data (default: live SCO), solves the risk-aware MILP, optionally evaluates the plan against the
reorder-point baselines on held-out supplier delays, and optionally stores it in SCO (POST /api/freshopt/v1/plans),
where the dashboard shows it.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .data import build_inputs, tables_from_csv, tables_from_sco
from .model import Params, solve
from .simulate import evaluate

KEEP = ["total_cost", "cvar90_total_cost", "purchase_spend", "cancel_fees", "waste_units", "waste_cost",
        "lost_units", "late_unit_days", "on_time_pct", "fill_pct", "shortfall_cost"]


def make_plan(T: dict, P: Params, source: str, n_eval: int = 0, log=print) -> dict:
    I = build_inputs(T, horizon=P.horizon, guard=P.guard_days, forecast=P.forecast)
    plan = solve(I, P)
    log(f"solve: {plan['status']} in {plan['solve_seconds']} s ({plan['n_vars']} vars, {plan['n_binaries']} binaries)")
    reduce_units = sum(x["reduceQty"] for x in plan["po_changes"])
    summary = {
        "notes": I.notes,
        "poLinesReduced": sum(1 for x in plan["po_changes"] if x["reduceQty"] > 0),
        "poUnitsReduced": reduce_units,
        "poValueReduced": sum(x["reduceQty"] * I.cost[x["part"]] for x in plan["po_changes"]),
        "poUnitsDecidable": sum(x["openQty"] for x in plan["po_changes"]),
        "newOrders": len(plan["new_orders"]),
        "newUnits": sum(o["qty"] for o in plan["new_orders"]),
        "newValue": sum(o["qty"] * I.cost[o["part"]] for o in plan["new_orders"]),
        "names": I.names,
    }
    if n_eval:
        summary["evaluation"] = {}
        for label, fc in (("demandPlan", "plan"), ("orderIntake", "intake")):
            Ie = build_inputs(T, horizon=P.horizon, guard=P.guard_days, forecast=fc)
            E = evaluate(Ie, P, {"freshopt": plan}, n=n_eval)
            summary["evaluation"][label] = {k: {m: v[m] for m in KEEP} for k, v in E["policies"].items()}
        e = summary["evaluation"]["demandPlan"]
        log(f"held-out ({n_eval} scenarios, demand plan): cost {e['freshopt']['total_cost']:,.0f} vs "
            f"{e['baseline_phased']['total_cost']:,.0f} (phased reorder point); on-time "
            f"{e['freshopt']['on_time_pct']:.1f}% vs {e['baseline_phased']['on_time_pct']:.1f}%")
    plan.update(asOf=str(I.as_of.date()), source=source, summary=summary)
    return plan


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m freshopt.opt")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan")
    p.add_argument("--source", choices=["sco", "csv"], default="sco")
    p.add_argument("--dataset", default=str(Path(__file__).resolve().parents[3] / "vendor/sc-developer-contest-setup/dataset"))
    p.add_argument("--scenarios", type=int, default=Params.n_scenarios)
    p.add_argument("--evaluate", type=int, default=100, help="held-out scenarios for the evaluation (0 = skip)")
    p.add_argument("--publish", action="store_true", help="store the plan in SCO")
    p.add_argument("--out", type=Path)
    a = ap.parse_args(argv)

    P = Params(n_scenarios=a.scenarios)
    client = None
    if a.source == "sco" or a.publish:
        from ..sco_client import SCOClient
        client = SCOClient(timeout=300)
    T = tables_from_sco(client) if a.source == "sco" else tables_from_csv(a.dataset)
    plan = make_plan(T, P, a.source, a.evaluate)
    s = plan["summary"]
    print(f"plan: reduce {s['poUnitsReduced']:,.0f} of {s['poUnitsDecidable']:,.0f} decidable open-PO units "
          f"on {s['poLinesReduced']} lines (${s['poValueReduced']:,.0f}); {s['newOrders']} new orders "
          f"({s['newUnits']:,.0f} units, ${s['newValue']:,.0f})")
    if a.out:
        a.out.write_text(json.dumps(plan, indent=1, default=float))
    if a.publish:
        res = client.freshopt("POST", "plans", json.loads(json.dumps(plan, default=float)))
        print(f"stored in SCO as {res['runId']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
