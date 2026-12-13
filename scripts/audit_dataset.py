#!/usr/bin/env python3
"""FreshOpt Phase 0 - reproducible audit of the official CrunchCo dataset.

Usage:
    python scripts/audit_dataset.py --dataset <dir with the 17 CSVs> --out outputs/eda \
        [--cutoff "2026-12-11 23:59:59"] [--shelf-guard-days 21]

Everything is computed from the CSVs; nothing is hard-coded except the business
rules passed as arguments. Outputs (CSV/JSON/PNG/MD) land in --out.

Leakage policy: the snapshot is "as of" end of day 2026-12-11. Any *event* timestamp
(actual delivery, ship date, order placed) later than the cutoff would be future
information; the audit counts such values instead of silently using them. Planned
dates (requested / committed / ETA / forecast periods) may legitimately lie after
the cutoff because they were known at the snapshot.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

# ---------------------------------------------------------------------------
# Declared model: primary keys, foreign keys, and column roles.
# These are hypotheses that the audit *verifies* (see pk_fk_checks.csv).
# ---------------------------------------------------------------------------
PRIMARY_KEYS = {
    "BOM": ["bomid"],
    "carriers": ["ID"],
    "customers": ["ID"],
    "demandPlan": ["ID"],
    "inventoryThresholds": ["id"],
    "locations": ["ID"],
    "productInventory": ["id"],
    "products": ["ID"],
    "purchaseOrderLines": ["ID"],
    "purchaseOrders": ["ID"],
    "salesOrderLines": ["ID"],
    "salesOrders": ["ID"],
    "salesShipmentLines": ["ID"],
    "salesShipments": ["ID"],
    "suppliers": ["ID"],
    "supplyShipmentLines": ["ID"],
    "supplyShipments": ["ID"],
}

# (child_table, child_col, parent_table, parent_col)
FOREIGN_KEYS = [
    ("BOM", "ProductId", "products", "ID"),
    ("BOM", "ItemId", "products", "ID"),
    ("customers", "PrimaryLocation", "locations", "ID"),
    ("suppliers", "PrimaryLocation", "locations", "ID"),
    ("demandPlan", "Product", "products", "ID"),
    ("demandPlan", "Location", "locations", "ID"),
    ("inventoryThresholds", "LocationId", "locations", "ID"),
    ("inventoryThresholds", "ProductId", "products", "ID"),
    ("productInventory", "LocationId", "locations", "ID"),
    ("productInventory", "ProductId", "products", "ID"),
    ("purchaseOrders", "SupplierId", "suppliers", "ID"),
    ("purchaseOrders", "ShipTo", "locations", "ID"),
    ("purchaseOrderLines", "OrderId", "purchaseOrders", "ID"),
    ("purchaseOrderLines", "ProductId", "products", "ID"),
    ("supplyShipments", "SupplierId", "suppliers", "ID"),
    ("supplyShipments", "CarrierID", "carriers", "ID"),
    ("supplyShipments", "OriginId", "locations", "ID"),
    ("supplyShipments", "DestinationId", "locations", "ID"),
    ("supplyShipmentLines", "ShipmentId", "supplyShipments", "ID"),
    ("supplyShipmentLines", "OrderLineId", "purchaseOrderLines", "ID"),
    ("supplyShipmentLines", "OrderId", "purchaseOrders", "ID"),
    ("supplyShipmentLines", "ProductId", "products", "ID"),
    ("salesOrders", "CustomerId", "customers", "ID"),
    ("salesOrders", "ShipTo", "locations", "ID"),
    ("salesOrderLines", "OrderId", "salesOrders", "ID"),
    ("salesOrderLines", "ProductId", "products", "ID"),
    ("salesShipments", "CustomerId", "customers", "ID"),
    ("salesShipments", "CarrierID", "carriers", "ID"),
    ("salesShipments", "OriginId", "locations", "ID"),
    ("salesShipments", "DestinationId", "locations", "ID"),
    ("salesShipmentLines", "ShipmentId", "salesShipments", "ID"),
    ("salesShipmentLines", "OrderLineId", "salesOrderLines", "ID"),
    ("salesShipmentLines", "OrderId", "salesOrders", "ID"),
    ("salesShipmentLines", "ProductId", "products", "ID"),
]

# Event timestamps (must be <= cutoff) vs planned timestamps (may be > cutoff).
EVENT_DATES = {
    "purchaseOrders": ["PlacedDate"],
    "salesOrders": ["PlacedDate"],
    "supplyShipments": ["ShipDate", "DeliveryDate"],
    "salesShipments": ["ShipDate", "DeliveryDate"],
}
PLANNED_DATES = {
    "purchaseOrders": ["RequestShipDate", "RequestedDeliveryDate"],
    "salesOrders": ["RequestShipDate", "RequestedDeliveryDate", "CommittedShipDate", "CommittedDeliveryDate"],
    "supplyShipments": ["ETA", "RequestedDeliveryDate", "CommittedDeliveryDate"],
    "salesShipments": ["ETA", "RequestedDeliveryDate", "CommittedDeliveryDate"],
    "demandPlan": ["StartDate"],
    "productInventory": ["ExpirationDate"],
}

# Units: inferred from column semantics + UoM/currency columns in the data.
UNITS = {
    "Quantity": "units (see UoM column; 'Each' everywhere)",
    "OrderValue": "USD (ValueCurrency)",
    "Value": "USD (Currency)",
    "UpperThreshold": "units (Each)",
    "LowerThreshold": "units (Each)",
    "PeriodLength": "days",
}


# ---------------------------------------------------------------------------
# Loading and generic profiling
# ---------------------------------------------------------------------------
def load_dataset(dataset_dir: Path) -> dict[str, pd.DataFrame]:
    """Read every CSV as strings (no NA coercion) so the audit sees raw values."""
    tables = {}
    for f in sorted(Path(dataset_dir).glob("*.csv")):
        tables[f.stem] = pd.read_csv(f, dtype=str, keep_default_na=False)
    missing = set(PRIMARY_KEYS) - set(tables)
    if missing:
        raise FileNotFoundError(f"dataset is missing tables: {sorted(missing)}")
    return tables


def infer_type(values: pd.Series) -> str:
    v = values[values != ""]
    if v.empty:
        return "empty"
    if pd.to_numeric(v, errors="coerce").notna().all():
        num = pd.to_numeric(v)
        return "integer" if (num % 1 == 0).all() and not v.str.contains(r"\.").any() else "decimal"
    if v.str.match(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$").all():
        return "datetime"
    if v.str.match(r"^\d{4}-\d{2}-\d{2}$").all():
        return "date"
    if v.str.match(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}(-\d+)?$").all():
        return "uuid-string"
    return "string"


def profile_columns(tables: dict[str, pd.DataFrame]) -> pd.DataFrame:
    rows = []
    for t, df in tables.items():
        for pos, c in enumerate(df.columns, 1):
            s = df[c]
            typ = infer_type(s)
            nonempty = s[s != ""]
            if typ in ("integer", "decimal"):
                num = pd.to_numeric(nonempty)
                mn, mx = (num.min(), num.max()) if len(num) else ("", "")
            else:
                mn, mx = (nonempty.min(), nonempty.max()) if len(nonempty) else ("", "")
            top = s.value_counts().head(5)
            rows.append({
                "table": t, "pos": pos, "column": c, "inferred_type": typ,
                "rows": len(df), "empty": int((s == "").sum()),
                "empty_pct": round(100 * (s == "").mean(), 2),
                "distinct": int(s.nunique()), "min": mn, "max": mx,
                "unit": UNITS.get(c, ""),
                "top_values": "; ".join(f"{k}={v}" for k, v in top.items()) if s.nunique() <= 20 else "",
            })
    return pd.DataFrame(rows)


def check_keys(tables: dict[str, pd.DataFrame]) -> pd.DataFrame:
    rows = []
    for t, cols in PRIMARY_KEYS.items():
        df = tables[t]
        dup = int(df.duplicated(cols).sum())
        empty = int((df[cols] == "").any(axis=1).sum())
        rows.append({"check": "PK", "table": t, "column": "+".join(cols), "parent": "",
                     "rows_checked": len(df), "violations": dup + empty,
                     "detail": f"duplicates={dup}, empty={empty}"})
    for ct, cc, pt, pc in FOREIGN_KEYS:
        child = tables[ct][cc]
        nonempty = child[child != ""]
        orphans = nonempty[~nonempty.isin(set(tables[pt][pc]))]
        rows.append({"check": "FK", "table": ct, "column": cc, "parent": f"{pt}.{pc}",
                     "rows_checked": len(nonempty), "violations": int(len(orphans)),
                     "detail": f"empty={int((child == '').sum())}; sample orphans={list(orphans.unique()[:3])}"})
    return pd.DataFrame(rows)


def leakage_check(tables: dict[str, pd.DataFrame], cutoff: pd.Timestamp) -> pd.DataFrame:
    rows = []
    for kind, spec in (("event", EVENT_DATES), ("planned", PLANNED_DATES)):
        for t, cols in spec.items():
            for c in cols:
                d = pd.to_datetime(tables[t][c].replace("", np.nan))
                rows.append({"table": t, "column": c, "kind": kind,
                             "non_null": int(d.notna().sum()),
                             "after_cutoff": int((d > cutoff).sum()),
                             "min": d.min(), "max": d.max(),
                             "leak": bool(kind == "event" and (d > cutoff).any())})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Domain analyses
# ---------------------------------------------------------------------------
def _num(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s.replace("", np.nan))


def _dt(s: pd.Series) -> pd.Series:
    return pd.to_datetime(s.replace("", np.nan))


def supply_shipments_enriched(tables, cutoff) -> pd.DataFrame:
    """One row per supply shipment with lateness flags (vs committed and requested dates).

    Delivered: late_days = DeliveryDate - CommittedDeliveryDate (in whole days).
    In transit at cutoff: outcome is censored; it is 'already_late' if the committed
    date has passed, otherwise 'pending'.
    """
    ss = tables["supplyShipments"].copy()
    for c in ["ShipDate", "ETA", "DeliveryDate", "RequestedDeliveryDate", "CommittedDeliveryDate"]:
        ss[c] = _dt(ss[c])
    lines = tables["supplyShipmentLines"]
    po_of = lines.groupby("ShipmentId")["OrderId"].first()
    ss["PurchaseOrderId"] = ss["ID"].map(po_of)
    ss["delivered"] = ss["DeliveryDate"].notna()
    ss["late_vs_committed_days"] = (ss["DeliveryDate"] - ss["CommittedDeliveryDate"]).dt.days
    ss["late_vs_requested_days"] = (ss["DeliveryDate"] - ss["RequestedDeliveryDate"]).dt.days
    ss["transit_days"] = (ss["DeliveryDate"] - ss["ShipDate"]).dt.days
    ss["eta_error_days"] = (ss["DeliveryDate"] - ss["ETA"]).dt.days

    def outcome(r):
        if r.delivered:
            return "on_time" if r.late_vs_committed_days <= 0 else "late"
        return "in_transit_already_late" if r.CommittedDeliveryDate < cutoff else "in_transit_pending"

    ss["outcome_vs_committed"] = ss.apply(outcome, axis=1)
    ss["on_time_vs_requested"] = np.where(ss["delivered"], ss["late_vs_requested_days"] <= 0, np.nan)
    return ss


def supplier_otd(ss: pd.DataFrame, suppliers: pd.DataFrame) -> pd.DataFrame:
    g = ss.groupby("SupplierId")
    out = pd.DataFrame({
        "shipments": g.size(),
        "delivered": g["delivered"].sum(),
        "on_time_vs_committed": g["outcome_vs_committed"].apply(lambda s: (s == "on_time").sum()),
        "late_vs_committed": g["outcome_vs_committed"].apply(lambda s: (s == "late").sum()),
        "in_transit_already_late": g["outcome_vs_committed"].apply(lambda s: (s == "in_transit_already_late").sum()),
        "in_transit_pending": g["outcome_vs_committed"].apply(lambda s: (s == "in_transit_pending").sum()),
        "on_time_vs_requested": g["on_time_vs_requested"].sum(),
        "mean_late_days_when_late": g["late_vs_committed_days"].apply(lambda s: s[s > 0].mean()),
        "p90_late_vs_committed_days": g["late_vs_committed_days"].quantile(0.9),
        "mean_transit_days": g["transit_days"].mean(),
        "mean_eta_error_days": g["eta_error_days"].mean(),
    })
    out["otd_pct_vs_committed"] = 100 * out["on_time_vs_committed"] / out["delivered"]
    out["otd_pct_vs_requested"] = 100 * out["on_time_vs_requested"] / out["delivered"]
    out = out.join(suppliers.set_index("ID")[["Name", "Type"]])
    return out.reset_index().round(2)


def po_reconciliation(tables) -> pd.DataFrame:
    """Ordered vs shipped quantity per PO line, joined to PO header status."""
    pol = tables["purchaseOrderLines"].copy()
    pol["Quantity"] = _num(pol["Quantity"])
    spl = tables["supplyShipmentLines"].copy()
    spl["Quantity"] = _num(spl["Quantity"])
    shipped = spl.groupby("OrderLineId")["Quantity"].sum()
    nship = spl.groupby("OrderLineId")["ShipmentId"].nunique()
    pol["shipped_qty"] = pol["ID"].map(shipped).fillna(0)
    pol["shipment_lines"] = pol["ID"].map(nship).fillna(0).astype(int)
    pol["fill_ratio"] = pol["shipped_qty"] / pol["Quantity"]
    po = tables["purchaseOrders"][["ID", "Status", "SupplierId", "PlacedDate", "RequestedDeliveryDate"]]
    return pol.merge(po.rename(columns={"ID": "OrderId", "Status": "POStatus"}), on="OrderId", how="left")


def so_reconciliation(tables, cutoff) -> tuple[pd.DataFrame, pd.DataFrame]:
    sol = tables["salesOrderLines"].copy()
    sol["Quantity"] = _num(sol["Quantity"])
    sol["Value"] = _num(sol["Value"])
    ssl = tables["salesShipmentLines"].copy()
    ssl["Quantity"] = _num(ssl["Quantity"])
    sol["shipped_qty"] = sol["ID"].map(ssl.groupby("OrderLineId")["Quantity"].sum()).fillna(0)
    sol["open_qty"] = (sol["Quantity"] - sol["shipped_qty"]).clip(lower=0)
    so = tables["salesOrders"].copy()
    for c in ["PlacedDate", "RequestShipDate", "RequestedDeliveryDate", "CommittedShipDate", "CommittedDeliveryDate"]:
        so[c] = _dt(so[c])
    agg = sol.groupby("OrderId").agg(lines=("ID", "size"), qty=("Quantity", "sum"),
                                     shipped=("shipped_qty", "sum"), open_qty=("open_qty", "sum"),
                                     line_value=("Value", "sum"))
    so = so.merge(agg, left_on="ID", right_index=True, how="left")
    so["OrderValue"] = _num(so["OrderValue"])
    # Late = still has open quantity and its committed ship date has passed at cutoff.
    today = cutoff.normalize()
    so["late_open_vs_committed_ship"] = (so["open_qty"] > 0) & (so["CommittedShipDate"] < today)
    so["late_open_vs_requested_ship"] = (so["open_qty"] > 0) & (so["RequestShipDate"] < today)
    return sol, so


def sales_shipment_lateness(tables) -> pd.DataFrame:
    sh = tables["salesShipments"].copy()
    for c in ["ShipDate", "ETA", "DeliveryDate", "RequestedDeliveryDate", "CommittedDeliveryDate"]:
        sh[c] = _dt(sh[c])
    sh["late_vs_committed_days"] = (sh["DeliveryDate"] - sh["CommittedDeliveryDate"]).dt.days
    return sh


def inventory_lots(tables, cutoff, guard_days) -> pd.DataFrame:
    inv = tables["productInventory"].copy()
    inv["Quantity"] = _num(inv["Quantity"])
    inv["ExpirationDate"] = _dt(inv["ExpirationDate"])
    today = cutoff.normalize()
    inv["days_to_expiry"] = (inv["ExpirationDate"] - today).dt.total_seconds() / 86400
    bins = [-np.inf, 0, guard_days, 60, 180, 365, np.inf]
    labels = ["expired", f"0-{guard_days}d (too soon to ship)", f"{guard_days}-60d", "60-180d", "180-365d", ">365d"]
    inv["expiry_bucket"] = pd.cut(inv["days_to_expiry"], bins=bins, labels=labels, right=True)
    inv["shippable"] = (inv["days_to_expiry"] > guard_days) & (inv["Quantity"] > 0)
    names = tables["products"].set_index("ID")[["Name", "Category"]]
    return inv.join(names, on="ProductId")


def next_expiring_lot(inv: pd.DataFrame, item: str) -> pd.Series | None:
    """Reference implementation of Task 2 logic (FEFO with a ship-life guard)."""
    c = inv[(inv["ProductId"] == item) & inv["shippable"]]
    if c.empty:
        return None
    return c.sort_values(["ExpirationDate", "id"]).iloc[0]


def bom_explosion(tables) -> pd.DataFrame:
    """Weekly component requirement implied by the finished-basket demand plan."""
    dp = tables["demandPlan"].copy()
    dp["StartDate"] = _dt(dp["StartDate"])
    dp["PeriodLength"] = _num(dp["PeriodLength"])
    dp["Quantity"] = _num(dp["Quantity"])
    dp["daily"] = dp["Quantity"] / dp["PeriodLength"]
    bom = tables["BOM"].copy()
    bom["Quantity"] = _num(bom["Quantity"])
    # Expand each plan row to days, then roll up to ISO weeks starting Monday.
    days = []
    for r in dp.itertuples():
        for k in range(int(r.PeriodLength)):
            days.append((r.Product, r.StartDate.normalize() + pd.Timedelta(days=k), r.daily))
    daily = pd.DataFrame(days, columns=["ProductId", "date", "qty"])
    req = daily.merge(bom[["ProductId", "ItemId", "Quantity"]], on="ProductId")
    req["component_qty"] = req["qty"] * req["Quantity"]
    req["week"] = req["date"] - pd.to_timedelta(req["date"].dt.weekday, unit="D")
    return req.groupby(["ItemId", "week"])["component_qty"].sum().reset_index()


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def run(dataset: Path, out: Path, cutoff: pd.Timestamp, guard_days: int) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    T = load_dataset(dataset)
    summary: dict = {"cutoff": str(cutoff), "shelf_guard_days": guard_days,
                     "row_counts": {t: len(df) for t, df in T.items()}}

    prof = profile_columns(T)
    prof.to_csv(out / "column_profile.csv", index=False)
    keys = check_keys(T)
    keys.to_csv(out / "pk_fk_checks.csv", index=False)
    summary["pk_fk_violations"] = keys.loc[keys.violations > 0, ["check", "table", "column", "violations", "detail"]].to_dict("records")
    leak = leakage_check(T, cutoff)
    leak.to_csv(out / "leakage_check.csv", index=False)
    summary["leakage_event_columns_after_cutoff"] = leak.loc[leak.leak, ["table", "column", "after_cutoff"]].to_dict("records")

    # Products & BOM
    prods = T["products"]
    summary["products"] = {"finished": int((prods.Type == "Product").sum()), "parts": int((prods.Type == "Part").sum())}
    bom = T["BOM"]
    summary["bom"] = {"rows": len(bom), "alternates": int((bom["Is Alternate"] != "NO").sum()),
                      "with_parent_item": int((bom["Parent Item Id"] != "").sum()),
                      "parts_never_in_bom": sorted(set(prods.loc[prods.Type == "Part", "ID"]) - set(bom.ItemId))}

    # Purchase orders <-> supply shipments
    pol = po_reconciliation(T)
    pol.to_csv(out / "po_line_reconciliation.csv", index=False)
    fill = pol.groupby("POStatus")["fill_ratio"].describe()[["count", "mean", "min", "max"]].round(3)
    fill.to_csv(out / "po_fill_by_status.csv")
    spl = T["supplyShipmentLines"]
    ss = supply_shipments_enriched(T, cutoff)
    ss.to_csv(out / "supply_shipments_enriched.csv", index=False)
    sup_hdr = ss.set_index("ID")["SupplierId"]
    po_sup = T["purchaseOrders"].set_index("ID")["SupplierId"]
    summary["po_shipment_linkage"] = {
        "shipment_header_has_po_column": "PurchaseOrder" in T["supplyShipments"].columns,
        "pos_per_shipment": spl.groupby("ShipmentId")["OrderId"].nunique().value_counts().to_dict(),
        "shipments_per_po": spl.groupby("OrderId")["ShipmentId"].nunique().value_counts().to_dict(),
        "pos_without_any_shipment": int((~T["purchaseOrders"].ID.isin(spl.OrderId)).sum()),
        "po_status_of_pos_without_shipment": T["purchaseOrders"].loc[~T["purchaseOrders"].ID.isin(spl.OrderId), "Status"].value_counts().to_dict(),
        "shipment_supplier_matches_po_supplier_pct": round(100 * float((spl.ShipmentId.map(sup_hdr) == spl.OrderId.map(po_sup)).mean()), 2),
        "po_lines_with_zero_qty_shipment_line": int(_num(spl.Quantity).eq(0).sum()),
        "fill_ratio_by_po_status": fill.reset_index().to_dict("records"),
    }
    otd = supplier_otd(ss, T["suppliers"])
    otd.to_csv(out / "supplier_otd.csv", index=False)
    summary["supplier_otd_overall"] = {
        "delivered": int(ss.delivered.sum()), "in_transit": int((~ss.delivered).sum()),
        "otd_pct_vs_committed": round(100 * float((ss.outcome_vs_committed == "on_time").sum() / ss.delivered.sum()), 2),
        "otd_pct_vs_requested": round(100 * float(np.nansum(ss.on_time_vs_requested) / ss.delivered.sum()), 2),
        "late_days_distribution_vs_committed": ss.late_vs_committed_days.value_counts().sort_index().to_dict(),
    }

    # Sales orders
    sol, so = so_reconciliation(T, cutoff)
    so.to_csv(out / "sales_orders_enriched.csv", index=False)
    summary["sales"] = {
        "orders_by_status": so.Status.value_counts().to_dict(),
        "lines_qty_values": sol.Quantity.value_counts().to_dict(),
        "order_value_equals_line_sum_pct": round(100 * float((so.OrderValue.round(2) == so.line_value.round(2)).mean()), 2),
        "open_qty_by_status": so.groupby("Status").open_qty.sum().to_dict(),
        "late_open_orders_vs_committed_ship": int(so.late_open_vs_committed_ship.sum()),
        "late_open_orders_vs_requested_ship": int(so.late_open_vs_requested_ship.sum()),
        "unit_price_by_product": sol.groupby("ProductId").Value.agg(lambda s: sorted(s.unique().tolist())).to_dict(),
        "revenue_by_product_all_orders": sol.groupby("ProductId").Value.sum().round(2).to_dict(),
        "zero_qty_sales_shipment_lines": int(_num(T["salesShipmentLines"].Quantity).eq(0).sum()),
    }
    sh = sales_shipment_lateness(T)
    d = sh.dropna(subset=["DeliveryDate"])
    summary["sales_shipments"] = {"delivered": len(d), "in_transit": int(sh.DeliveryDate.isna().sum()),
                                  "on_time_pct_vs_committed": round(100 * float((d.late_vs_committed_days <= 0).mean()), 2)}

    # Inventory
    inv = inventory_lots(T, cutoff, guard_days)
    inv.to_csv(out / "inventory_lots.csv", index=False)
    by_part = inv.groupby("ProductId").agg(lots=("id", "size"), on_hand=("Quantity", "sum"),
                                           shippable_qty=("Quantity", lambda q: q[inv.loc[q.index, "shippable"]].sum()),
                                           expired_qty=("Quantity", lambda q: q[inv.loc[q.index, "days_to_expiry"] <= 0].sum()),
                                           earliest_expiry=("ExpirationDate", "min"))
    thr = T["inventoryThresholds"].copy()
    thr[["UpperThreshold", "LowerThreshold"]] = thr[["UpperThreshold", "LowerThreshold"]].apply(_num)
    by_part = by_part.join(thr.set_index("ProductId")[["LowerThreshold", "UpperThreshold"]])
    by_part["below_lower_threshold"] = by_part["shippable_qty"] < by_part["LowerThreshold"]
    by_part.to_csv(out / "inventory_by_part.csv")
    tot = inv.Quantity.sum()
    summary["inventory"] = {
        "lots": len(inv), "zero_qty_lots": int((inv.Quantity == 0).sum()),
        "non_integer_qty_lots": int((inv.Quantity % 1 != 0).sum()),
        "products_with_inventory": sorted(inv.ProductId.unique().tolist()),
        "finished_goods_inventory_rows": int(inv.ProductId.str.startswith("PROD").sum()),
        "has_lot_number_column": "LotNumber" in T["productInventory"].columns,
        "total_on_hand": float(tot),
        "qty_by_expiry_bucket": inv.groupby("expiry_bucket", observed=False).Quantity.sum().to_dict(),
        "pct_qty_expired_or_within_guard": round(100 * float(inv.loc[inv.days_to_expiry <= guard_days, "Quantity"].sum() / tot), 2),
        "parts_below_lower_threshold_shippable": by_part.index[by_part.below_lower_threshold].tolist(),
        "thresholds_without_inventory": sorted(set(thr.ProductId) - set(inv.ProductId)),
    }
    fefo = []
    for p in sorted(T["products"].loc[T["products"].Type == "Part", "ID"]):
        lot = next_expiring_lot(inv, p)
        fefo.append({"item": p, "lot_id": None if lot is None else lot["id"],
                     "expiration": None if lot is None else str(lot["ExpirationDate"]),
                     "qty": None if lot is None else float(lot["Quantity"])})
    pd.DataFrame(fefo).to_csv(out / "task2_reference_next_expiring_lot.csv", index=False)

    # Demand plan
    dp = T["demandPlan"].copy()
    dp["StartDate"] = _dt(dp.StartDate)
    dp["PeriodLength"] = _num(dp.PeriodLength)
    dp["Quantity"] = _num(dp.Quantity)
    dp["EndDate"] = dp.StartDate + pd.to_timedelta(dp.PeriodLength, unit="D")
    overlaps = 0
    for _, g in dp.sort_values("StartDate").groupby("Product"):
        overlaps += int((g.StartDate.iloc[1:].values < g.EndDate.iloc[:-1].values).sum())
    summary["demand_plan"] = {
        "period_lengths": dp.PeriodLength.value_counts().to_dict(),
        "products_covered": sorted(dp.Product.unique()),
        "coverage_by_product": dp.groupby("Product").agg(start=("StartDate", "min"), end=("EndDate", "max")).astype(str).to_dict("index"),
        "overlapping_periods": overlaps,
        "periods_starting_before_cutoff": int((dp.StartDate <= cutoff).sum()),
    }
    # Plan vs actual orders over the overlap window (forecast quality signal).
    sol_d = sol.merge(so[["ID", "PlacedDate"]].rename(columns={"ID": "OrderId"}), on="OrderId")
    rows = []
    for r in dp.itertuples():
        lo, hi = r.StartDate.normalize(), r.EndDate.normalize()
        hi_obs = min(hi, cutoff.normalize() + pd.Timedelta(days=1))
        if lo >= hi_obs:
            continue
        act = sol_d[(sol_d.ProductId == r.Product) & (sol_d.PlacedDate >= lo) & (sol_d.PlacedDate < hi_obs)].Quantity.sum()
        frac = (hi_obs - lo).days / r.PeriodLength
        rows.append({"product": r.Product, "start": lo.date(), "days_observed": (hi_obs - lo).days,
                     "plan_prorated": round(r.Quantity * frac, 1), "orders_placed": int(act)})
    pd.DataFrame(rows).to_csv(out / "demand_plan_vs_orders.csv", index=False)
    req = bom_explosion(T)
    req.to_csv(out / "component_requirements_weekly.csv", index=False)

    _plots(out, otd, inv, so, req, guard_days)
    with open(out / "eda_summary.json", "w") as f:
        json.dump(summary, f, indent=2, default=str)
    return summary


def _plots(out, otd, inv, so, req, guard_days):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:  # plots are optional
        return
    fig, ax = plt.subplots(figsize=(7, 3.5))
    o = otd.sort_values("otd_pct_vs_committed")
    ax.barh(o["Name"], o["otd_pct_vs_committed"], color="#3b6ea5")
    ax.set_xlabel("On-time % (delivered vs committed date)")
    ax.set_xlim(0, 100)
    ax.set_title("Supplier on-time delivery, Nov 20 - Dec 11 2026")
    fig.tight_layout(); fig.savefig(out / "supplier_otd.png", dpi=120); plt.close(fig)

    fig, ax = plt.subplots(figsize=(7, 3.5))
    b = inv.groupby("expiry_bucket", observed=False).Quantity.sum()
    ax.bar([str(x) for x in b.index], b.values, color="#3b6ea5")
    ax.set_ylabel("Units on hand"); ax.set_title(f"Inventory by time to expiry (guard = {guard_days} d)")
    plt.setp(ax.get_xticklabels(), rotation=20, ha="right")
    fig.tight_layout(); fig.savefig(out / "inventory_expiry_buckets.png", dpi=120); plt.close(fig)

    fig, ax = plt.subplots(figsize=(7, 3.5))
    daily = so.groupby(so.PlacedDate.dt.date).qty.sum()
    ax.plot(list(daily.index), daily.values, color="#3b6ea5")
    ax.set_ylabel("Baskets ordered"); ax.set_title("Sales order units by placed date")
    fig.autofmt_xdate(); fig.tight_layout(); fig.savefig(out / "sales_daily.png", dpi=120); plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dataset", required=True, type=Path)
    ap.add_argument("--out", default=Path("outputs/eda"), type=Path)
    ap.add_argument("--cutoff", default="2026-12-11 23:59:59")
    ap.add_argument("--shelf-guard-days", default=21, type=int)
    a = ap.parse_args()
    s = run(a.dataset, a.out, pd.Timestamp(a.cutoff), a.shelf_guard_days)
    print(json.dumps({k: s[k] for k in ("row_counts", "pk_fk_violations", "leakage_event_columns_after_cutoff")}, indent=1, default=str))
    print(f"wrote outputs to {a.out}")


if __name__ == "__main__":
    main()
