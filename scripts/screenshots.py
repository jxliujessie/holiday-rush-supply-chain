"""Capture README screenshots of the dashboard with headless Chrome (DevTools protocol).

    .venv/bin/pip install websocket-client      # only needed for this script
    .venv/bin/python scripts/screenshots.py [--base http://localhost:52773] [--out docs/images]

Signs in with IRIS_USER / IRIS_PASSWORD (default: the local CE SuperUser / SYS) through the page's own form.
"""
import argparse
import base64
import json
import os
import shutil
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

import websocket

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


class CDP:
    def __init__(self, ws_url):
        self.ws = websocket.create_connection(ws_url, timeout=60)
        self.n = 0

    def __call__(self, method, **params):
        self.n += 1
        self.ws.send(json.dumps({"id": self.n, "method": method, "params": params}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get("id") == self.n:
                if "error" in msg:
                    raise RuntimeError(msg["error"])
                return msg.get("result", {})

    def js(self, expr):
        return self("Runtime.evaluate", expression=expr, awaitPromise=True, returnByValue=True)["result"].get("value")


def wait(cdp, expr, timeout=60):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if cdp.js(expr):
            return
        time.sleep(0.5)
    raise TimeoutError(expr)


def shot(cdp, path, width, dark):
    cdp("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": "dark" if dark else "light"}])
    time.sleep(1.5)
    h = cdp.js("Math.ceil(document.documentElement.scrollHeight)")
    cdp("Emulation.setDeviceMetricsOverride", width=width, height=h, deviceScaleFactor=1, mobile=False)
    time.sleep(1)
    data = cdp("Page.captureScreenshot", format="png", captureBeyondViewport=True)["data"]
    Path(path).write_bytes(base64.b64decode(data))
    print(f"{path}  {width}x{h}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=os.environ.get("SCO_WEB", "http://localhost:52773"))
    ap.add_argument("--out", type=Path, default=Path("docs/images"))
    ap.add_argument("--width", type=int, default=1440)
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    prof = tempfile.mkdtemp(prefix="fo-chrome-")
    proc = subprocess.Popen([CHROME, "--headless=new", "--remote-debugging-port=9333", f"--user-data-dir={prof}",
                             "--hide-scrollbars", f"--window-size={a.width},1000", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:
                tabs = json.load(urllib.request.urlopen("http://127.0.0.1:9333/json"))
                break
            except OSError:
                time.sleep(0.2)
        cdp = CDP(next(t for t in tabs if t["type"] == "page")["webSocketDebuggerUrl"])
        cdp("Page.enable")
        cdp("Emulation.setDeviceMetricsOverride", width=a.width, height=1000, deviceScaleFactor=1, mobile=False)
        cdp("Page.navigate", url=f"{a.base}/freshopt/")
        wait(cdp, "document.readyState === 'complete' && !!document.getElementById('u')")
        user, pw = os.environ.get("IRIS_USER", "SuperUser"), os.environ.get("IRIS_PASSWORD", "SYS")
        cdp.js(f"""(() => {{ const f = document.getElementById('login'); document.getElementById('u').value = {json.dumps(user)};
            document.getElementById('p').value = {json.dumps(pw)}; f.requestSubmit(); return 1; }})()""")
        wait(cdp, "document.getElementById('planSub') && document.getElementById('planSub').textContent.length > 20", 120)
        time.sleep(2)
        shot(cdp, a.out / "dashboard.png", a.width, dark=False)
        shot(cdp, a.out / "dashboard-dark.png", a.width, dark=True)
        cdp("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": "light"}])
        cdp("Emulation.setDeviceMetricsOverride", width=a.width, height=1000, deviceScaleFactor=1, mobile=False)
        cdp.js("document.getElementById('planCard').scrollIntoView(); 1")
        time.sleep(1)
        r = cdp.js("(() => { const b = document.getElementById('planCard').getBoundingClientRect(); return [b.x, b.y + scrollY, b.width, b.height]; })()")
        data = cdp("Page.captureScreenshot", format="png", captureBeyondViewport=True,
                   clip={"x": r[0], "y": r[1], "width": r[2], "height": r[3], "scale": 1})["data"]
        (a.out / "optimizer-panel.png").write_bytes(base64.b64decode(data))
        print(a.out / "optimizer-panel.png")
    finally:
        proc.terminate()
        proc.wait(10)
        shutil.rmtree(prof, ignore_errors=True)


if __name__ == "__main__":
    main()
