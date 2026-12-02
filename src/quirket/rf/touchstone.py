"""Touchstone files (.sNp): read version 1.0 and 2.0, write 1.0 (2.0 when port impedances differ).

Decision: vault/Milestones/M6-rf/Decisions/RF - network core.md.
Format reference: IBIS Open Forum, Touchstone File Format Specification, Version 2.0 (2009).

Supported: parameter types S, Y, Z (G and H are refused); formats RI, MA, DB; any frequency unit;
two-port column order 21_12 (v1 and v2 default) and 12_21 (v2 keyword); v2 matrix formats Full,
Lower and Upper; a v2 [Reference] line per port. Two-port noise data (the block after the
frequency decreases) is read into ``Network.noise`` as raw rows and not otherwise used.
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np

from quirket.rf.network import Network, y2s, z2s

_UNITS = {"hz": 1.0, "khz": 1e3, "mhz": 1e6, "ghz": 1e9}


class TouchstoneError(ValueError):
    pass


def _ports_from_name(path: Path) -> int | None:
    m = re.search(r"\.s(\d+)p$", path.name, re.IGNORECASE)
    return int(m.group(1)) if m else None


def _pairs(vals, fmt):
    a, b = vals[0::2], vals[1::2]
    if fmt == "ri":
        return a + 1j * b
    if fmt == "ma":
        return a * np.exp(1j * np.radians(b))
    if fmt == "db":
        return 10 ** (a / 20.0) * np.exp(1j * np.radians(b))
    raise TouchstoneError(f"unknown data format {fmt!r}")


_PINOUT = re.compile(r"PORT[\s_-]*(\d+)\s*(?:[=:]|-|IS|TO)?\s*(?:IS\s+)?PIN[\s#_-]*([A-Za-z0-9]+)",
                     re.IGNORECASE)


def pinout(comments: str) -> dict[str, str]:
    """Port-to-pin map stated in a file's header comments, as vendors write it ("PORT-1= PIN 4",
    "PORT 1 - PIN 2, PORT 2 - PIN 8"): {"1": "4", "2": "1"}. Empty if the header says none."""
    out: dict[str, str] = {}
    for port, pin in _PINOUT.findall(comments or ""):
        out.setdefault(port, pin)
    return out


def read(path, n_ports: int | None = None) -> Network:
    """Read a Touchstone file into a :class:`Network` (S-parameters at the file's references)."""
    path = Path(path)
    text = path.read_text(encoding="latin-1")
    return parse(text, n_ports or _ports_from_name(path), name=path.stem)


def parse(text: str, n_ports: int | None = None, name: str = "") -> Network:
    unit, ptype, fmt, r_ref = "ghz", "s", "ma", 50.0
    version = 1
    order = None
    matrix = "full"
    refs = None
    comments, numbers = [], []
    keyword_ref_pending = False
    option_seen = False
    in_data = False
    for raw in text.splitlines():
        line, _, comment = raw.partition("!")
        if comment and not in_data:
            comments.append(comment.strip())
        line = line.strip()
        if not line:
            continue
        low = line.lower()
        if low.startswith("["):
            m = re.match(r"\[([^\]]+)\]\s*(.*)$", line)
            if not m:
                raise TouchstoneError(f"bad keyword line: {raw!r}")
            key, val = m.group(1).strip().lower(), m.group(2).strip()
            if key == "version":
                version = 2
            elif key == "number of ports":
                n_ports = int(val)
            elif key == "two-port data order":
                order = val.lower()
            elif key == "matrix format":
                matrix = val.lower()
            elif key == "reference":
                refs = [float(v) for v in val.split()]
                keyword_ref_pending = n_ports is not None and len(refs) < n_ports
            elif key == "network data":
                in_data = True
            elif key == "noise data":
                in_data = False
                keyword_ref_pending = False
                numbers.append(None)  # marker: rest is noise
            elif key == "end":
                break
            # [Number of Frequencies], [Number of Noise Frequencies], [Mixed-Mode Order] ignored
            continue
        if keyword_ref_pending:
            refs += [float(v) for v in line.split()]
            keyword_ref_pending = len(refs) < (n_ports or 0)
            continue
        if low.startswith("#"):
            if option_seen:
                continue  # the spec says later option lines are ignored
            option_seen = True
            toks = low[1:].split()
            k = 0
            while k < len(toks):
                tok = toks[k]
                if tok in _UNITS:
                    unit = tok
                elif tok in ("s", "y", "z"):
                    ptype = tok
                elif tok in ("g", "h"):
                    raise TouchstoneError(f"{tok.upper()}-parameters are not supported")
                elif tok in ("ri", "ma", "db"):
                    fmt = tok
                elif tok == "r":
                    r_ref = float(toks[k + 1])
                    k += 1
                else:
                    raise TouchstoneError(f"unknown option {tok!r}")
                k += 1
            if version == 2:
                in_data = True
            continue
        if version == 2 and not in_data:
            continue
        in_data = True
        numbers.extend(float(v) for v in line.split())
    if n_ports is None:
        raise TouchstoneError("number of ports unknown: name the file .sNp or pass n_ports")
    noise = []
    if None in numbers:
        cut = numbers.index(None)
        noise = numbers[cut + 1:]
        numbers = numbers[:cut]
    n = n_ports
    if matrix == "full":
        per = 1 + 2 * n * n
        idx = [(i, j) for i in range(n) for j in range(n)]
    else:
        per = 1 + n * (n + 1)
        if matrix == "lower":
            idx = [(i, j) for i in range(n) for j in range(i + 1)]
        else:
            idx = [(i, j) for i in range(n) for j in range(i, n)]
    vals = np.asarray(numbers, dtype=float)
    if n == 2 and version == 1:
        # v1 two-port noise block: frequency drops below the last network frequency
        k, last = 0, -np.inf
        while k + per <= vals.size and vals[k] > last:
            last = vals[k]
            k += per
        noise = list(vals[k:])
        vals = vals[:k]
    if vals.size % per:
        raise TouchstoneError(f"{vals.size} numbers do not fill whole {n}-port frequency rows")
    rows = vals.reshape(-1, per)
    f = rows[:, 0] * _UNITS[unit]
    data = _pairs(rows[:, 1:].T, fmt).T  # (n_freq, entries)
    m = np.zeros((f.size, n, n), dtype=complex)
    if n == 2 and matrix == "full":
        two_order = order or "21_12"
        if two_order == "21_12":
            idx = [(0, 0), (1, 0), (0, 1), (1, 1)]
    for k, (i, j) in enumerate(idx):
        m[:, i, j] = data[:, k]
        if matrix != "full":
            m[:, j, i] = data[:, k]
    z0 = np.asarray(refs if refs else [r_ref] * n, dtype=float)
    if refs and len(refs) == 1:
        z0 = np.full(n, refs[0])
    if ptype == "s":
        s = m
    elif ptype == "z":
        zr = m if version == 2 else m * r_ref  # v1 Z and Y data are normalized to R
        s = z2s(zr, z0)
    else:
        yr = m if version == 2 else m / r_ref
        s = y2s(yr, z0)
    net = Network(f, s, z0, name=name, comments="\n".join(c for c in comments if c))
    net.noise = noise
    return net


def write(net: Network, path, fmt: str = "ri", unit: str = "hz", comments: str = "") -> Path:
    """Write S-parameters. Version 1.0 when every port has the same reference, else 2.0."""
    path = Path(path)
    fmt, unit = fmt.lower(), unit.lower()
    if fmt not in ("ri", "ma", "db") or unit not in _UNITS:
        raise ValueError("fmt is ri/ma/db; unit is hz/khz/mhz/ghz")
    n = net.n_ports
    if path.suffix.lower() != f".s{n}p":
        raise ValueError(f"a {n}-port file should end in .s{n}p")
    v2 = not np.allclose(net.z0, net.z0[0], rtol=0, atol=0)
    out = []
    for c in (comments or net.comments).splitlines():
        out.append(f"! {c}")
    if v2:
        out += ["[Version] 2.0"]
    out.append(f"# {unit.upper()} S {fmt.upper()} R {net.z0[0]:.12g}")
    if v2:
        out += [f"[Number of Ports] {n}"]
        if n == 2:
            out.append("[Two-Port Data Order] 21_12")
        out += [f"[Number of Frequencies] {net.f.size}",
                "[Reference] " + " ".join(f"{z:.12g}" for z in net.z0), "[Network Data]"]
    if n == 2:
        order = [(0, 0), (1, 0), (0, 1), (1, 1)]
    else:
        order = [(i, j) for i in range(n) for j in range(n)]
    for k, fr in enumerate(net.f):
        cells = []
        for i, j in order:
            v = net.s[k, i, j]
            if fmt == "ri":
                cells.append(f"{v.real:.12e} {v.imag:.12e}")
            elif fmt == "ma":
                cells.append(f"{abs(v):.12e} {np.degrees(np.angle(v)):.12e}")
            else:
                cells.append(f"{20 * np.log10(max(abs(v), 1e-300)):.12e} "
                             f"{np.degrees(np.angle(v)):.12e}")
        head = f"{fr / _UNITS[unit]:.15g}"
        if n <= 2:
            out.append(head + " " + " ".join(cells))
        else:
            # v1 rule: at most four pairs per line, each matrix row starting a new line
            for i in range(n):
                row = cells[i * n:(i + 1) * n]
                for c in range(0, n, 4):
                    lead = head if (i == 0 and c == 0) else " " * len(head)
                    out.append(lead + " " + " ".join(row[c:c + 4]))
    if v2:
        out.append("[End]")
    path.write_text("\n".join(out) + "\n")
    return path
