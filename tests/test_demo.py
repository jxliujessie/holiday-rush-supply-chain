"""Demo Mode (GitHub Pages build in docs/demo): page in sync, snapshot complete and free of credentials.

No SCO instance needed. Rebuild with scripts/build_demo.py (records from a running install).
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_demo as B  # noqa: E402

SNAP = json.loads((ROOT / "docs/demo/snapshot.json").read_text(encoding="utf-8"))


def test_demo_page_is_the_dashboard():
    assert (ROOT / "docs/demo/index.html").read_bytes() == (ROOT / "web/dashboard.html").read_bytes()


def test_snapshot_has_every_call_the_page_makes():
    page = (ROOT / "web/dashboard.html").read_text(encoding="utf-8")
    assert set(SNAP["states"]["calm"]) == set(B.PAGE_PATHS)
    assert set(SNAP["states"]["storm"]) == set(B.STORM_PATHS)
    for kpi in B.KPIS:
        assert f'"{kpi}"' in page
    for path in ("/inventory/parts", "/humidity/status", "/plans/latest", "/health"):
        assert path in page


def test_storm_state_is_a_real_issue_and_calm_has_none():
    calm, storm = SNAP["states"]["calm"], SNAP["states"]["storm"]
    assert calm[f"{B.FO}/humidity/status"]["openIssue"] is None
    issue = storm[f"{B.FO}/humidity/status"]["openIssue"]
    assert issue["uid"].startswith("HUM-LOC-WARE-001-") and issue["severity"] == 3
    assert storm[f"{B.KPI}/values/WarehouseHumidityRisk"]["values"][0]["value"] > 0


def test_snapshot_holds_no_credentials():
    text = json.dumps(SNAP)
    for secret in ("SuperUser:SYS", "U3VwZXJVc2VyOlNZUw", '"SYS"', "password", "Authorization"):
        assert secret.lower() not in text.lower()
    assert not re.search(r"/Users/|/home/", text)
