"""Power planes as cavities (quirket.layout.cavity): a rectangular plane pair against the
closed-form cavity modes and the cavity-model impedance (double sum of modes with port
widths), the same RLC grid in ngspice AC, the DC network against the DC model, and a PDN
check at a rail that now sees the plane's resonance.
Decision: vault/Milestones/M8-mixed-signal/Decisions/PDN - plane cavity.md."""

import math

import numpy as np
import pytest

from quirket import Circuit
from quirket.blocks import Capacitor, Inductor, Resistor, VSource
from quirket.io import ngspice
from quirket.io.kicad_pcb import read_pcb
from quirket.layout import build_graph
from quirket.layout.cavity import PlaneNetwork, extract_cavity, surface_z
from quirket.layout.netlist import LayoutOptions
from quirket.layout.plane import extract_power
from quirket.layout.stackup import RHO_CU, Stackup
from quirket.pdn import impedance

needs_ngspice = pytest.mark.skipif(not ngspice.available(), reason="ngspice not installed")
C0 = 299_792_458.0
A, B, D, ER = 40.0, 30.0, 0.2, 4.3  # mm, mm, mm, -
PORTS = ((5.0, 5.0), (30.0, 20.0))


def plane_pair(tand=0.0, pad=1.0) -> str:
    """P on F.Cu over GND on B.Cu, A x B mm, D mm apart; a 1 mm pad of P at each port."""
    fps = ""
    for k, (x, y) in enumerate(PORTS):
        fps += (f'(footprint "x" (layer "F.Cu") (at {x} {y} 0) (property "Reference" "J{k + 1}")'
                f' (pad "1" smd rect (at 0 0 0) (size {pad} {pad}) (layers "F.Cu") (net 1 "P")))\n')

    def rect(x0, y0, x1, y1):
        return f"(pts (xy {x0} {y0}) (xy {x1} {y0}) (xy {x1} {y1}) (xy {x0} {y1}))"

    return f"""(kicad_pcb (version 20240108) (generator pcbnew)
  (setup (stackup (layer "F.Cu" (type "copper") (thickness 0.035))
      (layer "dielectric 1" (type "core") (thickness {D}) (epsilon_r {ER}) (loss_tangent {tand}))
      (layer "B.Cu" (type "copper") (thickness 0.035))))
  (layers (0 "F.Cu" signal) (31 "B.Cu" signal))
  (net 0 "") (net 1 "P") (net 2 "GND")
  {fps}
  (zone (net 1) (net_name "P") (layer "F.Cu") (filled_polygon (layer "F.Cu") {rect(0, 0, A, B)}))
  (zone (net 2) (net_name "GND") (layer "B.Cu") (filled_polygon (layer "B.Cu") {rect(0, 0, A, B)}))
)"""


PINS = [("J1", "1"), ("J2", "1")]


def _load(tmp_path, tand=0.0):
    p = tmp_path / "pp.kicad_pcb"
    p.write_text(plane_pair(tand))
    pcb = read_pcb(p)
    return pcb, Stackup.from_pcb(pcb), build_graph(pcb, "P")


def _cavity_model(f, pi, pj, tand, w=1e-3, m_max=150):
    """Cavity-model impedance between square ports of width w (Okoshi; Lei et al.):
    j w mu d / (a b) sum chi_m chi_n cos.. cos.. sinc^2 sinc^2 / (k_mn^2 - k^2)."""
    a, b, d = A * 1e-3, B * 1e-3, D * 1e-3
    mu, eps = 4e-7 * math.pi, 8.8541878128e-12 * ER
    m = np.arange(m_max)[:, None]
    n = np.arange(m_max)[None, :]
    km, kn = m * math.pi / a, n * math.pi / b

    def chi(k):
        return np.where(k == 0, 1.0, 2.0)

    def sinc(x):
        return np.sinc(x / math.pi)

    (xi, yi), (xj, yj) = (np.array(pi) * 1e-3, np.array(pj) * 1e-3)
    terms = (chi(m) * chi(n) * np.cos(km * xi) * np.cos(kn * yi) * np.cos(km * xj)
             * np.cos(kn * yj) * sinc(km * w / 2) ** 2 * sinc(kn * w / 2) ** 2)
    out = []
    for fr in np.atleast_1d(f):
        om = 2 * math.pi * fr
        k2 = om**2 * mu * eps * (1 - 1j * tand)
        out.append(1j * om * mu * d / (a * b) * np.sum(terms / (km**2 + kn**2 - k2)))
    return np.array(out)


