"""Reconcile SC_Data against the CrunchCo CSVs: row counts, numeric sums, date ranges.

    python -m freshopt.reconcile --dataset <dir> [--out outputs/load/reconciliation.csv]

Exit code 0 only if every check matches.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

from .loader import convert, read_csv
from .mapping import COLUMN_MAP, LOAD_ORDER, TABLE_MAP
from .sco_client import SCOClient


def _norm_ts(v):
    if v is None or v == "":
        return None
    return pd.Timestamp(str(v).replace("Z", "")).floor("s")


def checks_for(client: SCOClient, dataset: Path, table: str) -> list[dict]:
    obj = TABLE_MAP[table]
    df = read_csv(dataset, table)
    types = client.attribute_types(obj)
    uids = df[[k for k, v in COLUMN_MAP[table].items() if v == "uid"][0]]
    sql_tbl = f"SC_Data.{obj}"
    rows = []
    got = client.query(f"SELECT COUNT(*) AS n FROM {sql_tbl}")[0]["n"]
    rows.append({"table": table, "check": "row_count", "csv": len(df), "sco": got})
    for col, attr in COLUMN_MAP[table].items():
        if not attr or attr == "uid":
            continue
        t = types.get(attr)
        if t in ("Numeric", "Integer"):
            csv_sum = round(sum(convert(v, t) or 0 for v in df[col]), 4)
            sco_sum = client.query(f"SELECT SUM({attr}) AS s FROM {sql_tbl}")[0]["s"] or 0
            rows.append({"table": table, "check": f"sum({attr})", "csv": csv_sum, "sco": round(float(sco_sum), 4)})
        elif t == "DateTime":
            vals = df[col][df[col] != ""]
            r = client.query(f"SELECT COUNT({attr}) AS n, MIN({attr}) AS lo, MAX({attr}) AS hi FROM {sql_tbl}")[0]
            rows.append({"table": table, "check": f"nonnull({attr})", "csv": len(vals), "sco": r["n"]})
            if len(vals):
                lo = _norm_ts(convert(vals.min(), t))
                hi = _norm_ts(convert(vals.max(), t))
                rows.append({"table": table, "check": f"range({attr})", "csv": f"{lo}..{hi}",
                             "sco": f"{_norm_ts(r['lo'])}..{_norm_ts(r['hi'])}"})
        elif t == "String":
            n = int((df[col] != "").sum())
            r = client.query(f"SELECT COUNT({attr}) AS n FROM {sql_tbl}")[0]
            rows.append({"table": table, "check": f"nonnull({attr})", "csv": n, "sco": r["n"]})
    # uid sample: ~25 CSV uids spread over the file must all be present
    sample = list(uids.iloc[:: max(1, len(uids) // 25)])
    found = client.query(f"SELECT COUNT(*) AS n FROM {sql_tbl} WHERE uid IN ({','.join('?' * len(sample))})", sample)[0]["n"]
    rows.append({"table": table, "check": "uid_sample_present", "csv": len(sample), "sco": found})
    return rows


def reconcile(client: SCOClient, dataset: Path, tables=LOAD_ORDER) -> pd.DataFrame:
    out = []
    for t in tables:
        out.extend(checks_for(client, dataset, t))
    df = pd.DataFrame(out)
    def same(a, b):
        try:
            return abs(float(a) - float(b)) < 1e-6
        except (TypeError, ValueError):
            return str(a) == str(b)

    df["ok"] = [same(a, b) for a, b in zip(df["csv"], df["sco"])]
    return df


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", required=True, type=Path)
    ap.add_argument("--out", type=Path, default=Path("outputs/load/reconciliation.csv"))
    a = ap.parse_args(argv)
    df = reconcile(SCOClient(), a.dataset)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(a.out, index=False)
    bad = df[~df.ok]
    print(f"{len(df)} checks, {len(bad)} mismatches -> {a.out}")
    if len(bad):
        print(bad.to_string(index=False), file=sys.stderr)
    return 1 if len(bad) else 0


if __name__ == "__main__":
    raise SystemExit(main())
