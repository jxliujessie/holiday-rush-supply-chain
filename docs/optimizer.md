# FreshOpt optimizer: risk-aware, perishable, multi-period MILP

This is FreshOpt's own method. SCO supplies the data (SC_Data), the analytics cubes and KPIs, and Issue management. It has no replenishment or lot-allocation optimizer that FreshOpt calls. The model, scenario generation, simulator and evaluation in `src/python/freshopt/opt/` are written for this project. The only external library is the MILP solver HiGHS (`highspy`), which solves the model FreshOpt builds.

Every input is computed from SC_Data. Parameters that the data cannot supply are marked **assumption**. They live in `freshopt.opt.model.Params` and are stored with every plan. The spec (§1-6) was written before the code; §5.1 is the formulation as implemented in `model.py`.

## 1. What the data says (as of 2026-12-11, `scripts/audit_dataset.py` + the profiling in this phase)

| Fact | Value | Consequence |
|---|---|---|
| Finished goods | 8 gift baskets, all assembled from 16 components (BOM: 39 rows, no alternates), 1 unit per sales order line | Assemble-to-order. There is no finished-goods inventory. |
| Component use | ≈ 40-330 units/day per component (sales Nov 20 to Dec 11 exploded through the BOM) | |
| On hand | 122,783 units in 120 lots. 54 % of them are expired or expire ≤ 21 days after the as-of date | Shippability is a constraint at the lot level |
| Remaining shelf life of current lots | ≤ ~50 days (candy canes: 400-725 days) | Fresh receipts are assumed to get the largest remaining life seen per component (**assumption**, conservative) |
| Pipeline | 48k units in transit (ETA ≤ Dec 19) + 92k units on open POs not yet shipped (requested delivery Dec 11 to Jan 31) | Mostly more than can be used before it becomes unshippable. The main lever is **reducing open PO lines**, not buying |
| Suppliers | 6. Each sells all 16 parts at the same unit price per part. Requested lead time 3-9 days (median per supplier and part) | New orders: pick the supplier and the day |
| Lateness vs requested date (delivered) | means −1.9 … −0.2 days, sd 1.8-2.9. SUP-0002 and SUP-0005 are the late ones | Scenarios draw lateness from each supplier's own history |
| ETA error of in-transit shipments | mean −0.3 d, sd 2.6 | In-transit arrivals are uncertain too |
| PO line quantity | 50 … 500 (every part) | New order: 50 ≤ q ≤ 500 per line, as a binary + MOQ (MILP) |
| Demand plan | Weekly, incomplete (PROD006 has one row) | Forecast = demand plan if a row exists, otherwise the trailing 14-day order intake |
| Mass balance | Historical receipts are 7-55× the BOM consumption | A Dec-4 re-cut backtest cannot rebuild past inventory, so it is **not** done. Evaluation uses a temporal holdout of supplier behaviour instead (§5) |

## 2. Decisions

First stage (here-and-now, same in every scenario):
- `keep[j] ∈ [0, rem_j]`: quantity kept on open PO line *j*. The line must be unshipped, and its requested delivery must be at least `cancel_notice_days` after the as-of date and inside the horizon. Lines outside the horizon are left unchanged and reported.
- `z[c,s,t] ∈ {0,1}`, `q[c,s,t]`: new order of component *c* from supplier *s* placed on day *t* (t < `order_days`), `50 z ≤ q ≤ 500 z`.

Second stage (per scenario ω, recourse):
- `a[p,t,ω] ≥ 0`: baskets of product *p* assembled and shipped on day *t*.
- `u[c,e,t,ω] ≥ 0`: units of component *c* from the expiry cohort *e* (all lots and receipts that expire on day *e*) used on day *t*. Allowed only if `e > t + guard_days` (Task 2 ship-life rule).
- `B[p,t,ω] ≥ 0`: backlog (booked + forecast demand not yet shipped).

## 3. Constraints

- BOM: `Σ_e u[c,e,t,ω] = Σ_p bom[p,c] · a[p,t,ω]`.
- Cohort availability: every cohort has one arrival day and one last usable day. Its units can be used only inside that window, and what is used plus what is left equals what arrived (§5.1). An arrival on day τ of component *c* is usable until `τ + shelf[c] − guard − 1`. Its arrival day depends on the scenario (§4).
- Backlog: `B[p,t] = B[p,t−1] + D[p,t] − a[p,t]`. `D[p,0]` includes the past-due open orders.
- Terminal stock (soft): usable stock at the end ≥ `LowerThreshold[c]` (SC_Data.InventoryThreshold), shortfall `s[c,ω] ≥ 0`.

