"""Check ``read_pcb`` pad positions and nets against KiCad's own Gerber X2 output.

KiCad writes every flashed pad with ``%TO.P,<ref>,<pin>*%`` and ``%TO.N,<net>*%`` attributes and
its centre in board millimetres (Gerber y = -board y). This bench exports F.Cu and B.Cu of each
board with ``kicad-cli pcb export gerbers`` and compares every flashed pad with the pad that
``quirket.io.kicad_pcb.read_pcb`` reports for the same ref and pin.

Tolerance (stated before running): position within 0.001 mm, same net name, and every flashed
pad found by the reader.

Usage: python validation/benches/pcb_vs_gerber.py BOARD.kicad_pcb [...] [--out result.json]
"""

from __future__ import annotations

import argparse
import json
import math
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from quirket.io.kicad import find_kicad_cli
from quirket.io.kicad_pcb import read_pcb

TOL_MM = 1e-3


def _unescape(s: str) -> str:
    """Gerber X2 escapes (\\u002C for a comma) and KiCad's {slash} back to plain text."""
    s = re.sub(r"\\u([0-9A-Fa-f]{4})", lambda m: chr(int(m.group(1), 16)), s)
    return s.replace("{slash}", "/")


def gerber_pads(path: Path):
    text = path.read_text()
    fmt = re.search(r"%FSLAX(\d)(\d)Y\d\d\*%", text)
    scale = 10 ** -int(fmt.group(2))
    attrs: dict[str, str] = {}
    out = []
    for line in text.splitlines():
        if line.startswith("%TO."):
            key, _, val = line[4:-2].partition(",")
            attrs[key] = val
        elif line.startswith("%TD"):
            k = line[3:-2]
            if k:
                attrs.pop(k.lstrip("."), None)
            else:
                attrs.clear()
        elif line.endswith("D03*") and "P" in attrs:
            m = re.match(r"X(-?\d+)Y(-?\d+)D03\*", line)
            if m:
                ref, pin = attrs["P"].split(",")[:2]
                net = _unescape(attrs.get("N", ""))
                out.append((_unescape(ref), _unescape(pin), "" if net == "N/C" else net,
                            int(m.group(1)) * scale, -int(m.group(2)) * scale))
    return out


def check(board: Path, workdir: Path):
    cli = find_kicad_cli()
    gdir = workdir / board.stem
    gdir.mkdir(parents=True, exist_ok=True)
    subprocess.run([cli, "pcb", "export", "gerbers", "-l", "F.Cu,B.Cu", "-o", str(gdir) + "/",
                    str(board)], check=True, capture_output=True)
    pcb = read_pcb(board)
    pads = {}
    for f in pcb.footprints.values():
        for p in f.pads:
            pads.setdefault((f.ref, p.number), []).append(p)
    n = worst = 0
    missing, wrong_net, far = [], [], []
    for g in sorted(gdir.glob("*.g?l")):
        for ref, pin, net, x, y in gerber_pads(g):
            n += 1
            cands = pads.get((ref, pin))
            if not cands:
                missing.append(f"{ref}.{pin}")
                continue
            d = min(math.hypot(p.cx - x, p.cy - y) for p in cands)
            worst = max(worst, d)
            if d > TOL_MM:
                far.append(f"{ref}.{pin} off by {d:.4f} mm")
            if all(_unescape(p.net) != net for p in cands):
                wrong_net.append(f"{ref}.{pin}: reader {cands[0].net!r}, gerber {net!r}")
    ok = n > 0 and not (missing or wrong_net or far)
    return {"board": board.name, "flashed_pads": n, "worst_mm": worst, "missing": missing[:10],
            "wrong_net": wrong_net[:10], "far": far[:10], "pass": ok}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("boards", nargs="+")
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    with tempfile.TemporaryDirectory() as tmp:
        res = [check(Path(b), Path(tmp)) for b in a.boards]
    for r in res:
        print(json.dumps(r))
    if a.out:
        Path(a.out).write_text(json.dumps(res, indent=1))
    return 0 if all(r["pass"] for r in res) else 1


if __name__ == "__main__":
    sys.exit(main())
