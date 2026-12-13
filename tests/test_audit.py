"""Phase 0 tests: data-model invariants the optimizer will rely on.

Run:  .venv/bin/python -m pytest -q tests
Set FRESHOPT_DATASET to point at the starter repo's dataset/ folder if it is not in
vendor/sc-developer-contest-setup/dataset.
"""
import os
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import audit_dataset as A  # noqa: E402

DATASET = Path(os.environ.get("FRESHOPT_DATASET", ROOT / "vendor/sc-developer-contest-setup/dataset"))
CUTOFF = pd.Timestamp("2026-12-11 23:59:59")


@pytest.fixture(scope="module")
def T():
    if not DATASET.exists():
        pytest.skip(f"dataset not found at {DATASET}")
    return A.load_dataset(DATASET)


def test_all_17_tables_present(T):
    assert set(A.PRIMARY_KEYS) <= set(T)


def test_primary_and_foreign_keys_hold(T):
    keys = A.check_keys(T)
    bad = keys[keys.violations > 0]
    assert bad.empty, bad.to_string()


def test_no_event_dates_after_cutoff(T):
    leak = A.leakage_check(T, CUTOFF)
    assert not leak.leak.any(), leak[leak.leak].to_string()


def test_each_supply_shipment_belongs_to_exactly_one_po(T):
    spl = T["supplyShipmentLines"]
    assert spl.groupby("ShipmentId")["OrderId"].nunique().max() == 1


def test_closed_pos_fully_shipped_open_pos_unshipped(T):
    pol = A.po_reconciliation(T)
    assert (pol.loc[pol.POStatus.isin(["Closed", "FullShip"]), "fill_ratio"] == 1).all()
    assert (pol.loc[pol.POStatus == "Open", "shipped_qty"] == 0).all()


def test_sales_order_value_equals_sum_of_lines(T):
    _, so = A.so_reconciliation(T, CUTOFF)
    assert (so.OrderValue.round(2) == so.line_value.round(2)).all()


def test_inventory_is_components_only(T):
    inv = T["productInventory"]
    assert inv.ProductId.str.startswith("PART").all()


def test_next_expiring_lot_skips_expired_and_guard_window():
    today = CUTOFF.normalize()
    inv = pd.DataFrame({
        "id": ["expired", "in_guard", "exactly_21d", "good_late", "good_early", "empty"],
        "ProductId": ["X"] * 6,
        "Quantity": [5, 5, 5, 5, 5, 0],
        "ExpirationDate": [today - pd.Timedelta(days=1), today + pd.Timedelta(days=10),
                           today + pd.Timedelta(days=21), today + pd.Timedelta(days=60),
                           today + pd.Timedelta(days=30), today + pd.Timedelta(days=25)],
    })
    inv["days_to_expiry"] = (inv.ExpirationDate - today).dt.total_seconds() / 86400
    inv["shippable"] = (inv.days_to_expiry > 21) & (inv.Quantity > 0)
    lot = A.next_expiring_lot(inv, "X")
    assert lot["id"] == "good_early"          # FEFO among eligible lots
    assert A.next_expiring_lot(inv, "nope") is None


def test_reference_fefo_never_returns_ineligible_lot(T):
    inv = A.inventory_lots(T, CUTOFF, 21)
    for p in inv.ProductId.unique():
        lot = A.next_expiring_lot(inv, p)
        if lot is not None:
            assert lot.days_to_expiry > 21 and lot.Quantity > 0
