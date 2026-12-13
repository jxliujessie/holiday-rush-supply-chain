"""Minimal client for the SCO REST APIs (stdlib only).

Verified behaviour on SCO CE 2026.1-1.7.3 (see docs/data_audit.md §7):
- Base paths: /api/{ns}/scdata/v1, /api/{ns}/scmodel/v1, /api/{ns}/scbi/v1; HTTP basic auth.
- PUT /{collection}/{uid} ("Sync") is a full replace; on header objects (orders, shipments) it
  requires lineItems. PATCH ("Update") is a partial update and keeps lines. Both 404 if missing.
- PATCH on DemandPlan fails with <CANNOT SET THIS PROPERTY> even for {"quantity":1} (SCO 1.7.3),
  so upsert uses PATCH only for the header objects that own lineItems and PUT otherwise.
- POST /{collection} creates; timestamps must be ISO 8601 with 'T' (naive values are stored as UTC).
- The data API does not check foreign keys.
"""
from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.request


class SCOError(RuntimeError):
    def __init__(self, status: int, body: str, url: str):
        super().__init__(f"HTTP {status} {url}: {body[:300]}")
        self.status, self.body, self.url = status, body, url


# Collections whose objects own lineItems (PUT would require resending all lines).
HEADER_COLLECTIONS = {"purchaseorders", "salesorders", "supplyshipments", "salesshipments"}


class SCOClient:
    def __init__(self, base: str | None = None, namespace: str | None = None,
                 user: str | None = None, password: str | None = None, timeout: float = 60):
        self.base = (base or os.environ.get("SCO_WEB", "http://localhost:52773")).rstrip("/")
        self.ns = namespace or os.environ.get("SCO_NAMESPACE", "SC")
        user = user or os.environ.get("IRIS_USER", "SuperUser")
        password = password or os.environ.get("IRIS_PASSWORD", "SYS")
        self._auth = "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()
        self.timeout = timeout

    def url(self, api: str, path: str) -> str:
        return f"{self.base}/api/{self.ns}/{api}/v1/{path.lstrip('/')}"

    def request(self, method: str, api: str, path: str, body=None):
        return self.call(method, self.url(api, path), body)

    def freshopt(self, method: str, path: str, body=None):
        """FreshOpt's own REST API (/api/freshopt/v1)."""
        return self.call(method, f"{self.base}/api/freshopt/v1/{path.lstrip('/')}", body)

    def call(self, method: str, url: str, body=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(url, data=data, method=method,
                                     headers={"Authorization": self._auth, "Content-Type": "application/json",
                                              "Accept": "application/json, text/plain;q=0.9, */*;q=0.8"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                raw = r.read().decode()
                return json.loads(raw) if raw[:1] in "[{" else raw
        except urllib.error.HTTPError as e:
            raise SCOError(e.code, e.read().decode(errors="replace"), url) from None

    # convenience
    def get(self, api, path):
        return self.request("GET", api, path)

    def post(self, api, path, body):
        return self.request("POST", api, path, body)

    def put(self, api, path, body):
        return self.request("PUT", api, path, body)

    def patch(self, api, path, body):
        return self.request("PATCH", api, path, body)

    def delete(self, api, path):
        return self.request("DELETE", api, path)

    def upsert(self, collection: str, uid: str, record: dict) -> str:
        """Create or update one data object; returns 'updated' or 'created'.

        Header objects are PATCHed (partial update keeps their line items); others are PUT.
        """
        update = self.patch if collection in HEADER_COLLECTIONS else self.put
        try:
            update("scdata", f"{collection}/{urllib.request.quote(uid, safe='')}", record)
            return "updated"
        except SCOError as e:
            if e.status != 404:
                raise
        self.post("scdata", collection, record)
        return "created"

    def query(self, sql: str, params: list | None = None) -> list[dict]:
        """Run SQL in the namespace via the Atelier REST API (POST /api/atelier/v1/{ns}/action/query)."""
        url = f"{self.base}/api/atelier/v1/{self.ns}/action/query"
        body = {"query": sql, "parameters": params or []}
        req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                     headers={"Authorization": self._auth, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                d = json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            raise SCOError(e.code, e.read().decode(errors="replace"), url) from None
        errs = d.get("status", {}).get("errors") or []
        if errs:
            raise SCOError(400, json.dumps(errs), url)
        return d["result"]["content"]

    def attribute_types(self, object_name: str) -> dict[str, str]:
        """{attribute: dataType} from the live data-model API (String/Numeric/Integer/DateTime/Boolean)."""
        d = self.get("scmodel", f"objects/{object_name}")
        return {a["name"]: a["dataType"] for a in d["attributes"]}
