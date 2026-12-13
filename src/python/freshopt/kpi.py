"""Sync KPI definitions in kpi/*.json to SCO (create or replace) and read values.

    python -m freshopt.kpi sync [--dir kpi]
    python -m freshopt.kpi values SupplierOnTimeDelivery [--expand supplier]
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .sco_client import SCOClient, SCOError

KPI_DIR = Path(__file__).resolve().parents[3] / "kpi"


def sync(client: SCOClient, kpi_dir: Path = KPI_DIR, log=print) -> list[str]:
    names = []
    for f in sorted(kpi_dir.glob("*.json")):
        d = json.loads(f.read_text())
        try:
            client.get("scbi", f"kpi/definitions/{d['name']}")
            client.put("scbi", f"kpi/definitions/{d['name']}", d)
            action = "updated"
        except SCOError as e:
            if e.status not in (400, 404):
                raise
            client.post("scbi", "kpi/definitions", d)
            action = "created"
        log(f"{d['name']}: {action}")
        names.append(d["name"])
    return names


def values(client: SCOClient, name: str, expand: str | None = None) -> list[dict]:
    path = f"kpi/values/{name}" + (f"?expandDimension={expand}" if expand else "")
    return client.get("scbi", path)["values"]


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sync")
    s.add_argument("--dir", type=Path, default=KPI_DIR)
    v = sub.add_parser("values")
    v.add_argument("name")
    v.add_argument("--expand")
    a = ap.parse_args(argv)
    c = SCOClient()
    if a.cmd == "sync":
        sync(c, a.dir)
    else:
        print(json.dumps(values(c, a.name, a.expand), indent=1))


if __name__ == "__main__":
    main()