def test_cavity_modes_match_the_closed_form(tmp_path):
    """Lowest five modes of the 40 x 30 mm pair within 0.5 % (0.5 mm grid)."""
    pcb, st, g = _load(tmp_path)
    cav = extract_cavity(pcb, st, g, "P", PINS, PINS[0], h=0.5)
    got = cav.resonances(5)
    a, b = A * 1e-3, B * 1e-3
    want = sorted(C0 / (2 * math.sqrt(ER)) * math.hypot(m / a, n / b)
                  for m in range(4) for n in range(4))[1:6]
    assert got == pytest.approx(want, rel=5e-3)


def test_impedance_matches_the_cavity_model(tmp_path):
    """Self and transfer impedance of the lossy pair (tan d 0.02, DC sheet resistance only)
    against the cavity model: 0.3 dB up to 1 GHz (the first mode is at 1.8 GHz), the transfer impedance's first
    three peaks within 1 % in frequency and 1.5 dB in height."""
    pcb, st, g = _load(tmp_path, tand=0.02)
    cav = extract_cavity(pcb, st, g, "P", PINS, PINS[0], h=0.5, skin=False)
    low = np.logspace(7, math.log10(3e8), 25)
    z11 = cav.z_port(low, "P")
    r11 = _cavity_model(low, PORTS[0], PORTS[0], 0.02)
    assert 20 * np.log10(np.abs(z11 / r11)) == pytest.approx(0, abs=0.3)
    fz = np.logspace(8, 9.3, 200)
    z11, r11 = np.abs(cav.z_port(fz, "P")), np.abs(_cavity_model(fz, PORTS[0], PORTS[0], 0.02))
    assert fz[np.argmin(z11)] == pytest.approx(fz[np.argmin(r11)], rel=0.03)  # 1.5 % seen
    assert 20 * math.log10(z11.min() / r11.min()) == pytest.approx(0, abs=1.0)
    f = np.linspace(1.5e9, 3.4e9, 381)
    z21 = np.abs(cav.z_port(f, "P", "P@J2.1"))
    r21 = np.abs(_cavity_model(f, PORTS[0], PORTS[1], 0.02))

    def peaks(m):
        k = [i for i in range(1, m.size - 1) if m[i] > m[i - 1] and m[i] >= m[i + 1]]
        return [(f[i], m[i]) for i in k]

    got, want = peaks(z21), peaks(r21)
    assert len(got) == len(want) >= 3
    for (fg, zg), (fw, zw) in zip(got, want, strict=True):
        assert fg == pytest.approx(fw, rel=0.01)
        assert 20 * math.log10(zg / zw) == pytest.approx(0, abs=1.5)


@needs_ngspice
def test_grid_matches_ngspice_ac(tmp_path):
    """The same R, L, C grid in ngspice AC: impedance at a port within 1e-4."""
    pcb, st, g = _load(tmp_path)
    cav = extract_cavity(pcb, st, g, "P", PINS, PINS[0], h=1.0, skin=False)
    deck = cav.spice_grid("P@J2.1") + "\n.ac dec 8 1e6 5e9\n.end\n"
    fr, vec = ngspice.run_ac(deck)
    node = f"n{cav.ports[cav.port_names.index('P@J2.1')]}"
    z = cav.z_port(fr, "P@J2.1")
    assert np.max(np.abs(z / vec[node] - 1)) < 1e-4


def test_dc_network_is_the_dc_model(tmp_path):
    pcb, st, g = _load(tmp_path)
    cav = extract_cavity(pcb, st, g, "P", PINS, PINS[0], h=1.0)
    pm = extract_power(pcb, st, g, "P", PINS, PINS[0], h=1.0)
    gdc = cav.y(0.0).real
    assert 1 / -gdc[0, 1] == pytest.approx(pm.resistance("P", "P@J2.1"), rel=1e-9)


def test_surface_impedance_limits():
    t = 35e-6
    assert surface_z(1.0, t).real == pytest.approx(RHO_CU / t, rel=1e-6)
    zs = surface_z(10e9, t)
    delta = math.sqrt(RHO_CU / (math.pi * 10e9 * 4e-7 * math.pi))
    assert zs == pytest.approx((1 + 1j) * RHO_CU / delta, rel=1e-6)


