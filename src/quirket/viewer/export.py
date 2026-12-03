"""Write the viewer as one self-contained HTML file (no server, nothing to install).

The page holds the run's samples (float64, gzip, base64), the digital events and the board, and
answers the same requests the server does (``info``, ``wave``, ``values``, ``board``, ``snap``) in the
browser. Open it from disk or share it; it needs a browser with ``DecompressionStream`` (Chrome
80+, Firefox 113+, Safari 16.4+).
"""

from __future__ import annotations

import base64
import gzip
import json
from pathlib import Path

import numpy as np

STATIC = Path(__file__).with_name("static")


def _pack(a: np.ndarray) -> str:
    return base64.b64encode(gzip.compress(np.ascontiguousarray(a, "<f8").tobytes(), 6)).decode()


def static_payload(data) -> dict:
    """Everything the page needs, as JSON-ready values (``data`` is a ViewerData)."""
    res = data.res
    cols = [n for n in res.info["analog"] if not n.startswith("#") or n.startswith("#i:")]
    block = np.stack([res._analog[:, res._col[n]] for n in cols]) if cols else np.zeros((0, 0))
    analog = set(cols)
    digital = {}
    for n in res.info["digital"]:
        if n in analog:
            continue
        digital[n] = [[float(t), lv if isinstance(lv, int) else str(lv)]
                      for t, lv in res.d(n).events]
    out = {"info": data.info(), "board": data.board(), "cols": cols, "n": len(res.t),
           "t": _pack(res.t), "y": _pack(block), "digital": digital}
    rf = getattr(res, "rf", None)
    if rf is not None:
        rows = rf.rows()
        dbm = np.stack([rf.dbm(n, f=f).y for _name, n, f in rows])
        s = rf.s
        out["rf"] = {"nets": [name for name, _n, _f in rows], "base": [n for _name, n, _f in rows],
                     "n": int(rf.t.size), "t": _pack(rf.t), "y": _pack(dbm),
                     "state": [int(x) for x in rf.state], "f": rf.f.tolist(), "ports": rf.ports,
                     "fc": rf.fc, "carriers": list(rf.carriers), "shape": list(s.shape), "re": _pack(s.real),
                     "im": _pack(s.imag)}
    series = getattr(res, "series", {})
    if series:
        out["series"] = {"nets": ["bb:" + n for n in series],
                         "t": [_pack(w.t) for w, _u in series.values()],
                         "y": [_pack(w.y) for w, _u in series.values()]}
    return out


def export_html(data, path) -> Path:
    """Write the viewer page for ``data`` to ``path`` and return the path."""
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    css = (STATIC / "style.css").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    payload = json.dumps(static_payload(data), separators=(",", ":"))
    payload = payload.replace("<", "\\u003c")  # no "</script>" or "<!--" inside the script
    html = html.replace('<link rel="stylesheet" href="style.css">', f"<style>\n{css}</style>")
    html = html.replace('<script src="app.js"></script>',
                        f"<script>window.__QUIRKET_STATIC={payload};</script>\n"
                        f"<script>\n{js}</script>")
    out = Path(path)
    out.write_text(html, encoding="utf-8")
    return out
