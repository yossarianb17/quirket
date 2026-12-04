"""Batched device models (quirket.core.batch) equal the scalar models to rounding error.

The scalar models are the ones validated against ngspice; harmonic balance evaluates the
batched forms, so each is held to its scalar model here on random node voltages and Newton
histories, with junction limiting active, both polarities and the optional terms switched on.
"""

import numpy as np
import pytest

from quirket.core import batch
from quirket.core.devices import BJT, JFET, MOSFET, JunctionDiode
from quirket.core.elements import Acc

N_NODES, S = 7, 9


def _ix(rng, k):
    # node indices, some grounded (-1), distinct where they are internal terminals
    return [int(v) for v in rng.choice(np.arange(-1, N_NODES), size=k, replace=False)]


def _devices(rng):
    out = []
    diode_cards = [{}, {"n": 1.8, "isr": 1e-10, "nr": 2.0, "ikf": 0.05, "cjo": 2e-12, "tt": 5e-9},
                   {"bv": 5.1, "ibv": 1e-3, "nbv": 1.5, "cjo": 1e-12, "m": 0.4, "vj": 0.7}]
    for i, card in enumerate(diode_cards * 2):
        out.append(JunctionDiode(f"D{i}", "a", "k", "ai", **card))
    bjt_cards = [{}, {"is": 2e-15, "bf": 200, "vaf": 80, "var": 20, "ikf": 0.1, "ikr": 0.01,
                      "ise": 1e-14, "ne": 1.6, "isc": 1e-13, "nc": 1.9, "br": 3,
                      "cje": 5e-12, "cjc": 3e-12, "xcjc": 0.6, "tf": 4e-10, "xtf": 3, "vtf": 4,
                      "itf": 0.4, "tr": 3e-8},
                 {"tf": 3e-10, "xtf": 1.5, "cjc": 2e-12}]
    for i, card in enumerate(bjt_cards):
        for pol in (1, -1):
            out.append(BJT(f"Q{i}{pol}", "c", "b", "e", "ci", "bi", "ei", polarity=pol, **card))
    for i, card in enumerate([{}, {"vto": 1.8, "kp": 0.5, "lambda": 0.02, "cbd": 1e-10}]):
        for pol in (1, -1):
            out.append(MOSFET(f"M{i}{pol}", "d", "g", "s", "di", "gi", "si", polarity=pol,
                              **card))
    for i, card in enumerate([{}, {"vto": -1.2, "beta": 2e-3, "lambda": 0.03, "cgs": 4e-12,
                                   "cgd": 2e-12, "n": 1.3}]):
        for pol in (1, -1):
            out.append(JFET(f"J{i}{pol}", "d", "g", "s", "di", "si", polarity=pol, **card))
    for e in out:
        e.ix = _ix(rng, len(e.nodes))
    return out


def _dense(acc, n):
    m = np.zeros((n, n))
    np.add.at(m, (np.asarray(acc.r, int), np.asarray(acc.c, int)), np.asarray(acc.v, float))
    return m


@pytest.mark.parametrize("seed", range(6))
def test_batched_models_equal_scalar(seed):
    rng = np.random.default_rng(seed)
    els = _devices(rng)
    groups, rest = batch.group_elements(els)
    assert not rest and len(groups) == 4
    X = rng.uniform(-3, 3, size=(S, N_NODES))
    # per-sample Newton histories, near and far from the new voltages (limiting on and off)
    hist = {e: [{k: float(rng.uniform(-1.5, 1.5)) for k in g.state_keys} for _ in range(S)]
            for g in groups for e in g.el}

    # scalar reference, sample by sample
    f_ref = np.zeros((S, N_NODES))
    q_ref = np.zeros((S, N_NODES))
    J_ref, C_ref, st_ref, lim_ref = [], [], [], False
    for s in range(S):
        G, Cq = Acc(), Acc()
        for e in els:
            vars(e).update(hist[e][s])
            e.stamp_nl(X[s], G, f_ref[s])
            lim_ref = lim_ref or e.limited
            e.stamp_q(X[s], Cq, q_ref[s])
        J_ref.append(_dense(G, N_NODES))
        C_ref.append(_dense(Cq, N_NODES))
        st_ref.append({e: {k: getattr(e, k) for k in hist[e][0]} for e in els})

    # batched
    subs, qsubs, limited = [], [], False
    for g in groups:
        st = {k: np.array([[hist[e][s][k] for e in g.el] for s in range(S)])
              for k in g.state_keys}
        sb, lim = g.nl(np, X, st)
        subs += sb
        limited = limited or lim
        qsubs += g.q(np, X)
        for m, e in enumerate(g.el):
            for k in g.state_keys:
                np.testing.assert_allclose(st[k][:, m], [st_ref[s][e][k] for s in range(S)],
                                           rtol=1e-12, atol=1e-15)
    f, r, c, data = batch.norton(subs, S, N_NODES)
    q, qr, qc, qdata = batch.charges(qsubs, S, N_NODES)
    assert limited == lim_ref
    np.testing.assert_allclose(f, f_ref, rtol=1e-9, atol=1e-18)
    np.testing.assert_allclose(q, q_ref, rtol=1e-9, atol=1e-24)
    for s in range(S):
        J = np.zeros((N_NODES, N_NODES))
        np.add.at(J, (r, c), data[s])
        np.testing.assert_allclose(J, J_ref[s], rtol=1e-9, atol=1e-18)
        C = np.zeros((N_NODES, N_NODES))
        np.add.at(C, (qr, qc), qdata[s])
        np.testing.assert_allclose(C, C_ref[s], rtol=1e-9, atol=1e-24)


def test_limiting_is_exercised():
    """The random histories above do limit: a far step on a forward junction is cut."""
    rng = np.random.default_rng(0)
    d = JunctionDiode("D", "a", "k", "ai")
    d.ix = [0, -1, 0]
    (g,) = batch.group_elements([d])[0]
    st = {"vd": np.array([[0.0]])}
    _, lim = g.nl(np, np.array([[2.0]]), st)
    assert lim and st["vd"][0, 0] < 1.0
    del rng


def test_array_module_cpu_default(monkeypatch):
    monkeypatch.delenv("QUIRKET_DEVICE", raising=False)
    assert batch.array_module(10**9) is np
    monkeypatch.setenv("QUIRKET_DEVICE", "auto")
    xp = batch.array_module(10)
    assert xp is np  # small batches stay on the CPU even with a GPU
