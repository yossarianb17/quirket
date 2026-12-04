"""I/O buffer from an IBIS model: :class:`IBISBuffer`, any ``[Model]`` of any ``.ibs`` file.

The pad current is the IBIS behavioural form (``quirket.core.elements.TableStage``): pull-up
and pull-down I-V tables scaled by switching coefficients ``ku``, ``kd`` that ramp when the data
input ``A`` changes, plus both clamp tables, always on, and ``C_comp`` from the die to ``GND``.
The package (``[Pin]`` R/L/C of ``pin``, else ``[Package]``) is R and L in series from the die
to ``PAD`` with C at ``PAD``. Supply current flows through the ``VCC`` / ``GND`` pins; either
left unconnected becomes an ideal rail at the model's reference voltage for the corner.

Switching coefficients: ``ku`` and ``kd`` ramp linearly and in opposition. The ramp time each
way is calibrated (:func:`calibrate_ramp`) so the 20 %-80 % edge of the die into the
``[Ramp]`` fixture (``R_load``, C_comp, no package) takes the file's ``dt``: the fixture load
goes to the pull-down reference for a rising edge and the pull-up reference for a falling one
(for an open-drain buffer, to the pull-up reference both ways; open-source, to the pull-down
reference). That fixture convention is the common reading of the IBIS ``[Ramp]`` keyword
(confirmed: no). Without ``[Ramp]`` the ramp is ``t_ramp``.

Receiver: an input or I/O model drives the digital output ``Y`` from the die voltage against
``Vinh`` / ``Vinl`` (hysteresis between them). ``EN`` (3-state and I/O models) enables the
output; unconnected, the output is always on.

Not modelled: ``[Rising Waveform]`` / ``[Falling Waveform]`` (the V-t curves IBIS 2.1+ gives
for a better ``ku(t)``, ``kd(t)``), ``[Model Selector]``, series models, separate clamp
reference rails (clamps use ``VCC`` / ``GND``), propagation delay beyond ``t_pd``, temperature.
"""

from __future__ import annotations

import math

import numpy as np

from quirket.core.block import Analog, Block, Digital, Param
from quirket.core.elements import IVTable
from quirket.io import ibis


def model_tables(m: ibis.IbisModel, corner: str = "typ") -> dict[str, IVTable | None]:
    """The model's I-V tables at a corner, keyed pullup / pulldown / power_clamp / gnd_clamp;
    a table the model's type does not use (an input's pull-up) is None."""
    kind = m.kind
    use = {"pullup": kind in ("output", "3-state", "io", "open_source"),
           "pulldown": kind in ("output", "3-state", "io", "open_drain"),
           "power_clamp": True, "gnd_clamp": True}
    out = {}
    for name in ibis.TABLES:
        t = m.tables.get(name)
        if t is None or not use[name]:
            out[name] = None
            continue
        v, i = t.at(corner)
        out[name] = IVTable(v, i) if v else None
    return out


def pad_current(tabs, v_hi, v, v_lo, ku, kd):
    """Current into the pad (A) at pad voltage ``v`` with switching coefficients ku, kd."""
    i = 0.0
    for name, k, x in (("pullup", ku, v_hi - v), ("power_clamp", 1.0, v_hi - v),
                       ("pulldown", kd, v - v_lo), ("gnd_clamp", 1.0, v - v_lo)):
        if tabs.get(name) is not None and k:
            i += k * tabs[name](x)[0]
    return i


def load_line(tabs, v_hi, v_lo, r, v_fix, ku, kd):
    """DC pad voltage into ``r`` to ``v_fix``: solves pad current + (v - v_fix) / r = 0."""
    from scipy.optimize import brentq

    def f(v):
        return pad_current(tabs, v_hi, v, v_lo, ku, kd) + (v - v_fix) / r

    lo, hi = min(v_lo, v_fix) - 1.0, max(v_hi, v_fix) + 1.0
    while f(lo) > 0:
        lo -= 1.0
    while f(hi) < 0:
        hi += 1.0
    return brentq(f, lo, hi, xtol=1e-12)


def fixture_edge(tabs, v_hi, v_lo, r, v_fix, c, t_ramp, rising):
    """20 %-80 % time of the die voltage into the ramp fixture (``r`` to ``v_fix``, ``c`` on the
    die) when the switching coefficients ramp over ``t_ramp``. Returns (t2080, v0, v1)."""
    from scipy.integrate import solve_ivp

    def k(t):
        s = min(max(t / t_ramp, 0.0), 1.0)
        return (s, 1.0 - s) if rising else (1.0 - s, s)

    v0 = load_line(tabs, v_hi, v_lo, r, v_fix, *k(0.0))
    v1 = load_line(tabs, v_hi, v_lo, r, v_fix, *k(t_ramp))
    swing = v1 - v0
    tau = r * c
    t_end = t_ramp + 12 * tau + 1e-15
    if c > 0:
        sol = solve_ivp(lambda t, y: [-(pad_current(tabs, v_hi, y[0], v_lo, *k(t))
                                        + (y[0] - v_fix) / r) / c],
                        (0.0, t_end), [v0], method="LSODA", rtol=1e-9, atol=1e-9 * abs(swing),
                        max_step=t_end / 400, dense_output=True)
        tt = np.linspace(0.0, t_end, 8001)
        vv = sol.sol(tt)[0]
    else:
        tt = np.linspace(0.0, t_end, 8001)
        vv = np.array([load_line(tabs, v_hi, v_lo, r, v_fix, *k(t)) for t in tt])
    frac = (vv - v0) / swing

    def cross(level):
        j = int(np.argmax(frac >= level))
        if j == 0:
            return 0.0
        a, b = frac[j - 1], frac[j]
        return tt[j - 1] + (tt[j] - tt[j - 1]) * (level - a) / (b - a)

    return cross(0.8) - cross(0.2), v0, v1


