"""Two-stage stochastic MILP (HiGHS): PO-line reductions + new orders (first stage), assembly and lot use
per supplier-delay scenario (second stage), objective (1-λ)·E[cost] + λ·CVaR_α[cost]. See docs/optimizer.md.
"""
from __future__ import annotations

import time
from collections import defaultdict
from dataclasses import asdict, dataclass

import highspy
import numpy as np

from .data import Inputs, mark_decidable


@dataclass
class Params:
    horizon: int = 35
    guard_days: int = 21
    order_days: int = 14            # new orders may be placed on days 0..order_days-1
    cancel_notice_days: int = 2     # open PO lines due sooner than this cannot be changed (assumption)
    cancel_fee_pct: float = 0.10    # fee on the value of a reduction (assumption)
    late_rate: float = 0.02         # late cost per unit-day, fraction of price (assumption)
    lam: float = 0.5                # weight of CVaR in the objective (assumption)
    alpha: float = 0.9
    n_scenarios: int = 12
    seed: int = 7
    mip_rel_gap: float = 0.001
    time_limit: float = 120.0
    forecast: str = "max"           # plan | intake | max = max(plan, intake) per product-day (see data.build_inputs)


@dataclass
class Scenario:
    inflow_day: np.ndarray                 # arrival day of every Inputs.inflows entry
    new_delay: dict                        # (part, supplier, t) -> arrival day of a new order placed on t


def sample_scenarios(I: Inputs, n: int, seed: int, holdout: bool = False, order_days: int | None = None) -> list[Scenario]:
    rng = np.random.default_rng(seed)
    late = I.late_holdout if holdout else I.late_insample
    eta = I.eta_holdout if holdout else I.eta_insample
    order_days = I.horizon if order_days is None else order_days
    out = []
    for _ in range(n):
        days = np.empty(len(I.inflows), dtype=int)
        for k, f in enumerate(I.inflows):
            dist = eta[f.supplier] if f.kind == "intransit" else late[f.supplier]
            days[k] = max(0, f.base_day + int(rng.choice(dist)))
        nd = {}
        for c in I.parts:
            for s in I.suppliers:
                d = rng.choice(late[s], size=order_days)
                for t in range(order_days):
                    nd[(c, s, t)] = max(t + 1, t + I.lead[(s, c)] + int(d[t]))
        out.append(Scenario(days, nd))
    return out


def expected_scenario(I: Inputs, order_days: int | None = None) -> Scenario:
    """Deterministic counterpart: every flow arrives at its planned day + the supplier's median shift."""
    order_days = I.horizon if order_days is None else order_days
    med = lambda d, s: int(np.median(d[s])) if len(d[s]) else 0  # noqa: E731
    days = np.array([max(0, f.base_day + med(I.eta_insample if f.kind == "intransit" else I.late_insample, f.supplier))
                     for f in I.inflows], dtype=int)
    nd = {(c, s, t): max(t + 1, t + I.lead[(s, c)] + med(I.late_insample, s))
          for c in I.parts for s in I.suppliers for t in range(order_days)}
    return Scenario(days, nd)


