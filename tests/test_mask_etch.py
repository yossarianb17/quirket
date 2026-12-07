"""Solder mask that follows the traces and etched (trapezoid) tracks in cross-sections
(issue #64): the solver's options, the stackup and project settings that reach them, and the
2D solver against openEMS on the issue's F.Cu microstrips (gate G4d, tolerance 3 % on Z0;
reference results in validation/runs/M5-layout/20261207-m5-mask-checks, bench
validation/benches/openems_mask_etch.py).
Decision: vault/Milestones/M5-layout/Decisions/Layout - mask and etch.md."""

import json
from pathlib import Path

import pytest

from quirket.io.kicad_pcb import read_pcb
from quirket.layout.stackup import CrossSection, Stackup, geometry, line_params, stackup_options
from quirket.layout.xsection import Geometry, Rect, microstrip, solve

ROOT = Path(__file__).resolve().parents[1]
REF = ROOT / "validation" / "runs" / "M5-layout" / "20261207-m5-mask-checks" / "openems_mask_etch.json"
MM = 1e-3
W, H, T, MASK = 0.1647e-3, 0.10e-3, 35e-6, 20e-6


def test_filled_mask_is_the_earlier_model():
    """mask_fill 1 is the slab from the substrate to mask + t over the whole width (the same
    model; the grids differ by the mask regions' own lines: 1e-3)."""
    new = microstrip(W, H, 4.2, T, MASK, 3.8, mask_fill=1.0)
    strip = Rect(-W / 2, H, W / 2, H + T, 1.0)
    side, top = W / 2 + 15 * H, 30 * H
    old = solve(Geometry(-side, side, 0.0, top, [(0.0, H, 4.2), (H, H + MASK + T, 3.8)],
                         [strip], ground_bottom=True), min(W, H) / 1000, H / 4, 1.15)
    assert new.z0 == pytest.approx(old.z0, rel=1e-3)


def test_conformal_mask_and_etch_move_z_the_right_way():
    bare = microstrip(W, H, 4.2, T).z0
    fill = microstrip(W, H, 4.2, T, MASK, 3.8, mask_fill=1.0).z0
    half = microstrip(W, H, 4.2, T, MASK, 3.8, mask_fill=0.5).z0
    conf = microstrip(W, H, 4.2, T, MASK, 3.8, mask_fill=0.0).z0
    assert bare > conf > half > fill  # less mask in the field, higher Z
    etched = microstrip(W, H, 4.2, T, etch=0.5).z0
    assert etched > bare * 1.01  # a narrower top: less C


def test_trapezoid_conductor_grid():
    """A trapezoid's nodes: full width at the foot, narrower by the inset at the top."""
    import numpy as np

    r = Rect(0.0, 0.0, 10.0, 2.0, 1.0, inset_top=2.0)
    xs, ys = np.arange(0.0, 10.5, 1.0), np.array([0.0, 1.0, 2.0])
    m = r.inside(xs, ys)
    assert m[0].sum() == 11 and m[1].sum() == 9 and m[2].sum() == 7


@pytest.mark.parametrize(("cfg", "want"), [
    ({"mask_fill": "conformal"}, {"mask_fill": 0.0}), ({"mask_fill": "fill"}, {"mask_fill": 1.0}),
    ({"mask_fill": 0.3, "etch": 0.5}, {"mask_fill": 0.3, "etch": 0.5}), ({}, {})])
def test_options(cfg, want):
    assert stackup_options(cfg, "[layout]") == want


@pytest.mark.parametrize("cfg", [{"mask_fill": "some"}, {"mask_fill": 2}, {"etch": -1}])
def test_bad_options(cfg):
    with pytest.raises(ValueError, match=r"\[layout\]"):
        stackup_options(cfg, "[layout]")


def _board(tmp_path) -> Path:
    p = tmp_path / "ms.kicad_pcb"
    p.write_text("""(kicad_pcb (version 20240108) (generator pcbnew)
  (layers (0 "F.Cu" signal) (31 "B.Cu" signal))
  (setup (stackup (layer "F.Mask" (type "Top Solder Mask") (thickness 0.02) (epsilon_r 3.8))
      (layer "F.Cu" (type "copper") (thickness 0.035))
      (layer "dielectric 1" (type "core") (thickness 0.1) (epsilon_r 4.2))
      (layer "B.Cu" (type "copper") (thickness 0.035))))
  (net 0 ""))""")
    return p


def test_stackup_geometry_takes_the_options(tmp_path):
    """On a board: the mask layer becomes regions that follow the trace; etch narrows the
    track's top (F.Cu stands on the core below it); the cache key tells the cases apart."""
    pcb = read_pcb(_board(tmp_path))
    xs = CrossSection("F.Cu", 0.1647, "microstrip", None, "B.Cu", None, None)
    zs, keys = {}, set()
    for fill, etch in ((None, 0.0), (0.0, 0.0), (1.0, 0.0), (None, 0.5)):
        pcb.mask_fill, pcb.etch = fill, etch
        st = Stackup.from_pcb(pcb)
        keys.add(st.key())
        geo = geometry(st, xs)
        if fill is None:
            assert not geo.regions
        else:
            assert len(geo.regions) == 2  # the coat over the substrate and around the trace
        strip = next(c for c in geo.conductors if c.v > 0)
        assert strip.inset_top == pytest.approx(etch * 0.035 * MM) and strip.inset_bottom == 0
        zs[(fill, etch)] = line_params(st, xs).z0
    assert len(keys) == 4
    assert zs[(0.0, 0.0)] > zs[(1.0, 0.0)] and zs[(None, 0.5)] > zs[(None, 0.0)]


def test_project_layout_options_reach_the_stackup(tmp_path):
    from quirket.project import load

    (tmp_path / "b.net").write_text('(export (version "E") (components) (nets))')
    board = _board(tmp_path)
    (tmp_path / "quirket.toml").write_text(f"""
[board]
netlist = "b.net"
pcb = "{board.name}"
[layout]
nets = "all"
mask_fill = "conformal"
etch = 0.5
""")
    pr = load(tmp_path / "quirket.toml")
    _sig, _pw, _opts, pcb = pr._layout_plan()
    st = Stackup.from_pcb(pcb)
    assert (st.mask_fill, st.etch) == (0.0, 0.5)


def _ours(case: dict) -> float:
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "bench", ROOT / "validation" / "benches" / "openems_mask_etch.py")
    bench = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bench)
    from quirket.layout.xsection import solve_matrix

    geo = bench.case_geometry(case["w_mm"], case["gap_mm"], case["mask_fill"], case["etch"])
    hmin, hmax = bench.T * MM / 40, case["w_mm"] * MM / 4
    if case["mode"] == "single":
        return solve(geo, hmin, hmax, 1.15).z0
    return solve_matrix(geo, hmin, hmax, 1.15).modes()[case["mode"]]["z0"]


@pytest.mark.skipif(not REF.exists(), reason="openEMS reference not recorded")
@pytest.mark.parametrize("name", sorted(json.loads(REF.read_text())["cases"])
                         if REF.exists() else [])
def test_against_openems(name):
    """Gate G4d: the 2D solver within 3 % of openEMS (fine mesh) on each case."""
    case = json.loads(REF.read_text())["cases"][name]
    assert _ours(case) == pytest.approx(case["fine"]["z0"], rel=0.03)
