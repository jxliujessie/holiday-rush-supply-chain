"""Mock weather feed for FreshOpt (stdlib only).

Serves the subset of the Open-Meteo forecast API that FreshOpt uses, so IRIS can switch
between this mock and https://api.open-meteo.com by base URL alone:

    GET  /v1/forecast?latitude=..&longitude=..&current=relative_humidity_2m,temperature_2m
                     &hourly=relative_humidity_2m,temperature_2m&forecast_days=3&timezone=GMT
    GET  /scenario                 -> current scenario
    POST /scenario {"name": "storm-incoming"|"storm-now"|"calm"|"dry", "startsInHours": 18}
    GET  /health

Scenarios are deterministic functions of the hours elapsed since the scenario was set, so the
feed evolves in real time and replays identically. Times are UTC (timezone=GMT).
"""
from __future__ import annotations

import json
import math
import os
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

SCENARIOS = {
    # name: description
    "calm": "Seasonal baseline: relative humidity 55-68 %, no alert expected",
    "dry": "Cold dry air: relative humidity 35-45 %",
    "storm-incoming": "Baseline now; a storm front pushes humidity to ~85-92 % starting in `startsInHours` hours for ~20 h",
    "storm-now": "Storm in progress: humidity 88-95 % now, easing over the next day",
}

STATE = {"name": os.environ.get("MOCK_SCENARIO", "storm-incoming"),
         "startsInHours": float(os.environ.get("MOCK_STORM_IN_HOURS", "18")),
         "anchor": datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)}


def humidity(t: datetime) -> float:
    """Relative humidity (%) at UTC time t for the active scenario."""
    h = (t - STATE["anchor"]).total_seconds() / 3600
    daily = 6 * math.cos(2 * math.pi * (t.hour - 5) / 24)  # higher before dawn, lower mid-afternoon
    name = STATE["name"]
    if name == "dry":
        return round(40 + 0.8 * daily, 1)
    if name == "calm":
        return round(61 + daily, 1)
    if name == "storm-now":
        bump = 32 * math.exp(-max(h, 0) / 18)
        return round(min(97, 62 + daily + bump), 1)
    # storm-incoming: logistic ramp up at startsInHours, ramp down 20 h later
    s = STATE["startsInHours"]
    up = 1 / (1 + math.exp(-(h - s) / 2.0))
    down = 1 / (1 + math.exp(-(h - s - 20) / 3.0))
    return round(min(97, 61 + daily + 33 * (up - down)), 1)


def temperature(t: datetime) -> float:
    return round(1.5 + 4 * math.cos(2 * math.pi * (t.hour - 20) / 24), 1)


def forecast(q: dict) -> dict:
    now = datetime.now(timezone.utc)
    days = max(1, min(16, int(q.get("forecast_days", ["3"])[0])))
    cur_t = now.replace(minute=(now.minute // 15) * 15, second=0, microsecond=0)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    hours = [start + timedelta(hours=i) for i in range(24 * days)]
    fmt = "%Y-%m-%dT%H:%M"
    return {
        "latitude": float(q.get("latitude", ["0"])[0]),
        "longitude": float(q.get("longitude", ["0"])[0]),
        "timezone": "GMT", "timezone_abbreviation": "GMT", "utc_offset_seconds": 0,
        "generationtime_ms": 0.1, "elevation": 0,
        "x_freshopt_mock": {"scenario": STATE["name"], "description": SCENARIOS[STATE["name"]]},
        "current_units": {"time": "iso8601", "interval": "seconds", "relative_humidity_2m": "%", "temperature_2m": "°C"},
        "current": {"time": cur_t.strftime(fmt), "interval": 900,
                    "relative_humidity_2m": humidity(cur_t), "temperature_2m": temperature(cur_t)},
        "hourly_units": {"time": "iso8601", "relative_humidity_2m": "%", "temperature_2m": "°C"},
        "hourly": {"time": [h.strftime(fmt) for h in hours],
                   "relative_humidity_2m": [humidity(h) for h in hours],
                   "temperature_2m": [temperature(h) for h in hours]},
    }


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, body: dict):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _scenario(self):
        return {"name": STATE["name"], "startsInHours": STATE["startsInHours"],
                "anchor": STATE["anchor"].isoformat(), "description": SCENARIOS[STATE["name"]],
                "available": SCENARIOS}

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/v1/forecast":
            return self._send(200, forecast(parse_qs(u.query)))
        if u.path == "/scenario":
            return self._send(200, self._scenario())
        if u.path == "/health":
            return self._send(200, {"status": "ok"})
        self._send(404, {"error": True, "reason": "not found"})

    def do_POST(self):
        if urlparse(self.path).path != "/scenario":
            return self._send(404, {"error": True, "reason": "not found"})
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0)) or 0) or b"{}")
            name = body.get("name", STATE["name"])
            if name not in SCENARIOS:
                return self._send(400, {"error": True, "reason": f"unknown scenario {name}"})
            STATE.update(name=name, startsInHours=float(body.get("startsInHours", STATE["startsInHours"])),
                         anchor=datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0))
        except (ValueError, TypeError) as e:
            return self._send(400, {"error": True, "reason": str(e)})
        self._send(200, self._scenario())

    def log_message(self, fmt, *args):  # quieter logs
        print("%s %s" % (self.command, self.path), flush=True)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    print(f"weather mock on :{port}, scenario={STATE['name']}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
