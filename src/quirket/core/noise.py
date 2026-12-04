"""Small-signal noise analysis (SPICE ``.noise``): output noise density over frequency, each
element's share, and the input-referred density.

At the DC operating point every noisy element is a set of uncorrelated current sources (one-
sided PSD, A^2/Hz) between two nodes: resistors 4kT/R; junction diodes shot noise 2q|I| (and
4kT/RS); BJTs collector and base shot noise 2q|Ic|, 2q|Ib| (and 4kT/R of RB, RC, RE); MOSFETs
channel thermal noise (8/3) kT gm (and the series resistances); driver stages and switches
4kT g of their conductance in the state the analysis linearises at. An element of any other
kind adds sources through a ``noise_sources(x_op, temp)`` method returning ``[(label, node a,
node b, psd)]`` (node indices, -1 ground; psd a number or a function of frequency in Hz).

One adjoint solve per frequency, ``A^T y = e_out``, gives the transimpedance from every node
to the output, so the cost does not grow with the number of sources. Flicker noise is not
modelled (the device cards refuse KF and AF), nor noise of behavioural amplifiers and
S-parameter blocks (give them ``noise_sources``).
Decision: vault/Milestones/M8-mixed-signal/Decisions/Engine - noise.md.
"""

from __future__ import annotations

import math

import numpy as np
import scipy.sparse.linalg as spla

from quirket.core import elements as E

K_B = 1.380649e-23
Q_E = 1.602176634e-19
T_NOM = 300.15  # SPICE's nominal 27 C


def _v(x, i):
    return float(x[i]) if i >= 0 else 0.0


def element_sources(e, x, temp=T_NOM) -> list[tuple[str, int, int, object]]:
    """The noise current sources of element ``e`` at operating point ``x``."""
    from quirket.core import devices as D

    kt4 = 4.0 * K_B * temp
    hook = getattr(e, "noise_sources", None)
    if hook is not None:
        return list(hook(x, temp))
    out = []
    if isinstance(e, E.Resistor):
        out.append(("thermal", e.ix[0], e.ix[1], kt4 / e.r))
    elif isinstance(e, E.Switch):
        a, b = e.ix
        t = getattr(e, "t_ac", 0.0)
        g = e.g_off + (e.g_on - e.g_off) * e.s(t)
        if g > 0:
            out.append(("thermal", a, b, kt4 * g))
    elif isinstance(e, E.SwitchedStage):
        hi, o, lo = e.ix
        t = getattr(e, "t_ac", 0.0)
        s = e.s(t)
        en = 1.0 if e.e is None else e.e(t)
        if e.g_up * s * en > 0:
            out.append(("thermal up", hi, o, kt4 * e.g_up * s * en))
        if e.g_dn * (1 - s) * en > 0:
            out.append(("thermal down", o, lo, kt4 * e.g_dn * (1 - s) * en))
    elif isinstance(e, E.Diode):
        a, k = e.ix
        vd = _v(x, a) - _v(x, k)
        i = e.i_s * (math.exp(min(vd / e.nvt, 200.0)) - 1.0)
        out.append(("shot", a, k, 2.0 * Q_E * abs(i)))
    elif isinstance(e, D.JunctionDiode):
        a, k, ai = e.ix
        i, _g = e.current(_v(x, ai) - _v(x, k))
        out.append(("shot", ai, k, 2.0 * Q_E * abs(i)))
        if e.p["rs"] > 0:
            out.append(("thermal rs", a, ai, kt4 / e.p["rs"]))
    elif isinstance(e, D.BJT):
        c, b, em, ci, bi, ei = e.ix
        vbe, vbc = e._volts(x)
        cc, cb = e._core(vbe, vbc)[:2]
        out.append(("shot ic", ci, ei, 2.0 * Q_E * abs(cc)))
        out.append(("shot ib", bi, ei, 2.0 * Q_E * abs(cb)))
        for lab, r, n1, n2 in (("rb", e.p["rb"], b, bi), ("rc", e.p["rc"], c, ci),
                               ("re", e.p["re"], em, ei)):
            if r > 0:
                out.append((f"thermal {lab}", n1, n2, kt4 / r))
    elif isinstance(e, D.MOSFET):
        d, g, s, di, gi, si = e.ix
        sp_ = e.pol
        vd, vg, vs = _v(x, di), _v(x, gi), _v(x, si)
        vgs, vds = sp_ * (vg - vs), sp_ * (vd - vs)
        if vds >= 0:
            _i, gm, _gds = e._ids(vgs, vds)
        else:
            _i, gm, _gds = e._ids(sp_ * (vg - vd), -vds)
        if gm > 0:
            out.append(("channel", di, si, kt4 * 2.0 / 3.0 * gm))
        for lab, r, n1, n2 in (("rd", e.p["rd"], d, di), ("rg", e.p["rg"], g, gi),
                               ("rs", e.p["rs"], s, si)):
            if r > 0:
                out.append((f"thermal {lab}", n1, n2, kt4 / r))
    return out


