"""Build the static, credential-free Demo Mode of the dashboard (published with GitHub Pages from docs/).

    python3 scripts/build_demo.py [--base http://localhost:52773] [--mock http://localhost:8089] [--no-record]

1. Records the real responses of every API call the dashboard makes, from a running FreshOpt install
   (the same calls the page makes after sign-in), into docs/demo/snapshot.json:
     - state "calm": the instance as it is (run setup.sh or a plan run first, so plans/latest exists);
     - state "storm": the weather mock set to a storm front in 6 h, one humidity poll (opens the SCO Issue),
       then the humidity responses again. Afterwards the mock is set to dry, polled (the issue closes as
       noLongerValid), set back to calm and polled again, so the instance ends where it started.
2. Copies web/dashboard.html to docs/demo/index.html unchanged. The page finds snapshot.json next to it
   and offers "Explore demo"; on a FreshOpt server there is no snapshot.json, so it offers sign-in only.

Nothing in the snapshot is computed or edited here: values are the API responses parsed as JSON. The only
change is that raw dataset identifiers the page does not display are removed (REDACT below: lot uids and
lot numbers, purchase-order and PO-line uids, open PO quantities), so the published file holds aggregates
and FreshOpt's results, not row-level excerpts of the CrunchCo dataset (which setup.sh fetches; see README). Credentials are read from IRIS_USER / IRIS_PASSWORD (default: the local CE SuperUser / SYS)
and are never written to the snapshot; the script refuses to write one that contains them.
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import json
import os
import shutil
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "demo"
KPI, FO = "/api/SC/scbi/v1/kpi", "/api/freshopt/v1"
KPIS = ["SupplierOnTimeDelivery", "SupplierOnTimeVsRequested", "LateSalesOrders",
        "ExpiringInventoryShare", "RevenueByProduct", "WarehouseHumidityRisk"]
DIMS = [("SupplierOnTimeDelivery", "supplier"), ("SupplierOnTimeVsRequested", "supplier"),
        ("LateSalesOrders", "customer"), ("RevenueByProduct", "product")]
# paths exactly as web/dashboard.html requests them
PAGE_PATHS = ([f"{FO}/health"] + [f"{KPI}/values/{k}" for k in KPIS] + [f"{KPI}/definitions/{k}" for k in KPIS]
              + [f"{KPI}/values/{k}?expandDimension={d}" for k, d in DIMS]
              + [f"{FO}/inventory/parts", f"{FO}/humidity/status", f"{FO}/plans/latest"])
STORM_PATHS = [f"{KPI}/values/WarehouseHumidityRisk", f"{FO}/humidity/status"]
NOTE = ("Real API responses recorded from a local install by scripts/build_demo.py. Values unchanged; raw "
        "dataset identifiers the page does not show (lot, purchase-order and PO-line ids, open PO quantities) "
        "are removed. Read-only replay: nothing is computed in the browser, and the optimizer and weather "
        "poll need a live SCO instance.")
# raw dataset identifiers not shown by the page, removed before publishing: path -> list key -> fields
REDACT = {f"{FO}/inventory/parts": ("parts", "nextLot", ["uid", "lotNumber"]),
          f"{FO}/plans/latest": ("actions", None, ["po", "poLine", "openQty"])}


def redact(states: dict) -> dict:
    for resp in states.values():
        for path, (key, sub, fields) in REDACT.items():
            for item in (resp.get(path) or {}).get(key, []):
                obj = item.get(sub) if sub else item
                for f in fields:
                    (obj or {}).pop(f, None)
    return states


class Client:
    def __init__(self, base: str):
        self.base = base.rstrip("/")
        user, pw = os.environ.get("IRIS_USER", "SuperUser"), os.environ.get("IRIS_PASSWORD", "SYS")
        self.secrets = [pw, f"{user}:{pw}"]
        self._auth = "Basic " + base64.b64encode(f"{user}:{pw}".encode()).decode()
        self.secrets.append(self._auth.split()[1])

    def call(self, path: str, method: str = "GET"):
        req = urllib.request.Request(self.base + path, method=method,
                                     headers={"Authorization": self._auth, "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=300) as r:
            return json.loads(r.read().decode())


def mock(base: str, body: dict):
    req = urllib.request.Request(base.rstrip("/") + "/scenario", data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())


def record(c: Client, mock_url: str) -> dict:
    calm = {p: c.call(p) for p in PAGE_PATHS}
    if calm[f"{FO}/humidity/status"].get("openIssue"):
        sys.exit("A humidity issue is open: set the weather mock to calm and poll before recording.")
    mock(mock_url, {"name": "storm-incoming", "startsInHours": 6})
    try:
        poll = c.call(f"{FO}/humidity/poll", "POST")
        storm = {p: c.call(p) for p in STORM_PATHS}
        if not storm[f"{FO}/humidity/status"].get("openIssue"):
            sys.exit(f"The storm poll opened no issue: {json.dumps(poll)[:300]}")
    finally:  # leave the instance as it was: close the issue, back to calm
        mock(mock_url, {"name": "dry"}); c.call(f"{FO}/humidity/poll", "POST")
        mock(mock_url, {"name": "calm"}); c.call(f"{FO}/humidity/poll", "POST")
    left = c.call(f"{FO}/humidity/status").get("openIssue")
    if left:
        print(f"warning: humidity issue still open after restore: {left.get('uid')}", file=sys.stderr)
    health = calm[f"{FO}/health"]
    return {
        "recordedAt": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "source": f"FreshOpt {health.get('version', '?')} on InterSystems Supply Chain Orchestrator CE, CrunchCo dataset",
        "note": NOTE,
        "states": redact({"calm": calm, "storm": storm}),
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--base", default=os.environ.get("SCO_WEB", "http://localhost:52773"))
    ap.add_argument("--mock", default="http://localhost:8089", help="weather mock (docker-compose service)")
    ap.add_argument("--no-record", action="store_true", help="only copy the page, keep the existing snapshot")
    ap.add_argument("--redact-only", action="store_true", help="apply REDACT to the existing snapshot, no recording")
    a = ap.parse_args(argv)
    OUT.mkdir(parents=True, exist_ok=True)
    if a.redact_only:
        p = OUT / "snapshot.json"
        snap = json.loads(p.read_text(encoding="utf-8"))
        snap["states"] = redact(snap["states"])
        snap["note"] = NOTE
        p.write_text(json.dumps(snap, separators=(",", ":"), ensure_ascii=False) + "\n", encoding="utf-8")
        print("snapshot.json: redacted in place")
    elif not a.no_record:
        c = Client(a.base)
        try:
            snap = record(c, a.mock)
        except urllib.error.URLError as e:
            sys.exit(f"Cannot reach {a.base} or {a.mock}: {e}")
        text = json.dumps(snap, separators=(",", ":"), ensure_ascii=False)
        leaked = [s for s in c.secrets if s and s in text]
        if leaked:
            sys.exit("Refusing to write a snapshot that contains the credentials.")
        (OUT / "snapshot.json").write_text(text + "\n", encoding="utf-8")
        print(f"snapshot.json: {len(text) // 1024} KB, recorded {snap['recordedAt']}, {snap['source']}")
    shutil.copyfile(ROOT / "web" / "dashboard.html", OUT / "index.html")
    print(f"index.html: copy of web/dashboard.html -> {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