def _rail(cav=None, pm=None):
    """A regulator at J1 and a 100 nF decap (0.5 nH) at J2; the plane between them, or the
    two pins joined directly."""
    c = Circuit("pdn")
    far = "P@J2.1" if cav is not None else "P"
    c.add(VSource("VRM", p="vrm", n="GND", dc=1.0))
    c.add(Resistor("RV", a="vrm", b="x", value=5e-3))
    c.add(Inductor("LV", a="x", b="P", value=10e-9))
    c.add(Capacitor("C1", a=far, b="GND", c=100e-9, esr=10e-3, esl=0.5e-9))
    if cav is not None:
        c.add(PlaneNetwork("plane:P", pm, cav))
    return c


def test_pdn_at_the_rail_sees_the_plane(tmp_path):
    """pdn.impedance with the plane in the circuit is the cavity's two-port loaded by the
    regulator at J1 and the decap at J2 (1e-6), runs into the lumped answer plus the plane's
    capacitance at low frequency (1 %), and has cavity peaks above 1 GHz that the lumped
    circuit does not."""
    pcb, st, g = _load(tmp_path, tand=0.02)
    pm = extract_power(pcb, st, g, "P", PINS, PINS[0], h=1.0)
    cav = extract_cavity(pcb, st, g, "P", PINS, PINS[0], h=1.0)
    f = np.logspace(5, math.log10(5e9), 400)
    lumped = impedance(_rail(), "P", f)
    circuit = _rail(cav, pm)
    plane = impedance(circuit, "P", f)
    w = 2j * np.pi * f
    y_vrm = 1 / (5e-3 + w * 10e-9)
    y_cap = 1 / (10e-3 + w * 0.5e-9 + 1 / (w * 100e-9))
    want = np.array([np.linalg.inv(cav.y(fk) + np.diag([yv, yc]))[0, 0]
                     for fk, yv, yc in zip(f, y_vrm, y_cap, strict=True)])
    assert np.abs(plane.z / want - 1).max() < 1e-6
    c_plane = 8.8541878128e-12 * ER * A * B * 1e-6 / (D * 1e-3)
    zl = 1 / (y_vrm[:5] + y_cap[:5] + w[:5] * c_plane)
    assert np.abs(plane.z[:5] / zl - 1).max() < 0.01
    assert [p for p, _z in plane.peaks() if p > 1e9]
    assert not [p for p, _z in lumped.peaks() if p > 1e9]
    from quirket.pdn import plane_resonances

    assert plane_resonances(circuit, "P", 3) == pytest.approx(list(cav.resonances(3)))


def test_layout_options_read_plane_ac():
    o = LayoutOptions.from_config({"power": ["+3V3"], "plane_ac": True, "plane_ref": "GNDA",
                                   "plane_ac_cell": 0.5})
    assert o.plane_ac and o.plane_ref == "GNDA" and o.plane_ac_cell == 0.5
    with pytest.raises(ValueError, match="unknown keys"):
        LayoutOptions.from_config({"power": ["+3V3"], "plane_acc": True})


def test_project_layout_with_plane_ac_builds_and_runs(tmp_path):
    """The [layout] path: a project with plane_ac puts a PlaneNetwork on its power net, runs
    its transient as before (the DC network) and solves an AC impedance at the rail."""
    from pathlib import Path

    from quirket.project import load

    mini = Path(__file__).parent / "fixtures" / "kicad_mini"
    (tmp_path / "quirket.toml").write_text(f"""
[board]
netlist = "{(mini / 'mini.net').as_posix()}"
pcb = "{(mini / 'mini.kicad_pcb').as_posix()}"
[[supply]]
name = "V5"
net = "+5V"
volts = 5.0
[layout]
nets = ["SIG"]
power = ["+5V"]
plane_ac = true
""")
    p = load(tmp_path / "quirket.toml")
    c = p.build()
    assert isinstance(c.blocks["plane:+5V"], PlaneNetwork)
    assert "+5V" in p.layout.cavities
    r = c.run(20e-9, record="all")
    assert r.v("SIG@R2.1").y[-1] == pytest.approx(5.0 * 2 / 3, rel=1e-3)
    z = impedance(p.build(), "SIG", [1e6, 1e8])
    assert np.all(np.isfinite(z.mag))