## 4. Scenarios (supplier risk)

Each scenario draws an arrival-day shift for every inbound flow:
- in transit: `ETA + ε`, ε from the empirical ETA error of the same supplier;
- open PO line: `requestedDelivery + δ`, δ from the supplier's empirical lateness vs requested date;
- new order: `t + LT[s,c] + δ`, where LT is the median requested lead time.

The empirical distributions come from deliveries **before 2026-12-01** (in-sample). The scenario count is `n_scenarios`.

## 5. Objective

Scenario cost `C_ω` =
- purchase cost of kept PO units and new orders (unit price from PO lines)
- \+ cancellation fee (`cancel_fee_pct` × value reduced, **assumption** 10 %)
- \+ waste: units of a cohort still unused when it becomes unshippable inside the horizon × unit cost
- \+ late: `late_rate` × price × backlog units per day (**assumption** 2 %/day)
- \+ lost sales: backlog at the end × price
- \+ terminal shortfall × unit cost

The solver minimises `(1−λ)·E[C] + λ·CVaR_α(C)` using the Rockafellar-Uryasev linearisation, with λ = 0.5 and α = 0.9 (**assumption**, configurable). Solver: HiGHS (MILP).

## 5.1 Formulation (as implemented in `src/python/freshopt/opt/model.py`)

**Sets**
- $P$: products (8 baskets).
- $C$: components (16).
- $S$: suppliers (6).
- $T=\{0,\dots,H-1\}$: days from the as-of date 2026-12-11, with $H=35$.
- $T^o=\{0,\dots,13\}$: days on which new orders may be placed.
- $\Omega$: supplier-delay scenarios ($|\Omega|=12$, equally likely).
- $J$: decidable open PO lines. A line is decidable if it is not yet shipped, its requested delivery is at least 2 days away (`cancel_notice_days`), and it falls inside the horizon.
- $K^\omega_c$: cohorts of component $c$ in scenario $\omega$. A cohort is either the on-hand lots of $c$ with the same last usable day, or the receipts of $c$ that arrive on the same day.

**Data**
- $D_{p,t}$: demand. Booked open order lines at their committed ship date, plus the non-negative forecast. Past-due lines are in $t=0$.
- $b_{p,c}$: BOM quantity.
- $\pi_p$: price.
- $\kappa_c$: unit cost.
- $Q_j$: open quantity of line $j$.
- $m_c$, $M_c$: minimum and maximum line quantity (50 and 500, observed on PO lines).
- $L_c$: `InventoryThreshold.LowerThreshold`.
- $\varphi=0.10$: cancellation fee (**assumption**).
- $\rho=0.02$: late cost per unit-day as a share of price (**assumption**).
- $\lambda=0.5$ and $\alpha=0.9$: risk weight and CVaR level (**assumption**).
- $G=21$: guard days (Task 2 rule).
- For cohort $k$: fixed quantity $N_k$, first day $f_k$ (arrival, or 0 for on-hand lots) and last usable day $\ell_k$.
  - On-hand lots: $\ell_k$ = expiry date $-\,G-1$, counted from the as-of date.
  - Receipts arriving on day $d$: $\ell_k = d + \text{shelf}_c - G - 1$.
- Arrival days $d^\omega_j$ (open PO lines and in-transit shipments) and $d^\omega_{c,s,t}$ (new orders) come from the scenario, §4.

**First-stage variables** (identical in every scenario)
- $x_j \in [0, Q_j]$: quantity kept on open PO line $j\in J$. The reduction is $Q_j - x_j$.
- $z_{c,s,t}\in\{0,1\}$ and $q_{c,s,t}\ge 0$: new order of component $c$ from supplier $s$ on day $t\in T^o$, with $m_c z_{c,s,t} \le q_{c,s,t} \le M_c z_{c,s,t}$. There are 16 × 6 × 14 = 1,344 binaries.

