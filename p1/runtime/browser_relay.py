"""Loopback-only HTTP relay, executed only inside the disposable Windows MXC workspace."""

from pathlib import Path
from threading import Thread
import json
import base64
import time
import http.client
import sys
import re
import os

sys.path.insert(0, os.getcwd())
import app

root = Path.cwd()
server = app.make_server("_taskflow_probe.db", port=0)
assert server.server_address[0] == "127.0.0.1"
Thread(target=server.serve_forever, daemon=True).start()
(root / "_port.txt").write_text(str(server.server_port))
end = time.monotonic() + 52
try:
    while time.monotonic() < end and not (root / "_stop").exists():
        time.sleep(0.015)
        for path in root.glob("_http_*.ask"):
            if not re.fullmatch(r"_http_\d+\.ask", path.name):
                continue
            request = json.loads(path.read_bytes())
            path.unlink()
            url = request["url"]
            assert url.startswith("/") and not url.startswith("//")
            assert request["method"] in ("GET", "POST")
            c = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=4)
            try:
                c.request(
                    request["method"],
                    url,
                    body=base64.b64decode(request["data"]) or None,
                    headers={"Content-Type": request["type"]},
                )
                r = c.getresponse()
                payload = dict(
                    status=r.status,
                    contentType=r.getheader("Content-Type", "text/plain"),
                    body=base64.b64encode(r.read(1800000)).decode(),
                )
            except Exception:
                payload = dict(status=502, contentType="text/plain", body="")
            finally:
                c.close()
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(payload), encoding="utf8")
            tmp.rename(path.with_suffix(".answer"))
finally:
    server.shutdown()
    server.server_close()
