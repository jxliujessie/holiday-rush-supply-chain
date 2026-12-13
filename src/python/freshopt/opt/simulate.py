"""One executor for every policy (docs/optimizer.md §6): daily arrivals, greedy assembly by committed ship date
using lots FEFO with the ship-life guard, the same cost accounting as the model.

Policies differ only in purchasing:
  baseline  - keep every open PO line + daily (s,S) reorder point (LowerThreshold -> UpperThreshold),
              shortest-lead-time supplier
  plan      - the optimizer's PO reductions and new orders, executed open-loop (no re-planning)
"""
from __future__ import annotations

import math
from collections import defaultdict

import numpy as np

from .data import Inputs
from .model import Params, Scenario, sample_scenarios


def simulate(I: Inputs, P: Params, sc: Scenario, keep: dict[str, float] | None = None,
             new_orders: list[dict] | None = None, reorder: str | None = None) -> dict:
    """reorder: None | "classic" (position = usable stock + everything on order)
                     | "phased" (position = usable stock + what is planned to arrive within the lead time)"""
    H = I.horizon
    pidx = {p: i for i, p in enumerate(I.products)}
    bom = defaultdict(list)
    for (p, c), q in I.bom.items():
        bom[p].append((c, q))
    stock = {c: defaultdict(float) for c in I.parts}      # part -> last usable day -> qty
    for c, _, last, q in I.onhand:
        stock[c][last] += q
    arrivals = defaultdict(list)                           # day -> [(part, qty)]
    outstanding = defaultdict(float)                       # part -> on order, not arrived (any day)
    planned = defaultdict(list)                            # part -> [(planned day, qty)] known to the planner
    spend = fee = 0.0
    for k, f in enumerate(I.inflows):
        q = f.qty
        if keep is not None and f.ref in keep:
            q = keep[f.ref]
            fee += P.cancel_fee_pct * I.cost[f.part] * (f.qty - q)
        if f.kind == "openpo":
            spend += I.cost[f.part] * q
        if q <= 0:
            continue
        outstanding[f.part] += q
        planned[f.part].append((f.base_day, q, int(sc.inflow_day[k])))
        arrivals[int(sc.inflow_day[k])].append((f.part, q))
    for o in new_orders or []:
        day = sc.new_delay[(o["part"], o["supplier"], o["orderDay"])]
        arrivals[day].append((o["part"], o["qty"]))
        outstanding[o["part"]] += o["qty"]
        planned[o["part"]].append((o["orderDay"] + o.get("leadDays", 7), o["qty"], day))
        spend += I.cost[o["part"]] * o["qty"]
    fastest = {c: min(I.suppliers, key=lambda s: (I.lead[(s, c)], s)) for c in I.parts}

    due = np.zeros((len(I.products), H))                  # units due per (product, due day), not yet shipped
    m = dict(shipped=0.0, on_time=0.0, late_unit_days=0.0, late_cost=0.0, waste_units=0.0, waste_cost=0.0,
             waste_onhand_units=0.0, waste_received_units=0.0, reorder_units=0.0)
    onhand_left = {c: defaultdict(float) for c in I.parts}   # on-hand units not yet consumed, by last usable day
    for c, _, last, q in I.onhand:
        onhand_left[c][last] += q
    order_prod = sorted(I.products, key=lambda p: -I.price[p])
    for t in range(H):
        for c, q in arrivals.get(t, []):
            stock[c][I.last_usable(t, c)] += q
            outstanding[c] -= q
        due[:, t] += I.demand[:, t]
        # greedy assembly: earliest due first, then higher price
        for d in range(t + 1):
            for p in order_prod:
                n = due[pidx[p], d]
                if n <= 1e-9:
                    continue
                k = n
                for c, q in bom[p]:
                    usable = sum(v for last, v in stock[c].items() if last >= t)
                    k = min(k, math.floor(usable / q + 1e-9))
                if k <= 0:
                    continue
                for c, q in bom[p]:                          # FEFO consumption
                    need = k * q
                    for last in sorted(x for x in stock[c] if x >= t):
                        take = min(need, stock[c][last])
                        stock[c][last] -= take
                        # attribute consumption to on-hand lots first within a cohort day (they are older)
                        oh = min(take, onhand_left[c][last])
                        onhand_left[c][last] -= oh
                        need -= take
                        if need <= 1e-9:
                            break
                due[pidx[p], d] -= k
                m["shipped"] += k
                if d == t:
                    m["on_time"] += k
        # waste: cohorts whose last usable day is today
        for c in I.parts:
            q = stock[c].pop(t, 0.0)
            oh = min(q, onhand_left[c].pop(t, 0.0))
            m["waste_onhand_units"] += oh
            m["waste_received_units"] += q - oh
            m["waste_units"] += q
            m["waste_cost"] += q * I.cost[c]
        # late: units due today or earlier still open at the end of the day
        open_units = due[:, : t + 1].sum(axis=1)
        m["late_unit_days"] += open_units.sum()
        m["late_cost"] += sum(open_units[pidx[p]] * P.late_rate * I.price[p] for p in I.products)
        if reorder:
            for c in I.parts:
                s = fastest[c]
                pos = sum(v for last, v in stock[c].items() if last > t)
                if reorder == "classic":
                    pos += outstanding[c]
                else:  # phased: not yet landed (observable) and planned to land within the lead time (incl. overdue)
                    pos += sum(q for d, q, arr in planned[c] if arr > t and d <= t + I.lead[(s, c)])
                if pos < I.lower.get(c, 0):
                    qty = I.upper.get(c, 0) - pos
                    day = sc.new_delay[(c, s, t)]
                    while qty > 0:
                        q = min(qty, I.max_line[c])
                        q = max(q, I.moq[c])
                        arrivals[day].append((c, q)); outstanding[c] += q
                        planned[c].append((t + I.lead[(s, c)], q, day))
                        spend += I.cost[c] * q; m["reorder_units"] += q
                        qty -= q
    lost = due.sum(axis=1)
    m["lost_units"] = float(lost.sum())
    m["lost_cost"] = float(sum(lost[pidx[p]] * I.price[p] for p in I.products))
    end = {c: sum(v for last, v in stock[c].items() if last >= H - 1) for c in I.parts}
    m["shortfall_cost"] = sum(max(0.0, I.lower.get(c, 0) - end[c]) * I.cost[c] for c in I.parts)
    m["purchase_spend"] = spend
    m["cancel_fees"] = fee
    m["demand_units"] = float(I.demand.sum())
    m["total_cost"] = spend + fee + m["waste_cost"] + m["late_cost"] + m["lost_cost"] + m["shortfall_cost"]
    return m


