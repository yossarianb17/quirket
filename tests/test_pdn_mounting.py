"""Mounting inductance in the PDN (issue #65): a power net's tracks carry their inductance over
the reference plane and its vias are split by layer with their barrels, so a decoupling
capacitor's distance from a pin shows in the impedance there.

References: the track inductance per length against Hammerstad and Jensen's closed-form
microstrip in air (L' = Z0_air / c0, with their thickness correction; 3 %), at 1, 3, 10 and
20 mm; the assembled network against ngspice AC on its own R-L-C grid (1e-6); the via barrels
are Johnson and Graham's closed form (not validated against a field solve: stated, as the
via capacitance note asks).
Decision: vault/Milestones/M8-mixed-signal/Decisions/PDN - plane cavity.md."""

import math

import numpy as np
import pytest

from quirket.io import ngspice
from quirket.io.kicad_pcb import read_pcb
from quirket.layout import build_graph
from quirket.layout.cavity import extract_cavity
from quirket.layout.stackup import Stackup
from quirket.layout.via import via_inductance

needs_ngspice = pytest.mark.skipif(not ngspice.available(), reason="ngspice not installed")
C0 = 299_792_458.0
H, W, T = 0.2, 0.3, 0.035  # mm: F.Cu to the In1 ground plane, track width, copper
X0, Y0 = 10.0, 15.0
PINS = [("U1", "1"), ("C1", "1")]


def decap_board(d: float, via: bool = False) -> str:
    """4 layers: F.Cu, 0.2 mm prepreg, In1 GND plane, 1.2 mm core, In2, prepreg, B.Cu. U1's
    supply pin at (10, 15) and C1's supply pad ``d`` mm away on F.Cu, joined by a 0.3 mm track
    of net P. ``via``: the pin is reached by a via from In2 instead (a track there runs to
    the via under the pin)."""
    def pad(ref, x, layer="F.Cu"):
        return (f'(footprint "x" (layer "F.Cu") (at {x} {Y0} 0) (property "Reference" "{ref}")'
                f' (pad "1" smd rect (at 0 0 0) (size 0.5 0.5) (layers "{layer}") '
                f'(net 1 "P")))\n')

    via_txt = ""
    track = (f'(segment (start {X0} {Y0}) (end {X0 + d} {Y0}) (width {W}) (layer "F.Cu") '
             '(net 1))')
    if via:
        via_txt = f'(via (at {X0} {Y0}) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net 1))'
        track = (f'(segment (start {X0} {Y0}) (end {X0 + d} {Y0}) (width {W}) (layer "In2.Cu") '
                 '(net 1))')
    c_layer = "In2.Cu" if via else "F.Cu"
    return f"""(kicad_pcb (version 20240108) (generator pcbnew)
  (general (thickness 1.6))
  (layers (0 "F.Cu" signal) (1 "In1.Cu" signal) (2 "In2.Cu" signal) (31 "B.Cu" signal))
  (setup (stackup (layer "F.Cu" (type "copper") (thickness {T}))
      (layer "dielectric 1" (type "prepreg") (thickness {H}) (epsilon_r 4.3))
      (layer "In1.Cu" (type "copper") (thickness {T}))
      (layer "dielectric 2" (type "core") (thickness 1.06) (epsilon_r 4.3))
      (layer "In2.Cu" (type "copper") (thickness {T}))
      (layer "dielectric 3" (type "prepreg") (thickness {H}) (epsilon_r 4.3))
      (layer "B.Cu" (type "copper") (thickness {T}))))
  (net 0 "") (net 1 "P") (net 2 "GND")
  {pad("U1", X0)}
  {pad("C1", X0 + d, c_layer)}
  {track}
  {via_txt}
  (zone (net 2) (net_name "GND") (layer "In1.Cu")
    (filled_polygon (layer "In1.Cu") (pts (xy 0 0) (xy 40 0) (xy 40 30) (xy 0 30))))
)"""