def fixture(m: ibis.IbisModel, corner: str, rising: bool) -> float:
    """The ``[Ramp]`` fixture load's far-end voltage (see the module notes)."""
    v_hi, v_lo = m.rails(corner)
    if m.kind == "open_drain":
        return v_hi
    if m.kind == "open_source":
        return v_lo
    return v_lo if rising else v_hi


def calibrate_ramp(m: ibis.IbisModel, corner: str = "typ", rising: bool = True) -> float | None:
    """Ramp time of the switching coefficients that reproduces the file's 20 %-80 % ``dt`` into
    the ``[Ramp]`` fixture; None when the model has no ramp data for that edge. When even an
    instant switch is slower than ``dt`` (C_comp R_load dominates), the shortest ramp tried."""
    from scipy.optimize import brentq

    key = (id(m), corner, rising)
    if key in _CALIBRATED:
        return _CALIBRATED[key]
    if m.ramp is None:
        return None
    dt = (m.ramp.dt_r if rising else m.ramp.dt_f).at(corner)
    if not dt:
        return None
    tabs = model_tables(m, corner)
    v_hi, v_lo = m.rails(corner)
    r, c = m.ramp.r_load, m.c_comp.at(corner) or 0.0
    v_fix = fixture(m, corner, rising)

    def err(log_t):
        return math.log(fixture_edge(tabs, v_hi, v_lo, r, v_fix, c, math.exp(log_t),
                                     rising)[0] / dt)

    lo, hi = math.log(dt * 1e-3), math.log(dt * 10)
    if err(lo) >= 0:
        t_ramp = math.exp(lo)
    else:
        while err(hi) < 0:
            hi += math.log(10)
        t_ramp = math.exp(brentq(err, lo, hi, xtol=1e-6))
    _CALIBRATED[key] = t_ramp
    return t_ramp


_CALIBRATED: dict[tuple, float] = {}  # by (model object, corner, edge): files are cached


class IBISBuffer(Block):
    """One I/O buffer of an IBIS file (module notes). Pins: PAD, VCC, GND (analog), A (data in),
    EN (enable in), Y (receiver out)."""

    category = "ic"
    confidence = "maker model"
    PAD = Analog()
    VCC = Analog()
    GND = Analog()
    A = Digital()
    EN = Digital()
    Y = Digital(out=True)

    file = Param("", "", "path of the .ibs file")
    model = Param("", "", "[Model] name in the file")
    corner = Param("typ", "", "'typ', 'min' (weak, slow) or 'max' (strong, fast)")
    pin = Param("", "", "package pin for [Pin] R/L/C ('' : [Package] values)")
    package = Param(True, "", "include the package R, L, C")
    init = Param(0, "", "output level at power-up")
    t_pd = Param(0.0, "s", "delay from A to the start of the output ramp")
    t_ramp = Param(1e-9, "s", "switching ramp when the model has no [Ramp]")

    def build(self, b):
        f = ibis.load(self.file)
        m = self.ibis_model = f.model(self.model)
        corner = str(self.corner)
        v_hi = m.rails(corner)[0]
        hi = self.VCC if self.VCC.connected else b.node("vcc")
        lo = self.GND if self.GND.connected else "GND"
        if not self.VCC.connected:
            b.vsource(hi, "GND", v_hi)
        die = b.node("die")
        r, ind, c = f.pin_parasitics(self.pin or None, corner) if self.package else (0, 0, 0)
        if r and ind:
            mid = b.node("pkg")
            b.resistor(die, mid, r)
            b.inductor(mid, self.PAD, ind)
        elif r:
            b.resistor(die, self.PAD, r)
        elif ind:
            b.inductor(die, self.PAD, ind)
        else:
            b.resistor(die, self.PAD, 1e-6)
        if c:
            b.capacitor(self.PAD, lo, c)
        c_comp = m.c_comp.at(corner) or 0.0
        if c_comp:
            b.capacitor(die, lo, c_comp)
        tabs = model_tables(m, corner)
        self.t_rise = calibrate_ramp(m, corner, True) or float(self.t_ramp)
        self.t_fall = calibrate_ramp(m, corner, False) or float(self.t_ramp)
        en = None
        if m.kind in ("3-state", "io", "open_drain", "open_source") and self.EN.connected:
            en = False
        self.out = None
        if m.kind != "input":
            self.out = b.table_driver(die, hi, lo, pullup=tabs["pullup"],
                                      pulldown=tabs["pulldown"],
                                      power_clamp=tabs["power_clamp"],
                                      gnd_clamp=tabs["gnd_clamp"], t_rise=self.t_rise,
                                      t_fall=self.t_fall, init=int(self.init), enable=en)
        else:
            b.table_driver(die, hi, lo, power_clamp=tabs["power_clamp"],
                           gnd_clamp=tabs["gnd_clamp"])
        if m.kind in ("input", "io", "open_drain") and m.vinh and m.vinl and self.Y.connected:
            b.watch(die, high=m.vinh.at(corner), low=m.vinl.at(corner),
                    on_change=self._received)

    def _received(self, level, t):
        self.Y.set(level)

    @Block.on(A)
    def _data(self, level, t):
        if self.out is not None and level in (0, 1):
            self.out.set(level, after=float(self.t_pd))

    @Block.on(EN)
    def _enable(self, level, t):
        if self.out is not None and level in (0, 1):
            self.out.enable(level == 1, after=float(self.t_pd))
