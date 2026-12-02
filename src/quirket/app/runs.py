"""Tests the app can run, and the run library (M7 stage D).

A run lives in ``<project>/runs/<id>/``: ``manifest.json`` (what was run, on which project
and Quirket commit, when, how long, its status and a summary) plus what the test made
(``result.qres`` for a transient, ``sparams.sNp`` for S-parameters). The app lists runs by
reading the manifests, so a run started anywhere else that writes one shows up too.

Tests:

- ``transient``: runs the project as ``quirket run`` does (``[run] stop``, or a stop given in
  the app) and saves the result. Summary: steps, every source's average and peak current,
  bytes each UART sender sent and each receiver got.
- ``sparams``: S-parameters between two or more nets of the built circuit (each port
  terminated in z0), over a log or linear sweep; saved as Touchstone.
"""

from __future__ import annotations

import datetime as dt
import json
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

import numpy as np

TESTS = {
    "transient": {"title": "Transient run",
                  "doc": "Run the project in time (digital, analog and RF on one timeline) and "
                         "save every signal. Reports supply currents and UART bytes.",
                  "params": {"stop": {"label": "Stop time (s)", "default": "auto"}}},
    "sparams": {"title": "S-parameters",
                "doc": "Small-signal S-parameters between nets you pick, each terminated in "
                       "z0 (needs analog or RF blocks between them).",
                "params": {"ports": {"label": "Port nets, comma separated", "default": ""},
                           "f_start": {"label": "Start (Hz; blank: data range)", "default": ""},
                           "f_stop": {"label": "Stop (Hz; blank: data range)", "default": ""},
                           "points": {"label": "Points", "default": "201"},
                           "z0": {"label": "z0 (ohm)", "default": "50"}}},
}


def quirket_commit() -> str:
    root = Path(__file__).resolve().parents[3]
    try:
        out = subprocess.run(["git", "rev-parse", "--short=10", "HEAD"], cwd=root,
                             capture_output=True, text=True, check=False, timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        out = ""
    if out:
        dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no", "src"], cwd=root,
                               capture_output=True, text=True, check=False, timeout=5).stdout.strip()
        return out + ("+dirty" if dirty else "")
    if not out:
        from importlib.metadata import PackageNotFoundError, version

        try:
            return "quirket " + version("quirket")
        except PackageNotFoundError:
            return "unknown"
    return out


def _num(v, name, cast=float):
    try:
        return cast(v)
    except (TypeError, ValueError):
        raise ValueError(f"{name}: expected a number, got {v!r}") from None


def run_transient(project_path: Path, out: Path, params: dict) -> dict:
    from quirket import project as qp

    pr = qp.load(project_path)
    stop = params.get("stop", "auto")
    if stop not in ("", "auto", None):
        pr.config = {**pr.config, "run": {**pr.config.get("run", {}), "stop": _num(stop, "stop")}}
    circuit, r = pr.run(save_to=out / "result.qres")
    sources = []
    for name, blk in circuit.blocks.items():
        if type(blk).__name__ == "VSource" and f"#i:{name}" in r._col:
            i = -r.i(name).y  # current out of the + terminal
            sources.append({"name": name, "avg_a": float(r.supply_current(name)),
                            "peak_a": float(np.max(np.abs(i))) if len(i) else 0.0})
    sent, got = [], []
    for name, blk in circuit.blocks.items():
        data = getattr(blk, "_params", {}).get("data")
        if isinstance(data, (bytes, bytearray)) and hasattr(blk, "process"):
            sent.append({"name": name, "bytes": len(data), "hex": bytes(data[:32]).hex(" ")})
        rx = getattr(blk, "received", None)
        if isinstance(rx, (bytes, bytearray)):
            got.append({"name": name, "bytes": len(rx), "hex": bytes(rx[:32]).hex(" ")})
        if hasattr(blk, "channels"):
            for k, ch in enumerate(blk.channels()):
                rx = getattr(ch, "received", None)
                if isinstance(rx, (bytes, bytearray)):
                    got.append({"name": f"{name} UART{k}", "bytes": len(rx), "hex": bytes(rx[:32]).hex(" ")})
    return {"files": ["result.qres"], "summary": {
        "stop_s": r.stop, "steps": int(r.stats["steps"]), "nets": len(r._col),
        "sources": sources, "uart_sent": sent, "uart_received": got}}


