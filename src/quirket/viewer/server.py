"""Local HTTP server for the viewer page (standard library only; binds to 127.0.0.1)."""

from __future__ import annotations

import contextlib
import hmac
import json
import threading
import webbrowser
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from urllib.parse import parse_qs, parse_qsl, urlencode, urlparse

from quirket import trust

_TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
          ".css": "text/css; charset=utf-8"}


STATIC_FILES = ("index.html", "app.js", "style.css", "lab.html", "lab.js", "lab.css", "codemirror.js", "bench.js", "tests.js")
EMPTY_INFO = {"empty": True, "title": "", "t0": 0.0, "t1": 1.0, "nets": [], "currents": [],
              "has_pcb": False, "board_to_sim": {}, "meta": {}, "pcb_name": ""}


COOKIE = "quirket_key"
# the page's own files only: text from a project (names, notes) can never run as a script
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
       "object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'self'")
LOCKED = (b"<!doctype html><meta charset=utf-8><title>Quirket</title><p>Open Quirket with the link it "
          b"printed when it started (it ends in ?key=...). This browser then remembers it.</p>")


def make_handler(session, app=None, key=None):
    """``session`` is a Session (or, for older callers, a ViewerData); ``app`` an AppState
    (the project the app has open), made empty when not given."""
    from quirket.app.api import AppState

    key = key or trust.key()
    app = app if app is not None else AppState()
    from quirket.viewer.session import Session

    if not isinstance(session, Session):
        session = Session(session)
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
            self.send_header("Content-Security-Policy", CSP)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(body)

        def _login(self, u, got):
            rest = urlencode([(k, v) for k, v in parse_qsl(u.query) if k != "key"])
            self.send_response(303)
            if hmac.compare_digest(got.encode(), key.encode()):
                self.send_header("Set-Cookie", f"{COOKIE}={key}; HttpOnly; SameSite=Strict; Path=/; Max-Age=31536000")
            # one leading slash: the redirect stays on this server
            self.send_header("Location", "/" + u.path.lstrip("/") + ("?" + rest if rest else ""))
            self.send_header("Content-Length", "0")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()

        def _json(self, obj, code=200):
            self._send(json.dumps(obj, separators=(",", ":")).encode(), "application/json", code)

        def _key_ok(self) -> bool:
            # this user's key: a cookie the page got from the start link, or a header (scripts)
            got = self.headers.get("X-Quirket-Key") or ""
            if not got:
                jar = SimpleCookie()
                with contextlib.suppress(CookieError):
                    jar.load(self.headers.get("Cookie") or "")
                got = jar[COOKIE].value if COOKIE in jar else ""
            return hmac.compare_digest(got.encode(), key.encode())

        def _host_ok(self) -> bool:
            # a Host other than 127.0.0.1 or localhost means a DNS-rebinding page: refuse
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
            return host in ("127.0.0.1", "localhost")

        def _local(self) -> bool:
            # only this page: a custom header (which forces a CORS preflight this server never
            # grants) and the right Host
            return self.headers.get("X-Quirket") == "1" and self._host_ok() and self._key_ok()

        def do_POST(self):
            # a custom header forces a CORS preflight, which this server never grants, so
            # other web pages cannot make it load or run anything
            path = urlparse(self.path).path
            if path != "/api/load" and not path.startswith("/api/app/") or not self._local():
                return self._send(b"not found", "text/plain", 404)
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                if path.startswith("/api/app/"):
                    return self._json(app.post(path[len("/api/app/"):], body))
                return self._json(session.load(str(body["path"]), board=bool(body.get("board"))))
            except (KeyError, ValueError, TypeError, SyntaxError, OSError) as e:
                return self._json({"error": _msg(e), **({"trust": e.info()} if isinstance(e, trust.TrustError) else {})}, 400)

        def do_GET(self):
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            if "key" in q and self._host_ok():  # the start link: keep the key in a cookie, not the address
                return self._login(u, q["key"])
            data = session.data
            if u.path.startswith("/api/") and not (self._host_ok() and self._key_ok()):
                return self._send(b"not found", "text/plain", 404)
            try:
                if u.path == "/api/status":
                    return self._json(session.status())
                if u.path == "/api/ls":  # local file browser; same custom-header guard as load
                    if not self._local():
                        return self._send(b"not found", "text/plain", 404)
                    from quirket.viewer.session import list_dir

                    return self._json(list_dir(q.get("path", "")))
                if u.path.startswith("/api/app/"):  # the project the app has open: page only
                    if not self._local():
                        return self._send(b"not found", "text/plain", 404)
                    return self._json(app.get(u.path[len("/api/app/"):], q))
                if u.path.startswith("/api/") and data is None:
                    return self._json(EMPTY_INFO if u.path == "/api/info" else {"error": "nothing loaded"})
                if u.path == "/api/info":
                    return self._json(dict(data.info(), source=session.path))
                if u.path == "/api/wave":
                    return self._json(data.wave(q["net"], float(q["t0"]), float(q["t1"]),
                                                int(q.get("px", 1000))))
                if u.path == "/api/snap":
                    return self._json(data.snap(float(q.get("t", "0"))))
                if u.path == "/api/plane":
                    return self._json(data.sub(q.get("b")).plane(float(q["t"]), float(q["h"]) if "h" in q else None))
                if u.path == "/api/routes":
                    return self._json(data.sub(q.get("b")).routes())
                if u.path == "/api/tracemap":
                    return self._json(data.sub(q.get("b")).trace_map(q.get("start", "1") != "0"))
                if u.path == "/api/values":
                    return self._json(data.values(float(q["t"])))
                if u.path == "/api/board":
                    key = (session.version, q.get("b", ""))
                    if key not in board_cache:
                        if any(k[0] != session.version for k in board_cache):
                            board_cache.clear()
                        board_cache[key] = json.dumps(data.sub(q.get("b")).board(),
                                                      separators=(",", ":")).encode()
                    return self._send(board_cache[key], "application/json")
            except (KeyError, ValueError, TypeError, OSError) as e:
                return self._json({"error": _msg(e)}, 400)
            if u.path.endswith((".html", "/")) and not (self._host_ok() and self._key_ok()):
                return self._send(LOCKED, _TYPES[".html"], 403)
            name = "index.html" if u.path in ("/", "") else u.path.lstrip("/")
            if name not in STATIC_FILES:  # a fixed list: no paths, so no way out of static/
                return self._send(b"not found", "text/plain", 404)
            f = static / name
            ext = name[name.rfind("."):]
            return self._send(f.read_bytes(), _TYPES.get(ext, "application/octet-stream"))

    return Handler


def _msg(e) -> str:
    if isinstance(e, KeyError):
        return f"missing {e.args[0]!r}"
    if isinstance(e, SyntaxError):
        return f"syntax error, line {e.lineno}: {e.msg}"
    return str(e)


def serve(data=None, port: int = 0, open_browser: bool = True, block: bool = True, path="",
          app=None, page=""):
    """Serve ``data`` (a ViewerData, or None to start empty) on 127.0.0.1; returns the server
    and its URL. The page can open another project or result (``/api/load``). ``app`` is the
    app's open project (an AppState) and ``page`` the page to open (``lab.html`` for the app)."""
    from quirket.viewer.session import Session

    trust.guard()  # from here a project's Python needs the user's trust
    key = trust.key()
    srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(Session(data, str(path or "")), app, key))
    url = f"http://127.0.0.1:{srv.server_address[1]}/{page}"
    link = f"{url}?key={key}"  # what a browser opens the first time
    if open_browser:
        threading.Timer(0.3, lambda: webbrowser.open(link)).start()
    if block:
        print(f"Quirket at {link}  (Ctrl+C to stop)")
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            srv.server_close()
        return srv, url
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, url
