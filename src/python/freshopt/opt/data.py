"""Optimizer inputs, computed from SC_Data (live SCO) or from the CrunchCo CSVs (same tables, same code).

Everything here is derived from the data; see docs/optimizer.md §1. Day index t = 0 is the as-of date.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from ..mapping import COLUMN_MAP, TABLE_MAP

TABLES = ["products", "suppliers", "BOM", "demandPlan", "inventoryThresholds", "productInventory",
          "purchaseOrders", "purchaseOrderLines", "supplyShipments", "supplyShipmentLines",
          "salesOrders", "salesOrderLines", "salesShipmentLines"]


def tables_from_csv(dataset: Path) -> dict[str, pd.DataFrame]:
    return {t: pd.read_csv(Path(dataset) / f"{t}.csv", dtype=str, keep_default_na=False) for t in TABLES}


def tables_from_sco(client) -> dict[str, pd.DataFrame]:
    """SELECT every mapped SC_Data column under its CSV name, as strings (like the CSV reader)."""
    out = {}
    for t in TABLES:
        cols = [(csv, sco) for csv, sco in COLUMN_MAP[t].items() if sco]
        sql = "SELECT " + ", ".join(f'{sco} AS "{csv}"' for csv, sco in cols) + f" FROM SC_Data.{TABLE_MAP[t]}"
        rows = client.query(sql)
        df = pd.DataFrame(rows, columns=[c for c, _ in cols]) if rows else pd.DataFrame(columns=[c for c, _ in cols])
        for c in df.columns:
            df[c] = df[c].map(_s)
        out[t] = df
    return out


def tables_from_iris() -> dict[str, pd.DataFrame]:
    """Same as tables_from_sco, in-process through Embedded Python (iris.sql)."""
    import iris  # available only inside IRIS
    out = {}
    for t in TABLES:
        cols = [(csv, sco) for csv, sco in COLUMN_MAP[t].items() if sco]
        sql = "SELECT " + ", ".join(sco for _, sco in cols) + f" FROM SC_Data.{TABLE_MAP[t]}"
        rows = [[_s(v) for v in r] for r in iris.sql.exec(sql)]
        out[t] = pd.DataFrame(rows, columns=[c for c, _ in cols])
    return out


def _s(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def _num(s):
    return pd.to_numeric(s.replace("", np.nan), errors="coerce")


def _ts(s: pd.Series) -> pd.Series:
    x = pd.to_datetime(s.replace("", np.nan), errors="coerce", utc=True)
    return x.dt.tz_localize(None)


@dataclass
class Inflow:
    kind: str            # intransit | openpo | (new orders are built in the model)
    ref: str             # shipment line uid or PO line uid
    po: str
    part: str
    supplier: str
    qty: float
    base_day: int        # ETA day (intransit) or requested delivery day (openpo), relative to as-of
    decidable: bool      # open PO line the optimizer may reduce


@dataclass
class Inputs:
    as_of: pd.Timestamp
    horizon: int
    guard: int
    products: list[str]
    parts: list[str]
    suppliers: list[str]
    names: dict[str, str]
    bom: dict[tuple[str, str], float]
    price: dict[str, float]            # finished-good unit price (sales order lines)
    cost: dict[str, float]             # component unit cost (purchase order lines)
    lower: dict[str, float]
    upper: dict[str, float]
    shelf: dict[str, int]              # assumed shelf life (days) of a fresh receipt
    lead: dict[tuple[str, str], int]   # median requested lead time (supplier, part), days
    moq: dict[str, float]
    max_line: dict[str, float]
    onhand: list[tuple[str, str, int, float]]   # (part, lot uid, last usable day, qty)  usable on t <= last
    sunk: dict[str, float]                       # units already unshippable at t=0
    demand: np.ndarray                           # [product, day] units due (booked + forecast)
    booked: np.ndarray                           # [product, day] booked part of demand
    inflows: list[Inflow]
    late_insample: dict[str, np.ndarray]         # supplier -> delivered lateness vs requested (days)
    late_holdout: dict[str, np.ndarray]
    eta_insample: dict[str, np.ndarray]          # supplier -> delivered minus ETA (days)
    eta_holdout: dict[str, np.ndarray]
    notes: list[str] = field(default_factory=list)

    def last_usable(self, arrival_day: int, part: str) -> int:
        """A receipt arriving on day τ expires τ + shelf; usable while expiry > t + guard."""
        return arrival_day + self.shelf[part] - self.guard - 1


def build_inputs(T: dict[str, pd.DataFrame], as_of="2026-12-11", horizon=35, guard=21,
                 split="2026-12-01", location="LOC-WARE-001", forecast="max") -> Inputs:
    as_of = pd.Timestamp(as_of).normalize()
    day = lambda ts: (ts.dt.normalize() - as_of).dt.days  # noqa: E731
    notes = []

    prod = T["products"]
    products = sorted(prod.loc[prod.Type == "Product", "ID"])
    parts = sorted(prod.loc[prod.Type == "Part", "ID"])
    suppliers = sorted(T["suppliers"].ID)
    names = dict(zip(prod.ID, prod.Name)) | dict(zip(T["suppliers"].ID, T["suppliers"].Name))

    bom_df = T["BOM"].assign(q=lambda d: _num(d.Quantity))
    if (bom_df["Is Alternate"].str.upper().isin(["YES", "TRUE", "1"])).any():
        notes.append("BOM alternates present but not modelled")
    bom = {(r.ProductId, r.ItemId): float(r.q) for r in bom_df.itertuples()}

    sol = T["salesOrderLines"].assign(q=lambda d: _num(d.Quantity), v=lambda d: _num(d.Value))
    price = (sol.v / sol.q).groupby(sol.ProductId).median().to_dict()
    pol = T["purchaseOrderLines"].assign(q=lambda d: _num(d.Quantity), v=lambda d: _num(d.Value))
    cost = (pol.v / pol.q).groupby(pol.ProductId).median().to_dict()
    moq = pol.groupby("ProductId").q.min().to_dict()
    max_line = pol.groupby("ProductId").q.max().to_dict()

    th = T["inventoryThresholds"]
    th = th[th.LocationId == location]
    lower = dict(zip(th.ProductId, _num(th.LowerThreshold)))
    upper = dict(zip(th.ProductId, _num(th.UpperThreshold)))

    # on-hand lots -> last usable day (Task 2 rule: usable on day t iff expiry > as_of + t + guard)
    inv = T["productInventory"]
    inv = inv[inv.LocationId == location].assign(q=lambda d: _num(d.Quantity), exp=lambda d: _ts(d.ExpirationDate))
    inv = inv[inv.q > 0]
    rem_days = (inv.exp - as_of).dt.total_seconds() / 86400
    inv = inv.assign(rem=rem_days, last=np.ceil(rem_days - guard).astype(int) - 1)
    shelf = {p: int(math.ceil(inv.loc[inv.ProductId == p, "rem"].max())) for p in parts}
    notes.append("fresh-receipt shelf life = largest remaining life among current lots of the part (assumption)")
    onhand = [(r.ProductId, r.id, int(r.last), float(r.q)) for r in inv.itertuples() if r.last >= 0]
    sunk = inv[inv["last"] < 0].groupby("ProductId").q.sum().to_dict()

    # purchase orders and shipments
    po = T["purchaseOrders"].assign(placed=lambda d: _ts(d.PlacedDate), req=lambda d: _ts(d.RequestedDeliveryDate))
    ss = T["supplyShipments"].assign(eta=lambda d: _ts(d.ETA), dlv=lambda d: _ts(d.DeliveryDate),
                                     reqd=lambda d: _ts(d.RequestedDeliveryDate))
    ssl = T["supplyShipmentLines"].assign(q=lambda d: _num(d.Quantity))

    # lead time: requested delivery - placed, median per (supplier, part)
    x = pol.merge(po[["ID", "SupplierId", "placed", "req"]], left_on="OrderId", right_on="ID", suffixes=("", "_po"))
    lt = ((x.req - x.placed).dt.days).groupby([x.SupplierId, x.ProductId]).median()
    lead = {(s, p): int(round(lt.get((s, p), lt.groupby(level=0).median().get(s, 7)))) for s in suppliers for p in parts}

    # lateness distributions (delivered shipments), split in time for an honest holdout
    d = ss[ss.Status == "Delivered"].dropna(subset=["dlv"])
    d = d.assign(late=(d.dlv.dt.normalize() - d.reqd.dt.normalize()).dt.days,
                 etaerr=(d.dlv.dt.normalize() - d.eta.dt.normalize()).dt.days)
    cut = pd.Timestamp(split)
    ins, hold = d[d.dlv < cut], d[d.dlv >= cut]
    dist = lambda df, col: {s: df.loc[df.SupplierId == s, col].to_numpy(float) for s in suppliers}  # noqa: E731
    late_in, late_out, eta_in, eta_out = dist(ins, "late"), dist(hold, "late"), dist(ins, "etaerr"), dist(hold, "etaerr")
    for s in suppliers:  # fall back to all deliveries if a supplier has no history on one side of the split
        for a, b in ((late_in, "late"), (late_out, "late"), (eta_in, "etaerr"), (eta_out, "etaerr")):
            if len(a[s]) == 0:
                a[s] = d.loc[d.SupplierId == s, b].to_numpy(float)

    # inflows: in-transit shipment lines + unshipped remainder of open PO lines
    inflows: list[Inflow] = []
    intr = ss[ss.Status == "Shipped"].merge(ssl, left_on="ID", right_on="ShipmentId", suffixes=("_s", ""))
    for r in intr.itertuples():
        inflows.append(Inflow("intransit", r.ID, r.OrderId, r.ProductId, r.SupplierId, float(r.q),
                              int((r.eta.normalize() - as_of).days), False))
    shipped = ssl.groupby("OrderLineId").q.sum()
    open_po = po[po.Status.isin(["Open", "PartialShip"])]
    pl = pol[pol.OrderId.isin(open_po.ID)].merge(open_po[["ID", "SupplierId", "req"]], left_on="OrderId",
                                                  right_on="ID", suffixes=("", "_po"))
    pl = pl.assign(rem=(pl.q - pl.ID.map(shipped).fillna(0)).clip(lower=0))
    for r in pl[pl.rem > 0].itertuples():
        inflows.append(Inflow("openpo", r.ID, r.OrderId, r.ProductId, r.SupplierId, float(r.rem),
                              int((r.req.normalize() - as_of).days), False))

    # demand: booked open quantity by committed ship date + unbooked forecast
    so = T["salesOrders"].assign(commit=lambda d: _ts(d.CommittedShipDate), placed=lambda d: _ts(d.PlacedDate))
    sh = T["salesShipmentLines"].assign(q=lambda d: _num(d.Quantity)).groupby("OrderLineId").q.sum()
    sol = sol.assign(open=(sol.q - sol.ID.map(sh).fillna(0)).clip(lower=0))
    sol = sol.merge(so[["ID", "commit", "placed"]], left_on="OrderId", right_on="ID", suffixes=("", "_so"))
    P = {p: i for i, p in enumerate(products)}
    booked = np.zeros((len(products), horizon))
    o = sol[sol.open > 0]
    for r in o.itertuples():
        t = max(0, int((r.commit.normalize() - as_of).days))
        if t < horizon:
            booked[P[r.ProductId], t] += r.open
    # daily forecast rate: demand plan rows where they exist, else trailing 14-day order intake
    rate = np.full((len(products), horizon), np.nan)
    dp = T["demandPlan"].assign(start=lambda d: _ts(d.StartDate), q=lambda d: _num(d.Quantity),
                                n=lambda d: _num(d.PeriodLength))
    for r in dp[dp.Location == location].itertuples():
        t0 = int((r.start.normalize() - as_of).days)
        for t in range(max(0, t0), min(horizon, t0 + int(r.n))):
            rate[P[r.Product], t] = r.q / r.n
    recent = sol[(sol.placed > as_of - pd.Timedelta(days=14)) & (sol.placed <= as_of + pd.Timedelta(hours=23, minutes=59))]
    intake = recent.groupby("ProductId").q.sum().reindex(products).fillna(0).to_numpy() / 14
    filled = int(np.isnan(rate).sum())
    if forecast == "intake":
        rate = np.repeat(intake[:, None], horizon, axis=1)
        notes.append("forecast: 14-day order-intake rate for every product-day")
    elif forecast == "max":
        rate = np.fmax(rate, intake[:, None])
        notes.append("forecast: max(demand plan, 14-day order-intake rate) per product-day (robust to forecast disagreement)")
    else:
        rate = np.where(np.isnan(rate), intake[:, None], rate)
        notes.append(f"forecast: demand plan where present; {filled} of {rate.size} product-days use the 14-day order-intake rate")
    demand = booked.copy()
    for w in range(0, horizon, 7):
        sl = slice(w, min(horizon, w + 7))
        extra = np.clip(rate[:, sl].sum(axis=1) - booked[:, sl].sum(axis=1), 0, None)
        demand[:, sl] += extra[:, None] / (sl.stop - sl.start)

    return Inputs(as_of, horizon, guard, products, parts, suppliers, names, bom, price, cost, lower, upper, shelf,
                  lead, moq, max_line, onhand, sunk, demand, booked, inflows, late_in, late_out, eta_in, eta_out, notes)


def mark_decidable(I: Inputs, cancel_notice_days: int) -> None:
    for f in I.inflows:
        f.decidable = f.kind == "openpo" and cancel_notice_days <= f.base_day < I.horizon
