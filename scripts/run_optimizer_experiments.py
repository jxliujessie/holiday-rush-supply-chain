#!/usr/bin/env python3
"""Reproducible optimizer evaluation (docs/optimizer.md §6). Writes outputs/opt/experiments.{json,md}.

    .venv/bin/python scripts/run_optimizer_experiments.py [--source csv|sco] [--scenarios 12] [--eval 200]

All plans are evaluated on held-out supplier behaviour (deliveries Dec 1-11) under two demand outcomes:
  A  demand turns out as the SCO demand plan
  B  demand turns out at the recent 14-day order-intake rate (the two sources disagree a lot for some products)
  C  risk weight λ ∈ {0, 0.5, 0.9} (outcome A)
Plans: freshopt (default: robust forecast max(plan, intake), CVaR λ=0.5), freshopt_planfc (forecast = plan only),
risk_neutral (λ=0), deterministic (one expected-delay scenario).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "python"))
from freshopt.opt.data import build_inputs, tables_from_csv, tables_from_sco  # noqa: E402
from freshopt.opt.model import Params, expected_scenario, sample_scenarios, solve  # noqa: E402
from freshopt.opt.simulate import cvar, plan_policy, simulate  # noqa: E402

KEYS = ["total_cost", "cvar90_total_cost", "purchase_spend", "cancel_fees", "waste_units", "waste_onhand_units",
        "waste_received_units", "waste_cost", "late_unit_days", "lost_units", "lost_cost", "shortfall_cost",
        "on_time_pct", "fill_pct", "reorder_units"]


def run_policies(I, P, plans, n, seed):
    S = sample_scenarios(I, n, seed, holdout=True, order_days=I.horizon)
    pols = {"baseline_classic": dict(reorder="classic"), "baseline_phased": dict(reorder="phased")}
    pols.update({k: plan_policy(v) for k, v in plans.items()})
    res, totals = {}, {}
    for name, kw in pols.items():
        runs = [simulate(I, P, sc, **kw) for sc in S]
        agg = {k: float(np.mean([r[k] for r in runs])) for k in runs[0]}
        tc = np.array([r["total_cost"] for r in runs])
        agg["cvar90_total_cost"] = cvar(tc, 0.9)
        agg["on_time_pct"] = 100 * agg["on_time"] / agg["demand_units"]
        agg["fill_pct"] = 100 * agg["shipped"] / agg["demand_units"]
        res[name], totals[name] = agg, tc
    ref = totals["baseline_phased"]
    for name, tc in totals.items():   # paired difference vs the stronger baseline, 95 % CI
        d = tc - ref
        res[name]["vs_phased_mean"] = float(d.mean())
        res[name]["vs_phased_ci95"] = float(1.96 * d.std(ddof=1) / np.sqrt(len(d))) if len(d) > 1 else 0.0
    return res


def table(res, title):
    cols = list(res)
    lines = [f"### {title}", "", "| metric | " + " | ".join(cols) + " |", "|---|" + "---:|" * len(cols)]
    for k in KEYS + ["vs_phased_mean", "vs_phased_ci95"]:
        fmt = "{:,.1f}" if k.endswith("pct") else "{:,.0f}"
        lines.append(f"| {k} | " + " | ".join(fmt.format(res[c][k]) for c in cols) + " |")
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", choices=["csv", "sco"], default="csv")
    ap.add_argument("--dataset", default=str(ROOT / "vendor/sc-developer-contest-setup/dataset"))
    ap.add_argument("--scenarios", type=int, default=12)
    ap.add_argument("--eval", type=int, default=200)
    ap.add_argument("--seed", type=int, default=1001)
    ap.add_argument("--out", default=str(ROOT / "outputs/opt"))
    a = ap.parse_args()
    if a.source == "sco":
        from freshopt.sco_client import SCOClient
        T = tables_from_sco(SCOClient(timeout=300))
    else:
        T = tables_from_csv(a.dataset)
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    P = Params(n_scenarios=a.scenarios)
    I = {f: build_inputs(T, horizon=P.horizon, guard=P.guard_days, forecast=f) for f in ("plan", "intake", "max")}
    Ifc = I[P.forecast]

    plans, solves = {}, {}
    for name, p, inp, sc in [("freshopt", P, Ifc, None),
                             ("freshopt_planfc", P, I["plan"], None),
                             ("risk_neutral", Params(**{**P.__dict__, "lam": 0.0}), Ifc, None),
                             ("deterministic", Params(**{**P.__dict__, "lam": 0.0}), Ifc, [expected_scenario(Ifc, P.order_days)])]:
        r = solve(inp, p, scenarios=sc)
        plans[name] = r
        solves[name] = {k: r[k] for k in ("status", "objective", "mip_gap", "build_seconds", "solve_seconds",
                                          "n_vars", "n_rows", "n_binaries", "n_scenarios")}
        print(f"{name}: {r['status']} in {r['solve_seconds']} s")
    lam_plans = {}
    for lam in (0.9,):
        r = solve(Ifc, Params(**{**P.__dict__, "lam": lam}))
        lam_plans[f"lambda_{lam}"] = r
        solves[f"lambda_{lam}"] = {k: r[k] for k in ("status", "objective", "solve_seconds")}

    t = time.time()
    A = run_policies(I["plan"], P, plans, a.eval, a.seed)
    B = run_policies(I["intake"], P, plans, a.eval, a.seed)
    C = run_policies(I["plan"], P, {"lambda_0.0": plans["risk_neutral"], "lambda_0.5": plans["freshopt"], **lam_plans},
                     a.eval, a.seed)
    print(f"evaluation {time.time() - t:.1f} s")

    summary = {
        "as_of": str(Ifc.as_of.date()), "horizon_days": Ifc.horizon, "guard_days": Ifc.guard, "source": a.source,
        "params": P.__dict__, "notes": Ifc.notes, "solves": solves,
        "demand_units": {f: float(v.demand.sum()) for f, v in I.items()},
        "plan_summary": {k: {"po_lines_changed": sum(1 for x in v["po_changes"] if x["reduceQty"] > 0),
                             "po_units_reduced": sum(x["reduceQty"] for x in v["po_changes"]),
                             "po_units_decidable": sum(x["openQty"] for x in v["po_changes"]),
                             "new_orders": len(v["new_orders"]),
                             "new_units": sum(o["qty"] for o in v["new_orders"])} for k, v in plans.items()},
        "A_demand_as_plan": A, "B_demand_as_intake": B, "C_risk_weight": C,
    }
    (out / "experiments.json").write_text(json.dumps(summary, indent=1, default=float))
    (out / "plan_freshopt.json").write_text(json.dumps(plans["freshopt"], indent=1, default=float))
    md = [f"# Optimizer experiments (generated by scripts/run_optimizer_experiments.py, source={a.source})", "",
          f"As of {summary['as_of']}, horizon {Ifc.horizon} d, guard {Ifc.guard} d, {P.n_scenarios} in-sample scenarios, "
          f"{a.eval} held-out evaluation scenarios (seed {a.seed}). Demand over the horizon: "
          + ", ".join(f"{k} {v:,.0f} units" for k, v in summary["demand_units"].items()) + f". Costs in USD per {Ifc.horizon}-day horizon; "
          "`vs_phased_*` = paired difference in total cost vs the time-phased reorder-point baseline (95 % CI).", "",
          "Solves: " + "; ".join(f"{k} {v['status']} {v['solve_seconds']} s" for k, v in solves.items()), "",
          "Plans: " + "; ".join(f"{k}: reduce {v['po_units_reduced']:,.0f} of {v['po_units_decidable']:,.0f} decidable "
                                f"open-PO units on {v['po_lines_changed']} lines, {v['new_orders']} new orders "
                                f"({v['new_units']:,.0f} units)" for k, v in summary["plan_summary"].items()), "",
          table(A, "A. Held-out supplier delays; demand turns out as the SCO demand plan"),
          table(B, "B. Held-out supplier delays; demand turns out at the 14-day order-intake rate"),
          table(C, "C. Risk weight λ (CVaR90 share of the objective), outcome A")]
    (out / "experiments.md").write_text("\n".join(md))
    print((out / "experiments.md").read_text())


if __name__ == "__main__":
    main()