class NoiseResult:
    """``f`` (Hz); ``total`` output noise PSD (V^2/Hz); ``by_element`` {element: PSD};
    ``gain`` |V_out / V_in| when an input source was named."""

    def __init__(self, f, total, by_element, gain=None, out=""):
        self.f, self.total, self.by_element, self.gain, self.out = f, total, by_element, gain, out

    def density(self) -> np.ndarray:
        """Output noise density, V/sqrt(Hz)."""
        return np.sqrt(self.total)

    def input_density(self) -> np.ndarray:
        """Input-referred noise density (V/sqrt(Hz)): output density over the gain."""
        if self.gain is None:
            raise ValueError("name an input source (input=...) for input-referred noise")
        return np.sqrt(self.total) / np.maximum(self.gain, 1e-300)

    def integrated(self, f1=None, f2=None, which="output") -> float:
        """RMS noise (V) over [f1, f2] (trapezoid on the analysis points; log-spaced points
        cover a wide band well)."""
        f = self.f
        y = self.total if which == "output" else self.input_density() ** 2
        m = np.ones(f.size, dtype=bool)
        if f1 is not None:
            m &= f >= f1
        if f2 is not None:
            m &= f <= f2
        return float(math.sqrt(np.trapezoid(y[m], f[m])))

    def top(self, n=5, at=None) -> list[tuple[str, float]]:
        """The ``n`` largest contributors (share of the total PSD) at frequency ``at``
        (default: over the whole band, integrated)."""
        if at is None and self.f.size == 1:
            at = float(self.f[0])
        if at is None:
            tot = {k: float(np.trapezoid(v, self.f)) for k, v in self.by_element.items()}
        else:
            k = int(np.argmin(np.abs(self.f - at)))
            tot = {name: float(v[k]) for name, v in self.by_element.items()}
        s = sum(tot.values()) or 1.0
        return sorted(((k, v / s) for k, v in tot.items()), key=lambda kv: -kv[1])[:n]


def noise(circuit, freqs, out, ref=None, input=None, temp=T_NOM, gmin=1e-12) -> NoiseResult:
    """Noise analysis of ``circuit`` at its DC operating point: the output is ``v(out) -
    v(ref)``; ``input`` (a voltage source block or element name) adds the gain for input-
    referred noise."""
    from quirket.rf.analysis import _engine, _ix

    freqs = np.atleast_1d(np.asarray(freqs, dtype=float))
    engine, index, x_op = _engine(circuit, gmin)
    n = engine.n
    e_out = np.zeros(n, dtype=complex)
    io = _ix(index, str(out))
    if io >= 0:
        e_out[io] += 1.0
    if ref is not None:
        ir = _ix(index, str(ref))
        if ir >= 0:
            e_out[ir] -= 1.0
    src_row = None
    if input is not None:
        cand = [e for e in engine.el if isinstance(e, E.VSource)
                and (e.name == input or e.name.split(".")[0] == input)]
        if not cand:
            raise ValueError(f"no voltage source {input!r} for input-referred noise")
        src_row = cand[0].br[0]
    sources = []
    for e in engine.el:
        for lab, a, b, psd in element_sources(e, x_op, temp):
            sources.append((e.name, lab, a, b, psd))
    matrix = engine.small_signal(x_op)
    total = np.zeros(freqs.size)
    by: dict[str, np.ndarray] = {}
    gain = np.zeros(freqs.size) if src_row is not None else None
    for k, fr in enumerate(freqs):
        a = matrix(2.0 * math.pi * float(fr)).tocsc()
        if engine.dense:
            y = np.linalg.solve(a.toarray().T, e_out)
        else:
            y = spla.splu(a.T.tocsc()).solve(e_out)
        for name, _lab, ia, ib, psd in sources:
            h = (y[ia] if ia >= 0 else 0.0) - (y[ib] if ib >= 0 else 0.0)
            p = psd(fr) if callable(psd) else psd
            c = abs(h) ** 2 * p
            total[k] += c
            arr = by.get(name)
            if arr is None:
                arr = by[name] = np.zeros(freqs.size)
            arr[k] += c
        if src_row is not None:
            gain[k] = abs(y[src_row])  # d v_out / d V_source (adjoint at the branch row)
    return NoiseResult(freqs, total, by, gain, str(out))