def run_sparams(project_path: Path, out: Path, params: dict) -> dict:
    from quirket import project as qp
    from quirket.rf import touchstone

    ports = [p.strip() for p in str(params.get("ports", "")).split(",") if p.strip()]
    if len(ports) < 1:
        raise ValueError("ports: give at least one net (two for S21)")
    c = qp.load(project_path).build()
    # blank limits: where every S-parameter file in the circuit has data, else 1 MHz to 6 GHz
    lo, hi = 1e6, 6e9
    nets = [b.network for b in c.blocks.values() if getattr(b, "network", None) is not None]
    if nets:
        lo, hi = max(float(x.f[0]) for x in nets), min(float(x.f[-1]) for x in nets)
    f0 = _num(params.get("f_start") or lo, "f_start")
    f1 = _num(params.get("f_stop") or hi, "f_stop")
    n = _num(params.get("points") or 201, "points", int)
    z0 = _num(params.get("z0") or 50, "z0")
    if not (0 < f0 < f1) or n < 2:
        raise ValueError(f"sweep: need 0 < start < stop and at least 2 points (got {f0:g} to {f1:g} Hz)")
    known = set()
    for b in c.blocks.values():
        known.update(b._nets.values())
    bad = [p for p in ports if p not in known]
    if bad:
        raise ValueError(f"no net {bad[0]!r} in the circuit")
    freqs = np.geomspace(f0, f1, n) if f1 / f0 > 20 else np.linspace(f0, f1, n)
    net = c.sparams(freqs, ports, z0=z0)
    name = f"sparams.s{len(ports)}p"
    touchstone.write(net, out / name, comments=f"Quirket S-parameters, ports {', '.join(ports)}")
    s = np.asarray(net.s)
    curves = {f"S{i + 1}{j + 1}": [float(x) for x in 20 * np.log10(np.maximum(np.abs(s[:, i, j]), 1e-15))]
              for i in range(len(ports)) for j in range(len(ports))}
    return {"files": [name], "summary": {"ports": ports, "z0": z0, "freqs": [float(f) for f in freqs],
                                         "db": curves}}


RUNNERS = {"transient": run_transient, "sparams": run_sparams}


class Runs:
    """Runs of one project: start one on a thread, list the library."""

    def __init__(self):
        self.active: dict[str, dict] = {}
        self._lock = threading.Lock()

    def start(self, project_path: Path, test: str, params: dict) -> dict:
        if test not in RUNNERS:
            raise ValueError(f"unknown test {test!r}; tests: {sorted(RUNNERS)}")
        with self._lock:
            if any(j["status"] == "running" for j in self.active.values()):
                raise ValueError("a run is already in progress")
            rid = dt.datetime.now().astimezone().strftime("%Y%m%d-%H%M%S") + "-" + test
            out = Path(project_path).parent / "runs" / rid
            k = 2
            while out.exists():
                out, k = out.with_name(f"{rid}-{k}"), k + 1
            out.mkdir(parents=True)
            man = {"id": out.name, "test": test, "title": TESTS[test]["title"], "params": params,
                   "project": str(project_path), "quirket": quirket_commit(),
                   "started": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
                   "t0": time.time(), "status": "running"}
            self.active[out.name] = man
            _write(out, man)
        threading.Thread(target=self._work, args=(project_path, out, man), daemon=True).start()
        return man

    def _work(self, project_path, out, man):
        # each run is its own Python process, so it is exactly what `quirket run` gives
        # whatever the app has imported, and the app stays responsive while it runs
        t = time.time()
        try:
            p = subprocess.run([sys.executable, "-m", "quirket.app.runs", str(project_path), str(out),
                                man["test"], json.dumps(man["params"])],
                               capture_output=True, text=True, check=False)
            res = json.loads((out / "_result.json").read_text()) if (out / "_result.json").exists() else None
            if p.returncode != 0 or res is None or "error" in res:
                err = (res or {}).get("error") or (p.stderr.strip().splitlines() or ["the run stopped"])[-1]
                man.update(status="failed", error=err)
            else:
                man.update(res, status="done")
        except Exception as e:  # noqa: BLE001 - reported in the run's manifest and the app
            traceback.print_exc()
            man.update(status="failed", error=f"{type(e).__name__}: {e}")
        (out / "_result.json").unlink(missing_ok=True)
        man["seconds"] = round(time.time() - t, 2)
        _write(out, man)

    def library(self, project_path: Path) -> list[dict]:
        base = Path(project_path).parent / "runs"
        out = []
        for m in base.glob("*/manifest.json"):
            try:
                man = json.loads(m.read_text())
            except (OSError, ValueError):
                continue
            man["dir"] = str(m.parent)
            if man.get("status") == "running" and man.get("id") not in self.active:
                man["status"] = "interrupted"  # started by an app that has since stopped
            out.append(man)
        return sorted(out, key=lambda x: (x.get("t0", 0.0), x.get("id", "")), reverse=True)

    def get(self, project_path: Path, rid: str) -> dict:
        d = (Path(project_path).parent / "runs" / rid).resolve()
        if d.parent != (Path(project_path).parent / "runs").resolve() or not (d / "manifest.json").exists():
            raise ValueError(f"no run {rid!r}")
        man = json.loads((d / "manifest.json").read_text())
        man["dir"] = str(d)
        return man


def worker(argv=None) -> int:
    """``python -m quirket.app.runs PROJECT OUT TEST PARAMS_JSON``: one run, in its own process."""
    a = argv if argv is not None else sys.argv[1:]
    project_path, out, test, params = Path(a[0]), Path(a[1]), a[2], json.loads(a[3])
    try:
        res = RUNNERS[test](project_path, out, params)
    except Exception as e:  # noqa: BLE001 - handed back to the app as the run's error
        traceback.print_exc()
        res = {"error": f"{type(e).__name__}: {e}"}
    (out / "_result.json").write_text(json.dumps(res, default=str))
    return 1 if "error" in res else 0


def _write(out: Path, man: dict):
    tmp = out / "manifest.json.tmp"
    tmp.write_text(json.dumps(man, indent=1, default=str))
    tmp.replace(out / "manifest.json")


if __name__ == "__main__":
    raise SystemExit(worker())