class _LP:
    """Minimal row-wise model builder for highspy."""

    def __init__(self):
        self.lb, self.ub, self.c, self.integer, self.names = [], [], [], [], []
        self.rlo, self.rhi, self.start, self.idx, self.val = [], [], [0], [], []

    def var(self, lb=0.0, ub=highspy.kHighsInf, cost=0.0, integer=False, name="") -> int:
        self.lb.append(lb); self.ub.append(ub); self.c.append(cost); self.integer.append(integer); self.names.append(name)
        return len(self.lb) - 1

    def row(self, terms: dict[int, float] | list[tuple[int, float]], lo=-highspy.kHighsInf, hi=highspy.kHighsInf):
        items = terms.items() if isinstance(terms, dict) else terms
        for j, a in items:
            if a:
                self.idx.append(j); self.val.append(a)
        self.start.append(len(self.idx)); self.rlo.append(lo); self.rhi.append(hi)

    def solve(self, gap, time_limit, log=False):
        lp = highspy.HighsLp()
        lp.num_col_, lp.num_row_ = len(self.lb), len(self.rlo)
        lp.col_cost_, lp.col_lower_, lp.col_upper_ = np.array(self.c), np.array(self.lb), np.array(self.ub)
        lp.row_lower_, lp.row_upper_ = np.array(self.rlo), np.array(self.rhi)
        lp.a_matrix_.format_ = highspy.MatrixFormat.kRowwise
        lp.a_matrix_.num_col_, lp.a_matrix_.num_row_ = lp.num_col_, lp.num_row_
        lp.a_matrix_.start_, lp.a_matrix_.index_, lp.a_matrix_.value_ = (
            np.array(self.start, dtype=np.int32), np.array(self.idx, dtype=np.int32), np.array(self.val))
        if any(self.integer):
            lp.integrality_ = [highspy.HighsVarType.kInteger if i else highspy.HighsVarType.kContinuous for i in self.integer]
        h = highspy.Highs()
        h.setOptionValue("output_flag", log)
        h.setOptionValue("mip_rel_gap", gap)
        h.setOptionValue("time_limit", time_limit)
        h.setOptionValue("random_seed", 1)
        h.passModel(lp)
        h.run()
        return h