**Second-stage variables** (per scenario $\omega$)
- $y_{p,t}\ge0$: baskets assembled and shipped.
- $B_{p,t}\ge0$: backlog.
- $u_{k,t}\ge0$: units of cohort $k$ used on day $t$, defined only for $f_k\le t\le \min(\ell_k, H-1)$. This window is the ship-life rule.
- $r_k\ge0$: units of cohort $k$ left unused.
- $s_c\ge0$: terminal shortfall.

**Constraints** (for every $\omega$)

$$B_{p,t} = B_{p,t-1} + D_{p,t} - y_{p,t}\qquad (B_{p,-1}=0)$$

$$\sum_{k\in K^\omega_c,\ f_k\le t\le\ell_k} u_{k,t} = \sum_{p} b_{p,c}\, y_{p,t}\qquad \forall c,t$$

$$\sum_{t} u_{k,t} + r_k = N_k + \sum_{j\in J:\ c(j)=c,\ d^\omega_j=f_k} x_j + \sum_{s,\,t'\in T^o:\ d^\omega_{c,s,t'}=f_k} q_{c,s,t'}\qquad \forall k$$

$$\sum_{k\in K^\omega_c:\ \ell_k\ge H-1} r_k + s_c \ge L_c\qquad \forall c$$

Flows that arrive on or after day $H$ create no cohort.

**Cost**
- First stage (deterministic):

  $$F = \sum_{j\in J}\kappa_{c(j)}\big(x_j + \varphi\,(Q_j - x_j)\big) + \sum_{c,s,t}\kappa_c\, q_{c,s,t} + \text{const}$$

  The constant is the value of the PO lines that can no longer be changed.
- Second stage:

  $$C_\omega = \underbrace{\sum_{k:\ \ell_k<H-1}\kappa_c\, r_k}_{\text{waste}} + \underbrace{\sum_{p,t}\rho\,\pi_p B_{p,t}}_{\text{late}} + \underbrace{\sum_p \pi_p B_{p,H-1}}_{\text{lost}} + \underbrace{\sum_c \kappa_c s_c}_{\text{terminal}}$$

**Objective** (Rockafellar-Uryasev CVaR, with $\eta$ free and $\xi_\omega \ge 0$):

$$\min\ F + (1-\lambda)\frac{1}{|\Omega|}\sum_\omega C_\omega + \lambda\Big(\eta + \frac{1}{(1-\alpha)|\Omega|}\sum_\omega \xi_\omega\Big)\quad\text{s.t.}\quad \xi_\omega \ge C_\omega - \eta$$

$F$ is the same in every scenario, so it sits outside the risk term: $\mathrm{CVaR}(F + C) = F + \mathrm{CVaR}(C)$.

Size with 12 scenarios: about 125k columns, 18.5k rows and 1,344 binaries. HiGHS solves it to a 0.1 % relative gap in 3-20 s. The plan is reported after rounding $x$ and $q$ to whole units.

## 6. Evaluation: honest and out-of-sample

- **Holdout:** the scenarios for evaluation draw supplier behaviour from deliveries **Dec 1-11** only. These are unseen by the optimizer. The seeds are different from the in-sample ones.
- **One executor for every policy:**
  - each day, arrivals land;
  - baskets are assembled greedily in order of committed ship date, using lots FEFO with the 21-day guard;
  - the same cost accounting as §5 is applied.
- **Policies:**
  - **Baseline (current practice):** keep every open PO line, plus a daily (s,S) reorder point: if the usable position is below LowerThreshold, order up to UpperThreshold from the supplier with the shortest lead time.
  - **FreshOpt:** the first-stage decisions from §2 (PO reductions + new orders), executed open-loop with no re-planning. This handicaps FreshOpt against a baseline that reacts every day.
- **Reported:**
  - on-time units %;
  - late unit-days, and lost units at the end;
  - waste units and $;
  - net purchase spend;
  - mean cost and CVaR90 of cost;
  - solve time.

## 7. Implementation

| Piece | Where |
|---|---|
| Inputs from SC_Data (REST/SQL, Embedded Python `iris.sql`, or CSV: same code) | `src/python/freshopt/opt/data.py` |
| MILP builder + HiGHS solve | `src/python/freshopt/opt/model.py`: row-wise sparse model passed to `highspy`. 12 scenarios ≈ 125k variables, 1,344 binaries |
| Executor, baselines, evaluation | `src/python/freshopt/opt/simulate.py` |
| CLI | `python -m freshopt.opt plan [--source sco\|csv] [--evaluate 100] [--publish]` |
| In IRIS | `FreshOpt.Opt.Runner` (Embedded Python, `[Language = python]`). REST `POST /api/freshopt/v1/plans/run`. SQL `SELECT FreshOpt_Opt.Runner_RunSQL(12,100)` |
| Stored plans | `FreshOpt.Plan.Run` / `FreshOpt.Plan.Action`. REST `GET /plans/latest`, `GET /plans/:runId`, `POST /plans` |
| Dashboard | "Recommended actions" panel, plus a *Re-run optimizer* button |
| Experiments | `scripts/run_optimizer_experiments.py` → `outputs/opt/experiments.{md,json}` |

## 8. Results (actual, `outputs/opt/experiments.md`, source = live SCO, 2026-12-11)

Evaluation used 200 held-out scenarios. Costs are USD over the 35-day horizon. The CI is a 95 % interval of the paired difference vs the time-phased reorder-point baseline.

| | Baseline: reorder point (all on-order) | Baseline: reorder point (time-phased) | **FreshOpt** (default) | FreshOpt, expected delays only |
|---|---:|---:|---:|---:|
| A: demand = demand plan: cost | 1,238k | 1,201k | **802k** (−400k ± 2k) | 830k |
| A: on time | 67.9 % | 84.6 % | **99.6 %** | 100 % |
| B: demand = order intake: cost | 1,090k | 1,112k | **775k** (−337k ± 3k) | 800k |
| B: on time | 97.1 % | 99.0 % | **100 %** | 100 % |
| Waste of received units (A) | 51.4k | 47.9k | **33.5k** | 34.7k |

What drives the result:
- **Cutting open PO lines.** The plan reduces 40.5k of the 64.7k reducible units, about $274k at cost. Those units would arrive and become unshippable before demand can use them.
- **About 20 timed new orders**, mostly for components whose pipeline lands too late (PART004, PART008, PART003).
- **Waste of stock already on hand:** 37.7k units under FreshOpt (38.0k and 39.6k under the two baselines in outcome A; 35.0k for every policy in outcome B). Most of it is already too close to expiry to use under any policy.

What the experiments show about the "risk-aware" parts, stated plainly:
- **Supplier-delay scenarios (stochastic vs expected-delay plan): helps.** They save about $28k in A and $26k in B, beyond the CI.
- **Robust forecast max(plan, intake): helps when the forecasts disagree.**
  - A plan built on the demand plan alone drops to 87 % on time if demand runs at the intake rate.
  - The robust plan stays at 100 %. It costs $20k more in A and $32k less in B.
  - *Disclosure:* this default was chosen **after** looking at outcome B on the evaluation scenarios.
- **CVaR weight λ: no measurable benefit on this data.**
  - λ = 0, 0.5 and 0.9 differ by less than the noise: 800k / 802k / 809k mean cost, and CVaR90 811k / 812k / 817k.
  - Supplier delays here are short (sd 2-3 days) next to the large pipeline.
  - λ stays at the pre-registered 0.5. It is a configurable option, not a claimed improvement.

Solve time is 3-20 s for 12 scenarios with a 0.1 % MIP gap, inside the 30 s target. Building the model takes under 0.2 s.

## 9. Limitations (open)

- **Open-loop evaluation.** FreshOpt's later orders are not re-planned. In practice it runs daily (rolling horizon), which should only help it. That is not measured.
- **Demand is deterministic within a scenario.** Only supplier timing is random. Demand risk is covered only by the two-outcome stress test and the robust forecast.
- **Assumptions with no data behind them:**
  - shelf life of new receipts;
  - cancellation fee (10 %);
  - late cost (2 %/day);
  - lost-sale cost (= price);
  - no assembly or supplier capacity limits.
- **The model can only cut or place orders**, not move existing PO dates (no reschedule action). PO reductions need supplier agreement.
- **No Dec-4 re-cut backtest.** The data has no mass balance (§1), so past inventory cannot be rebuilt.
- **12 in-sample scenarios.** More scenarios cost solve time. The scenario count was not tuned.
- **Selection on the evaluation set.** The forecast default (see §8) was chosen on the same scenarios used to report results. A fresh holdout would need data after 2026-12-11.