def _cavity(tmp_path, d, via=False, inductance=True):
    p = tmp_path / f"decap_{d}_{via}.kicad_pcb"
    p.write_text(decap_board(d, via))
    pcb = read_pcb(p)
    st = Stackup.from_pcb(pcb)
    g = build_graph(pcb, "P")
    return extract_cavity(pcb, st, g, "P", PINS, PINS[0], h=1.0, inductance=inductance), st


def _loop_l(cav, f=100e6):
    """Inductance seen at the pin with the capacitor's pad shorted (H)."""
    z = 1.0 / cav.y(f)[0, 0]
    return z.imag / (2 * math.pi * f)


def hammerstad_l(w, h, t):
    """Microstrip inductance per metre in air (Hammerstad and Jensen 1980, with the
    thickness correction for er = 1): Z0_air / c0."""
    u = w / h
    du = t / (math.pi * h) * math.log(1 + 4 * math.e / (t / h / math.tanh(math.sqrt(6.517 * u)) ** 2))
    u += du
    fu = 6 + (2 * math.pi - 6) * math.exp(-((30.666 / u) ** 0.7528))
    z_air = 60 * math.log(fu / u + math.sqrt(1 + 4 / u**2))
    return z_air / C0


def test_track_inductance_grows_with_distance_as_the_closed_form(tmp_path):
    """L at the pin, capacitor pad shorted, at 1, 3, 10 and 20 mm: linear in the distance,
    with the slope of a microstrip over the In1 plane (3 %)."""
    ls = {d: _loop_l(_cavity(tmp_path, d)[0]) for d in (1.0, 3.0, 10.0, 20.0)}
    ref = hammerstad_l(W, H, T)
    for d, lv in ls.items():
        assert lv / (d * 1e-3) == pytest.approx(ref, rel=0.03), d
    assert ls[20.0] > ls[10.0] > ls[3.0] > ls[1.0] > 0


def test_without_inductance_the_distance_does_not_show(tmp_path):
    """The earlier model (``inductance=False``): only the track's resistance."""
    for d in (1.0, 20.0):
        cav, _st = _cavity(tmp_path, d, inductance=False)
        assert abs(_loop_l(cav)) < 1e-15


def test_via_barrel_is_in_the_loop(tmp_path):
    """The pin reached through a via from In2: the via's barrel from F.Cu down to In2
    (Johnson and Graham over the distance between the layers' mid-planes) adds to the track's
    own inductance."""
    d = 10.0
    cav, st = _cavity(tmp_path, d, via=True)
    plain, _ = _cavity(tmp_path, d, via=False)
    f_cu, in2 = st.copper("F.Cu"), st.copper("In2.Cu")
    span = (in2.z_top + in2.z_bot) / 2 - (f_cu.z_top + f_cu.z_bot) / 2
    # the barrel is split at In1 (the via crosses it): two pieces
    in1 = st.copper("In1.Cu")
    mid1 = (in1.z_top + in1.z_bot) / 2
    l_via = (via_inductance(mid1 - (f_cu.z_top + f_cu.z_bot) / 2, 0.3)
             + via_inductance((in2.z_top + in2.z_bot) / 2 - mid1, 0.3))
    assert span > 1.0
    l_track = _loop_l(cav) - l_via
    assert l_track > 0  # In2's track over In1 (1.06 mm below it): more than F.Cu's 0.2 mm
    assert _loop_l(cav) > _loop_l(plain)
    assert np.isclose(_loop_l(cav), l_track + l_via)


@needs_ngspice
def test_network_matches_ngspice(tmp_path):
    """The assembled R-L network (track and via edges with their inductance) as ngspice AC."""
    cav, _st = _cavity(tmp_path, 10.0, via=True)
    other = cav.ports[cav.port_names.index("P@C1.1")]
    deck = cav.spice_grid("P", "decap track") + f"\nVS n{other} 0 0\n.ac dec 4 1e6 1e9\n.end\n"
    fr, vec = ngspice.run_ac(deck)
    node = f"n{cav.ports[cav.port_names.index('P')]}"
    ours = np.array([1.0 / cav.y(fk)[0, 0] for fk in fr])
    assert np.max(np.abs(vec[node] / ours - 1)) < 1e-6