def solve(I: Inputs, P: Params, scenarios: list[Scenario] | None = None, log=False) -> dict:
    t0 = time.time()
    mark_decidable(I, P.cancel_notice_days)
    H, G = I.horizon, I.guard
    S = scenarios or sample_scenarios(I, P.n_scenarios, P.seed, order_days=P.order_days)
    m = _LP()

    # ---- first stage
    keep = {}
    fixed_cost = 0.0
    for k, f in enumerate(I.inflows):
        if f.decidable:
            # cost of kept units, plus the fee on what is reduced: c·x + fee·c·(Q - x)
            keep[k] = m.var(0, f.qty, I.cost[f.part] * (1 - P.cancel_fee_pct), name=f"keep[{f.ref}]")
            fixed_cost += P.cancel_fee_pct * I.cost[f.part] * f.qty
        elif f.kind == "openpo":
            fixed_cost += I.cost[f.part] * f.qty
    newq, newz = {}, {}
    for c in I.parts:
        for s in I.suppliers:
            for t in range(P.order_days):
                q = m.var(0, I.max_line[c], I.cost[c], name=f"q[{c},{s},{t}]")
                z = m.var(0, 1, 0.0, integer=True, name=f"z[{c},{s},{t}]")
                m.row({q: 1, z: -I.moq[c]}, lo=0)
                m.row({q: 1, z: -I.max_line[c]}, hi=0)
                newq[(c, s, t)], newz[(c, s, t)] = q, z

    # ---- CVaR
    eta = m.var(-highspy.kHighsInf, highspy.kHighsInf, P.lam, name="eta")
    wE = (1 - P.lam) / len(S)
    wX = P.lam / ((1 - P.alpha) * len(S))
    prods = {p: i for i, p in enumerate(I.products)}
    uses = defaultdict(list)       # part -> [(product, qty)]
    for (p, c), q in I.bom.items():
        uses[c].append((p, q))

    for w, sc in enumerate(S):
        cost_terms: dict[int, float] = defaultdict(float)
        # assembly and backlog
        a = {(p, t): m.var(name=f"a[{p},{t},{w}]") for p in I.products for t in range(H)}
        for p in I.products:
            prev = None
            for t in range(H):
                b = m.var(name=f"B[{p},{t},{w}]")
                terms = {b: 1, a[(p, t)]: 1}
                if prev is not None:
                    terms[prev] = -1
                m.row(terms, lo=I.demand[prods[p], t], hi=I.demand[prods[p], t])
                cost_terms[b] += P.late_rate * I.price[p]
                prev = b
            cost_terms[prev] += I.price[p]   # lost at the end of the horizon

        # cohorts: on-hand lots grouped by (part, last usable day); receipts by (part, arrival day)
        cohorts = defaultdict(lambda: {"const": 0.0, "vars": defaultdict(float), "first": 0, "last": -1})
        for c, _, last, q in I.onhand:
            ch = cohorts[(c, "lot", last)]
            ch["const"] += q; ch["first"] = 0; ch["last"] = last
        for k, f in enumerate(I.inflows):
            day = int(sc.inflow_day[k])
            if day >= H:
                continue
            ch = cohorts[(f.part, "rcv", day)]
            ch["first"] = day; ch["last"] = I.last_usable(day, f.part)
            if k in keep:
                ch["vars"][keep[k]] += 1
            else:
                ch["const"] += f.qty
        for (c, s, t), q in newq.items():
            day = sc.new_delay[(c, s, t)]
            if day >= H:
                continue
            ch = cohorts[(c, "rcv", day)]
            ch["first"] = day; ch["last"] = I.last_usable(day, c)
            ch["vars"][q] += 1

        use_at = defaultdict(list)      # (part, t) -> [u vars]
        end_stock = defaultdict(list)   # part -> [r vars]
        for (c, _, _), ch in cohorts.items():
            first, last = ch["first"], min(ch["last"], H - 1)
            us = []
            for t in range(first, last + 1):
                u = m.var(name="")
                use_at[(c, t)].append(u); us.append(u)
            rest = m.var(name="")
            # Σu + rest = const + Σ inflow vars
            terms = {u: 1 for u in us}
            terms[rest] = 1
            for v, coef in ch["vars"].items():
                terms[v] = terms.get(v, 0) - coef
            m.row(terms, lo=ch["const"], hi=ch["const"])
            if ch["last"] < H - 1:
                cost_terms[rest] += I.cost[c]          # becomes unshippable inside the horizon: waste
            else:
                end_stock[c].append(rest)
        # BOM balance
        for c in I.parts:
            for t in range(H):
                terms = {u: 1 for u in use_at.get((c, t), [])}
                for p, q in uses[c]:
                    terms[a[(p, t)]] = terms.get(a[(p, t)], 0) - q
                m.row(terms, lo=0, hi=0)
        # terminal stock (soft) at LowerThreshold
        for c in I.parts:
            sh = m.var(name="")
            terms = {r: 1 for r in end_stock[c]}
            terms[sh] = 1
            m.row(terms, lo=I.lower.get(c, 0))
            cost_terms[sh] += I.cost[c]
        # objective: E part directly, CVaR part via ξ ≥ cost − η
        xi = m.var(0, highspy.kHighsInf, wX)
        for v, cf in cost_terms.items():
            m.c[v] += wE * cf
        row = {xi: 1, eta: 1}
        for v, cf in cost_terms.items():
            row[v] = row.get(v, 0) - cf
        m.row(row, lo=0)

    build_s = time.time() - t0
    h = m.solve(P.mip_rel_gap, P.time_limit, log)
    sol = np.array(h.getSolution().col_value)
    info = h.getInfo()
    status = h.modelStatusToString(h.getModelStatus())
    plan = {
        "status": status,
        "objective": info.objective_function_value + fixed_cost,
        "mip_gap": getattr(info, "mip_gap", None),
        "build_seconds": round(build_s, 2),
        "solve_seconds": round(time.time() - t0 - build_s, 2),
        "n_vars": len(m.lb), "n_rows": len(m.rlo), "n_binaries": sum(m.integer), "n_scenarios": len(S),
        "params": asdict(P),
        "po_changes": [], "new_orders": [],
    }
    for k, j in keep.items():
        f = I.inflows[k]
        kept = float(np.round(sol[j]))
        plan["po_changes"].append({"poLine": f.ref, "po": f.po, "part": f.part, "supplier": f.supplier,
                                   "requestedDay": f.base_day, "openQty": f.qty, "keepQty": kept,
                                   "reduceQty": f.qty - kept})
    for key, j in newq.items():
        if sol[newz[key]] > 0.5 and sol[j] > 0.5:
            c, s, t = key
            plan["new_orders"].append({"part": c, "supplier": s, "orderDay": t, "qty": float(np.round(sol[j])),
                                       "leadDays": I.lead[(s, c)]})
    return plan
