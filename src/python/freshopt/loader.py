"""Load the CrunchCo CSVs into SCO SC_Data through the SCO Data API.

    python -m freshopt.loader --dataset <dir> [--tables products,BOM] [--workers 8] [--dry-run]

Idempotent: every row is upserted by uid (PUT, then POST if missing). Before any write the
dataset is checked for primary/foreign-key integrity (the SCO API does not check FKs), and every
mapped attribute is checked against the live data-model API.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pandas as pd

from .mapping import API_PATH, COLUMN_MAP, LOAD_ORDER, TABLE_MAP
from .sco_client import SCOClient, SCOError

BOOL_TRUE = {"YES", "Y", "TRUE", "1"}


def read_csv(dataset: Path, table: str) -> pd.DataFrame:
    return pd.read_csv(dataset / f"{table}.csv", dtype=str, keep_default_na=False)


def convert(value: str, sco_type: str):
    """CSV string -> JSON value for the SCO attribute type. Empty string -> omitted (None)."""
    if value == "":
        return None
    if sco_type == "Numeric":
        f = float(value)
        return int(f) if f.is_integer() else f
    if sco_type == "Integer":
        return int(float(value))
    if sco_type == "Boolean":
        return value.strip().upper() in BOOL_TRUE
    if sco_type == "DateTime":
        # CSV gives 'YYYY-MM-DD' or 'YYYY-MM-DD HH:MM:SS' (no zone). Keep wall-clock values.
        v = value.strip().replace(" ", "T")
        return v if "T" in v else v + "T00:00:00"
    return value


def derive(table: str, df: pd.DataFrame, tables: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Add the derived SCO attributes documented in mapping.DERIVED."""
    df = df.copy()
    if table == "productInventory":
        df["__lotNumber"] = df["id"]
    if table == "supplyShipments":
        po = tables["supplyShipmentLines"].groupby("ShipmentId")["OrderId"].first()
        df["__purchaseOrder"] = df["ID"].map(po).fillna("")
    if table == "locations":
        parts = df["Coordinates"].str.split(",", n=1, expand=True)
        df["__latitude"] = parts[0].str.strip()
        df["__longitude"] = parts[1].str.strip()
    return df


def build_records(table: str, df: pd.DataFrame, types: dict[str, str]) -> list[tuple[str, dict]]:
    cmap = {k: v for k, v in COLUMN_MAP[table].items() if v}
    cmap.update({c: c[2:] for c in df.columns if c.startswith("__")})
    unknown = [v for v in cmap.values() if v not in types]
    if unknown:
        raise ValueError(f"{table}: attributes not in live SCO model {TABLE_MAP[table]}: {unknown}")
    out = []
    for row in df.to_dict("records"):
        rec = {}
        for col, attr in cmap.items():
            v = convert(row[col], types[attr])
            if v is not None:
                rec[attr] = v
        out.append((rec["uid"], rec))
    return out


def preflight(dataset: Path) -> None:
    """Refuse to load a dataset whose keys do not hold (the API would accept orphans silently)."""
    scripts = Path(__file__).resolve().parents[3] / "scripts"
    sys.path.insert(0, str(scripts))
    import audit_dataset as A  # noqa: E402

    keys = A.check_keys(A.load_dataset(dataset))
    bad = keys[keys.violations > 0]
    if not bad.empty:
        raise SystemExit("dataset fails key checks, not loading:\n" + bad.to_string())


def load(client: SCOClient, dataset: Path, tables: list[str], workers: int = 8, dry_run: bool = False,
         log=print) -> dict:
    all_tables = {t: read_csv(dataset, t) for t in LOAD_ORDER}
    report = {}
    for t in tables:
        obj = TABLE_MAP[t]
        types = client.attribute_types(obj)
        recs = build_records(t, derive(t, all_tables[t], all_tables), types)
        if dry_run:
            report[t] = {"rows": len(recs), "sample": recs[0][1] if recs else None}
            continue
        coll = API_PATH[obj]
        t0 = time.time()
        stats = {"rows": len(recs), "created": 0, "updated": 0, "errors": []}
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = {ex.submit(client.upsert, coll, uid, rec): uid for uid, rec in recs}
            for f in as_completed(futs):
                try:
                    stats[f.result()] += 1
                except SCOError as e:
                    stats["errors"].append({"uid": futs[f], "status": e.status, "body": e.body[:200]})
        stats["seconds"] = round(time.time() - t0, 1)
        report[t] = stats
        log(f"{t:22s} -> {obj:20s} rows={stats['rows']:5d} created={stats['created']:5d} "
            f"updated={stats['updated']:5d} errors={len(stats['errors'])} ({stats['seconds']}s)")
    return report


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dataset", required=True, type=Path)
    ap.add_argument("--tables", default=",".join(LOAD_ORDER), help="comma list of CSV table names")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--report", type=Path, default=None, help="write JSON report here")
    a = ap.parse_args(argv)
    tables = [t for t in LOAD_ORDER if t in a.tables.split(",")]
    preflight(a.dataset)
    rep = load(SCOClient(), a.dataset, tables, a.workers, a.dry_run)
    if a.dry_run:
        print(json.dumps(rep, indent=1, default=str))
    if a.report:
        a.report.parent.mkdir(parents=True, exist_ok=True)
        a.report.write_text(json.dumps(rep, indent=1, default=str))
    errs = sum(len(r.get("errors", [])) for r in rep.values())
    if errs:
        print(f"{errs} rows failed; see report", file=sys.stderr)
    return 1 if errs else 0


if __name__ == "__main__":
    raise SystemExit(main())
