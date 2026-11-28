"""Loopback stand-in for endpoints.office.com. Serves tests' responses from mocks/.

Behaviour mirrors the live feed as captured in mocks/live: /version/<region>
returns one object; /endpoints/<region> returns the list (filtered by
ServiceAreas); an unknown ServiceArea gets the recorded 400 text; an unknown
path gets 404. ``FakeFeed.force_status`` makes the next responses return a
synthetic status (401/403/429) from mocks/synthetic, set via STATE["status"].
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse


STATE = {"status": None, "hits": []}


def _load(repo: Path, rel: str):
    return json.loads((repo / rel).read_text())


def start(repo: Path):
    live = lambda n: _load(repo, f"mocks/live/{n}.json")  # noqa: E731
    version_body = live("execute_version_worldwide")["result"]["body"]
    all_body = live("execute_endpoints_worldwide_all")["result"]["body"]
    skype_body = live("execute_endpoints_skype_worldwide")["result"]["body"]
    invalid_area_text = live("execute_error_400_invalid_service_area")["error"]["body"]

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, status, body=None, text=None):
            payload = (text if text is not None else json.dumps(body if body is not None else {})).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self):
            STATE["hits"].append(self.path)
            if STATE["status"]:
                status = STATE["status"]
                synth = _load(repo, f"mocks/synthetic/execute_api_request_error_{status}.json")
                return self._send(status, text=synth["error"]["body"])
            u = urlparse(self.path)
            q = parse_qs(u.query)
            parts = [p for p in u.path.split("/") if p]
            if len(parts) == 2 and parts[0] == "version":
                if parts[1] == "Worldwide":
                    return self._send(200, version_body)
                return self._send(400, text=invalid_area_text)
            if len(parts) == 2 and parts[0] == "endpoints" and parts[1] == "Worldwide":
                area = q.get("ServiceAreas", [None])[0]
                if area is None:
                    return self._send(200, all_body)
                if area == "Skype":
                    return self._send(200, skype_body)
                return self._send(400, text=invalid_area_text)
            return self._send(404, text="")

    server = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"