def cvar(x: np.ndarray, alpha: float) -> float:
    x = np.sort(np.asarray(x))
    k = max(1, int(math.ceil((1 - alpha) * len(x))))
    return float(x[-k:].mean())


def plan_policy(plan: dict) -> dict:
    return dict(keep={x["poLine"]: x["keepQty"] for x in plan["po_changes"]}, new_orders=plan["new_orders"])


def evaluate(I: Inputs, P: Params, plans: dict[str, dict] | None = None, n: int = 200, seed: int = 1001,
             holdout: bool = True) -> dict:
    """Run the baselines and each plan on the same out-of-sample scenarios; return per-policy summaries."""
    S = sample_scenarios(I, n, seed, holdout=holdout, order_days=I.horizon)
    pols = {"baseline_classic": dict(reorder="classic"), "baseline_phased": dict(reorder="phased")}
    for name, plan in (plans or {}).items():
        pols[name] = plan_policy(plan)
    out = {}
    for name, kw in pols.items():
        runs = [simulate(I, P, sc, **kw) for sc in S]
        keys = runs[0].keys()
        agg = {k: float(np.mean([r[k] for r in runs])) for k in keys}
        tc = np.array([r["total_cost"] for r in runs])
        agg["cvar90_total_cost"] = cvar(tc, 0.9)
        agg["p95_total_cost"] = float(np.quantile(tc, 0.95))
        agg["on_time_pct"] = 100 * agg["on_time"] / agg["demand_units"]
        agg["fill_pct"] = 100 * agg["shipped"] / agg["demand_units"]
        out[name] = agg
    return {"n_scenarios": n, "seed": seed, "holdout": holdout, "policies": out}
