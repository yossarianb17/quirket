"""Local HTTP server for the viewer page (standard library only; binds to 127.0.0.1)."""

from __future__ import annotations

import json
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from urllib.parse import parse_qs, urlparse

_TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
          ".css": "text/css; charset=utf-8"}


def make_handler(data):
    static = resources.files("quirket.viewer") / "static"
    board_cache: dict = {}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):  # quiet
            pass

        def _send(self, body: bytes, ctype: str, code: int = 200):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code=200):
            self._send(json.dumps(obj, separators=(",", ":")).encode(), "application/json", code)

        def do_GET(self):
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            try:
                if u.path == "/api/info":
                    return self._json(data.info())
                if u.path == "/api/wave":
                    return self._json(data.wave(q["net"], float(q["t0"]), float(q["t1"]),
                                                int(q.get("px", 1000))))
                if u.path == "/api/values":
                    return self._json(data.values(float(q["t"])))
                if u.path == "/api/board":
                    if "b" not in board_cache:
                        board_cache["b"] = json.dumps(data.board(),
                                                      separators=(",", ":")).encode()
                    return self._send(board_cache["b"], "application/json")
            except (KeyError, ValueError) as e:
                return self._json({"error": str(e)}, 400)
            name = "index.html" if u.path in ("/", "") else u.path.lstrip("/")
            f = static / name
            if "/" in name or not f.is_file():
                return self._send(b"not found", "text/plain", 404)
            ext = name[name.rfind("."):]
            return self._send(f.read_bytes(), _TYPES.get(ext, "application/octet-stream"))

    return Handler


def serve(data, port: int = 0, open_browser: bool = True, block: bool = True):
    """Serve ``data`` (a ViewerData) on 127.0.0.1; returns the server (and its URL)."""
    srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(data))
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    if open_browser:
        threading.Timer(0.3, lambda: webbrowser.open(url)).start()
    if block:
        print(f"Quirket viewer at {url}  (Ctrl+C to stop)")
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            srv.server_close()
        return srv, url
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, url
