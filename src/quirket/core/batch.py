"""Device models evaluated in batches: every instance of a device type at every time sample
of a harmonic-balance period in one array call (numpy, or another array module with numpy's
interface, such as CuPy on a GPU: see :func:`array_module`).

Each batched model follows its scalar model in :mod:`quirket.core.devices` line for line,
junction limiting included; ``tests/test_batch_devices.py`` holds them equal to rounding error
on random voltages, so the ngspice validation of the scalar models carries over.

A group returns *sub-stamps*: ``(ix (M, T), cur (S, M, T), jac (S, M, T, T), vlin (S, M, T))``
for currents into terminals ``ix`` linearised at ``vlin`` (S samples, M instances), and for
charges ``(ix, q (S, M, T), cq (S, M, T, T))``.

Decision: vault/Milestones/M6-rf/Decisions/RF - harmonic balance.md.
"""

from __future__ import annotations

import math
import os

import numpy as np

from quirket.core.devices import BJT, GMIN, JFET, MOSFET, VT, JunctionDiode

_GPU_MIN = 200_000  # samples x instances below which a GPU's launch cost outweighs it


def array_module(size: int = 0):
    """The array module for a batch of ``size`` values. ``QUIRKET_DEVICE`` = ``cpu`` (numpy,
    the default), ``gpu`` (CuPy, an error without it) or ``auto`` (CuPy when it is installed,
    a GPU answers and the batch is large enough to gain from it)."""
    want = os.environ.get("QUIRKET_DEVICE", "cpu").lower()
    if want == "cpu":
        return np
    try:
        import cupy

        cupy.cuda.runtime.getDeviceCount()
    except Exception as err:
        if want == "gpu":
            raise RuntimeError(f"QUIRKET_DEVICE=gpu but no usable CuPy / GPU: {err}") from err
        return np
    return cupy if want == "gpu" or size >= _GPU_MIN else np


# shared pieces ---------------------------------------------------------------------------------
def pnjlim(xp, vnew, vold, vt, vcrit):
    lim = (vnew > vcrit) & (xp.abs(vnew - vold) > 2 * vt)
    arg = 1 + (vnew - vold) / vt
    a_pos = xp.where(arg > 0, vold + vt * xp.log(xp.where(arg > 0, arg, 1.0)), vcrit)
    ratio = vnew / vt
    a_neg = vt * xp.log(xp.where(ratio > 0, ratio, 1.0))
    return xp.where(lim, xp.where(vold > 0, a_pos, a_neg), vnew)


def junction(xp, v, i_s, nvt, with_gmin=True):
    e = xp.exp(xp.minimum(v / nvt, 200.0))
    i = i_s * (e - 1.0)
    g = i_s * e / nvt
    if with_gmin:
        i, g = i + GMIN * v, g + GMIN
    return i, g


def depletion(xp, v, cj, vj, m, fc):
    """Vector form of :func:`quirket.core.devices.depletion` (cj = 0 gives zeros)."""
    low = v < fc * vj
    arg = xp.where(low, 1.0 - v / vj, 1.0)
    sarg = xp.exp(-m * xp.log(arg))
    q_lo = cj * vj * (1.0 - arg * sarg) / (1.0 - m)
    c_lo = cj * sarg
    f1 = vj * (1.0 - (1.0 - fc) ** (1.0 - m)) / (1.0 - m)
    f2 = (1.0 - fc) ** (1.0 + m)
    f3 = 1.0 - fc * (1.0 + m)
    q_hi = cj * f1 + cj / f2 * (f3 * (v - fc * vj) + m / (2.0 * vj) * (v * v - (fc * vj) ** 2))
    c_hi = cj / f2 * (f3 + m * v / vj)
    q = xp.where(low, q_lo, q_hi)
    c = xp.where(low, c_lo, c_hi)
    on = cj != 0
    return xp.where(on, q, 0.0), xp.where(on, c, 0.0)


def _limited(xp, v, raw):
    return bool(xp.any(xp.abs(v - raw) > 1e-9 + 1e-6 * xp.abs(raw)))


def _nodes(X, ix):
    """Node voltages (S, M) of index array ``ix`` (M,), ground (-1) as 0."""
    out = X[:, np.maximum(ix, 0)]
    return out * (ix >= 0)


def _two(xp, a, b, i, g, va, vb):
    """Sub-stamp of a two-terminal current i (a to b, into a's node as +i) with conductance g."""
    S, M = i.shape
    cur = xp.stack([i, -i], axis=2)
    jac = xp.empty((S, M, 2, 2))
    jac[:, :, 0, 0] = g
    jac[:, :, 0, 1] = -g
    jac[:, :, 1, 0] = -g
    jac[:, :, 1, 1] = g
    return np.stack([a, b], axis=1), cur, jac, xp.stack([va, vb], axis=2)


def _two_q(xp, a, b, q, c):
    S, M = q.shape
    cq = xp.empty((S, M, 2, 2))
    cq[:, :, 0, 0] = c
    cq[:, :, 0, 1] = -c
    cq[:, :, 1, 0] = -c
    cq[:, :, 1, 1] = c
    return np.stack([a, b], axis=1), xp.stack([q, -q], axis=2), cq


class Group:
    """All instances of one device type in a circuit, evaluated together."""

    kind: type = object

    def __init__(self, elements):
        self.el = list(elements)
        self.M = len(self.el)

    def par(self, key):
        return np.array([e.p[key] for e in self.el], dtype=float)

    def ix(self, k):
        return np.array([e.ix[k] for e in self.el], dtype=int)

    def state0(self, S):
        """Per-sample junction states (the Newton history each sample limits against)."""
        return {k: np.tile(np.array([getattr(e, k) for e in self.el], dtype=float), (S, 1))
                for k in self.state_keys}

    state_keys: tuple = ()


# diode ------------------------------------------------------------------------------------------
class DiodeGroup(Group):
    kind = JunctionDiode
    state_keys = ("vd",)

    def __init__(self, elements):
        super().__init__(elements)
        e = self.el
        self.k, self.ai = self.ix(1), self.ix(2)
        self.i_s, self.isr, self.vj, self.m = (self.par(k) for k in ("is", "isr", "vj", "m"))
        self.ikf, self.bv, self.tt = self.par("ikf"), self.par("bv"), self.par("tt")
        self.cjo, self.fc = self.par("cjo"), self.par("fc")
        self.vte = np.array([x.vte for x in e])
        self.vtr = np.array([x.vtr for x in e])
        self.vtb = np.array([x.vtb for x in e])
        self.vcrit = np.array([x.vcrit for x in e])
        self.xbv = np.array([x.xbv for x in e])

    def current(self, xp, vd):
        vte, i_s, isr, vj, m = self.vte, self.i_s, self.isr, self.vj, self.m
        # forward (vd >= -3 vte)
        evd = xp.exp(xp.minimum(vd / vte, 200.0))
        cd, gd = i_s * (evd - 1), i_s * evd / vte
        er = xp.exp(xp.minimum(vd / self.vtr, 200.0))
        cr, gr = isr * (er - 1), isr * er / self.vtr
        t1 = (1 - vd / vj) ** 2 + 0.005
        fac = t1 ** (m / 2)
        dfac = -m * (1 - vd / vj) / vj * t1 ** (m / 2 - 1)
        has_r = isr != 0
        cd = xp.where(has_r, cd + cr * fac, cd)
        gd = xp.where(has_r, gd + gr * fac + cr * dfac, gd)
        knee = (self.ikf != 0) & (cd > 1e-18)
        ikf = xp.where(self.ikf != 0, self.ikf, 1.0)
        sq = xp.sqrt(xp.where(knee, cd / ikf, 1.0))
        gk = ((1 + sq) * gd - cd * gd / (2 * sq * ikf)) / (1 + 2 * sq + cd / ikf)
        gd = xp.where(knee, gk, gd)
        cd = xp.where(knee, cd / (1 + sq), cd)
        # reverse
        v3 = -3 * vte
        rec = xp.where(has_r, ((1 - v3 / vj) ** 2 + 0.005) ** (m / 2) * isr
                       * (xp.exp(v3 / self.vtr) - 1), 0.0)
        vds = xp.where(vd == 0, 1.0, vd)
        arg = (3 * vte / (vds * math.e)) ** 3
        c_rev, g_rev = -i_s * (1 + arg) + rec, i_s * 3 * arg / vds
        ev = xp.exp(xp.minimum(-(self.xbv + vd) / self.vtb, 200.0))
        c_bv, g_bv = -i_s * ev + rec, i_s * ev / self.vtb
        in_bv = (self.bv != 0) & (vd < -self.xbv)
        c_r = xp.where(in_bv, c_bv, c_rev)
        g_r = xp.where(in_bv, g_bv, g_rev)
        fwd = vd >= -3 * vte
        return xp.where(fwd, cd, c_r), xp.where(fwd, gd, g_r)

    def nl(self, xp, X, st):
        vk = _nodes(X, self.k)
        v_raw = _nodes(X, self.ai) - vk
        old = st["vd"]
        bvlim = (self.bv != 0) & (v_raw < np.minimum(0.0, -self.xbv + 10 * self.vtb))
        vt_ = pnjlim(xp, -(v_raw + self.xbv), -(old + self.xbv), self.vtb, self.vcrit)
        vd = xp.where(bvlim, -(vt_ + self.xbv), pnjlim(xp, v_raw, old, self.vte, self.vcrit))
        limited = _limited(xp, vd, v_raw)
        st["vd"] = vd
        i, g = self.current(xp, vd)
        i, g = i + GMIN * vd, g + GMIN
        return [_two(xp, self.ai, self.k, i, g, vk + vd, vk)], limited

    def q(self, xp, X):
        vd = _nodes(X, self.ai) - _nodes(X, self.k)
        qd, cd = depletion(xp, vd, self.cjo, self.vj, self.m, self.fc)
        if np.any(self.tt):
            i, g = self.current(xp, vd)
            qd, cd = qd + self.tt * i, cd + self.tt * g
        return [_two_q(xp, self.ai, self.k, qd, cd)]


# bipolar ----------------------------------------------------------------------------------------
class BJTGroup(Group):
    kind = BJT
    state_keys = ("vbe", "vbc")

    def __init__(self, elements):
        super().__init__(elements)
        e = self.el
        self.pol = np.array([x.pol for x in e], dtype=float)
        self.b, self.ci, self.bi, self.ei = self.ix(1), self.ix(3), self.ix(4), self.ix(5)
        for k in ("is", "bf", "br", "ise", "ne", "isc", "nc", "vaf", "var", "ikf", "ikr", "tf",
                  "xtf", "vtf", "itf", "tr", "cje", "vje", "mje", "cjc", "vjc", "mjc", "xcjc",
                  "fc"):
            setattr(self, "p_" + k, self.par(k))
        self.vtf_n = np.array([x.vtf_n for x in e])
        self.vtr_n = np.array([x.vtr_n for x in e])
        self.vcrit = np.array([x.vcrit for x in e])

    def core(self, xp, vbe, vbc):
        P = self
        cbe, gbe = junction(xp, vbe, P.p_is, P.vtf_n)
        cben, gben = junction(xp, vbe, P.p_ise, P.p_ne * VT)
        cben, gben = xp.where(P.p_ise != 0, cben, 0.0), xp.where(P.p_ise != 0, gben, 0.0)
        cbc, gbc = junction(xp, vbc, P.p_is, P.vtr_n)
        cbcn, gbcn = junction(xp, vbc, P.p_isc, P.p_nc * VT)
        cbcn, gbcn = xp.where(P.p_isc != 0, cbcn, 0.0), xp.where(P.p_isc != 0, gbcn, 0.0)
        inv = lambda a: np.where(a != 0, 1.0 / np.where(a != 0, a, 1.0), 0.0)
        ivaf, ivar, oik, oikr = inv(P.p_vaf), inv(P.p_var), inv(P.p_ikf), inv(P.p_ikr)
        q1 = 1.0 / (1.0 - ivaf * vbc - ivar * vbe)
        q2 = oik * cbe + oikr * cbc
        arg = xp.maximum(0.0, 1.0 + 4.0 * q2)
        sqarg = xp.where(arg != 0, xp.sqrt(arg), 1.0)
        knee = (oik != 0) | (oikr != 0)
        qb = xp.where(knee, q1 * (1.0 + sqarg) / 2.0, q1)
        dqbdve = xp.where(knee, q1 * (qb * ivar + oik * gbe / sqarg), q1 * qb * ivar)
        dqbdvc = xp.where(knee, q1 * (qb * ivaf + oikr * gbc / sqarg), q1 * qb * ivaf)
        tf = P.p_tf
        vtfac = inv(1.44 * P.p_vtf)
        argtf = P.p_xtf * xp.where(vtfac != 0, xp.exp(xp.minimum(vbc * vtfac, 200.0)), 1.0)
        itf = P.p_itf
        temp = cbe / (cbe + xp.where(itf != 0, itf, 1.0))
        arg2 = xp.where(itf != 0, argtf * temp * temp * (3.0 - temp - temp), argtf)
        argtf = xp.where(itf != 0, argtf * temp * temp, argtf)
        arg3 = cbe * argtf * vtfac
        tt_on = (tf != 0) & (vbe > 0)
        cbe_t1 = cbe * (1.0 + argtf) / qb
        cbe_t = xp.where(tt_on, cbe_t1, cbe)
        gbe_t = xp.where(tt_on, (gbe * (1.0 + arg2) - cbe_t1 * dqbdve) / qb, gbe)
        geqcb = xp.where(tt_on, tf * (arg3 - cbe_t1 * dqbdvc) / qb, 0.0)
        cc = (cbe - cbc) / qb - cbc / P.p_br - cbcn
        cb = cbe / P.p_bf + cben + cbc / P.p_br + cbcn
        gpi = gbe / P.p_bf + gben
        gmu = gbc / P.p_br + gbcn
        gm = (gbe - (cbe - cbc) * dqbdve / qb) / qb
        go = (gbc + (cbe - cbc) * dqbdvc / qb) / qb
        return {"cc": cc, "cb": cb, "a": gm, "b": -go - gmu, "c": gpi, "d": gmu, "cbe_t": cbe_t,
                "gbe_t": gbe_t, "geqcb": geqcb, "cbc": cbc, "gbc": gbc}

    def _volts(self, X):
        vb = _nodes(X, self.bi)
        return (self.pol * (vb - _nodes(X, self.ei)), self.pol * (vb - _nodes(X, self.ci)), vb)

    def nl(self, xp, X, st):
        s = self.pol
        vbe_raw, vbc_raw, vb = self._volts(X)
        vbe = pnjlim(xp, vbe_raw, st["vbe"], self.vtf_n, self.vcrit)
        vbc = pnjlim(xp, vbc_raw, st["vbc"], self.vtr_n, self.vcrit)
        limited = _limited(xp, vbe, vbe_raw) or _limited(xp, vbc, vbc_raw)
        st["vbe"], st["vbc"] = vbe, vbc
        r = self.core(xp, vbe, vbc)
        ic, ib = s * r["cc"], s * r["cb"]
        S, M = ic.shape
        cur = xp.stack([ic, ib, -(ic + ib)], axis=2)
        a, b_, c_, d = r["a"], r["b"], r["c"], r["d"]
        jac = xp.empty((S, M, 3, 3))
        jac[:, :, 0, :] = xp.stack([-b_, a + b_, -a], axis=2)
        jac[:, :, 1, :] = xp.stack([-d, c_ + d, -c_], axis=2)
        jac[:, :, 2, :] = -(jac[:, :, 0, :] + jac[:, :, 1, :])
        vlin = xp.stack([vb - s * vbc, vb, vb - s * vbe], axis=2)
        return [(np.stack([self.ci, self.bi, self.ei], axis=1), cur, jac, vlin)], limited

    def q(self, xp, X):
        s = self.pol
        vbe, vbc, _vb = self._volts(X)
        r = self.core(xp, vbe, vbc)
        qbe_d, cbe_d = depletion(xp, vbe, self.p_cje, self.p_vje, self.p_mje, self.p_fc)
        qbe = self.p_tf * r["cbe_t"] + qbe_d
        cbe_be = self.p_tf * r["gbe_t"] + cbe_d
        cbe_bc = r["geqcb"]
        qbc_d, cbc_d = depletion(xp, vbc, self.p_cjc * self.p_xcjc, self.p_vjc, self.p_mjc,
                                 self.p_fc)
        qbc = self.p_tr * r["cbc"] + qbc_d
        cbc_bc = self.p_tr * r["gbc"] + cbc_d
        S, M = qbe.shape
        z = xp.zeros_like(qbe)
        dqbe = [-cbe_bc, cbe_be + cbe_bc, -cbe_be]
        dqbc = [-cbc_bc, cbc_bc, z]
        qs = xp.stack([-s * qbc, s * (qbe + qbc), -s * qbe], axis=2)
        cq = xp.empty((S, M, 3, 3))
        for j in range(3):
            cq[:, :, 0, j] = -dqbc[j]
            cq[:, :, 1, j] = dqbe[j] + dqbc[j]
            cq[:, :, 2, j] = -dqbe[j]
        out = [(np.stack([self.ci, self.bi, self.ei], axis=1), qs, cq)]
        ext = (self.p_xcjc < 1.0) & (self.p_cjc != 0)
        if np.any(ext):
            vbx = s * (_nodes(X, self.b) - _nodes(X, self.ci))
            qx, cx = depletion(xp, vbx, self.p_cjc * (1.0 - self.p_xcjc), self.p_vjc, self.p_mjc,
                               self.p_fc)
            qx, cx = xp.where(ext, qx, 0.0), xp.where(ext, cx, 0.0)
            ixq, qq, cqq = _two_q(xp, self.b, self.ci, s * qx, cx)
            out.append((ixq, qq, cqq))
        return out


# MOSFET -----------------------------------------------------------------------------------------
def fetlim(xp, vnew, vold, vto):
    vtsthi = xp.abs(2.0 * (vold - vto)) + 2.0
    vtstlo = vtsthi / 2.0 + 2.0
    vtox = vto + 3.5
    delv = vnew - vold
    # vold >= vtox
    a = xp.where(delv <= 0.0,
                 xp.where(vnew >= vtox, xp.where(-delv > vtstlo, vold - vtstlo, vnew),
                          xp.maximum(vnew, vto + 2.0)),
                 xp.where(delv >= vtsthi, vold + vtsthi, vnew))
    # vto <= vold < vtox
    b = xp.where(delv <= 0.0, xp.maximum(vnew, vto - 0.5), xp.minimum(vnew, vto + 4.0))
    # vold < vto
    vtemp = vto + 0.5
    c = xp.where(delv <= 0.0, xp.where(-delv > vtsthi, vold - vtsthi, vnew),
                 xp.where(vnew <= vtemp, xp.where(delv > vtstlo, vold + vtstlo, vnew), vtemp))
    return xp.where(vold >= vto, xp.where(vold >= vtox, a, b), c)


def limvds(xp, vnew, vold):
    hi = xp.where(vnew > vold, xp.minimum(vnew, 3.0 * vold + 2.0),
                  xp.where(vnew < 3.5, xp.maximum(vnew, 2.0), vnew))
    lo = xp.where(vnew > vold, xp.minimum(vnew, 4.0), xp.maximum(vnew, -0.5))
    return xp.where(vold >= 3.5, hi, lo)


class MOSGroup(Group):
    kind = MOSFET
    state_keys = ("vgs", "vds", "vbd")

    def __init__(self, elements):
        super().__init__(elements)
        e = self.el
        self.pol = np.array([x.pol for x in e], dtype=float)
        self.di, self.gi, self.si = self.ix(3), self.ix(4), self.ix(5)
        for k in ("vto", "kp", "lambda", "is", "cbd", "pb", "mj", "fc"):
            setattr(self, "p_" + k, self.par(k))
        self.nvt = np.array([x.nvt for x in e])
        self.vcrit = np.array([x.vcrit for x in e])

    def ids(self, xp, vgs, vds):
        vov = vgs - self.p_vto * self.pol
        lam, beta = self.p_lambda, self.p_kp
        lin = vds < vov
        ids = xp.where(lin, beta * vds * (vov - vds / 2.0) * (1.0 + lam * vds),
                       beta / 2.0 * vov * vov * (1.0 + lam * vds))
        gm = xp.where(lin, beta * vds * (1.0 + lam * vds), beta * vov * (1.0 + lam * vds))
        gds = xp.where(lin, beta * (vov - vds) * (1.0 + lam * vds)
                       + beta * vds * (vov - vds / 2.0) * lam, beta / 2.0 * vov * vov * lam)
        on = vov > 0.0
        return xp.where(on, ids, 0.0), xp.where(on, gm, 0.0), xp.where(on, gds, 0.0)

    def nl(self, xp, X, st):
        s = self.pol
        vd, vg, vs = _nodes(X, self.di), _nodes(X, self.gi), _nodes(X, self.si)
        vgs_raw, vds_raw = s * (vg - vs), s * (vd - vs)
        vto = self.p_vto * s
        o_gs, o_ds = st["vgs"], st["vds"]
        fwd_old = o_ds >= 0.0
        vgs_f = fetlim(xp, vgs_raw, o_gs, vto)
        vds_f = limvds(xp, vds_raw, o_ds)
        vgd_r = fetlim(xp, vgs_raw - vds_raw, o_gs - o_ds, vto)
        vds_r = -limvds(xp, -vds_raw, -o_ds)
        vgs = xp.where(fwd_old, vgs_f, vgd_r + vds_r)
        vds = xp.where(fwd_old, vds_f, vds_r)
        limited = _limited(xp, vgs, vgs_raw) or _limited(xp, vds, vds_raw)
        st["vgs"], st["vds"] = vgs, vds
        vg_l, vd_l = vs + s * vgs, vs + s * vds
        i_f, gm_f, gds_f = self.ids(xp, vgs, vds)
        i_r, gm_r, gds_r = self.ids(xp, vgs - vds, -vds)
        fwd = vds >= 0.0
        jd0 = xp.where(fwd, gds_f, gm_r + gds_r)
        jd1 = xp.where(fwd, gm_f, -gm_r)
        jd2 = xp.where(fwd, -(gm_f + gds_f), -gds_r)
        idd = xp.where(fwd, s * i_f, -s * i_r)
        S, M = idd.shape
        z = xp.zeros_like(idd)
        cur = xp.stack([idd, z, -idd], axis=2)
        jac = xp.zeros((S, M, 3, 3))
        jac[:, :, 0, :] = xp.stack([jd0, jd1, jd2], axis=2)
        jac[:, :, 2, :] = -jac[:, :, 0, :]
        ch = (np.stack([self.di, self.gi, self.si], axis=1), cur, jac,
              xp.stack([vd_l, vg_l, vs], axis=2))
        vbd_raw = s * (vs - vd_l)
        vbd = pnjlim(xp, vbd_raw, st["vbd"], self.nvt, self.vcrit)
        limited = limited or _limited(xp, vbd, vbd_raw)
        st["vbd"] = vbd
        i, g = junction(xp, vbd, self.p_is, self.nvt)
        body = _two(xp, self.si, self.di, s * i, g, vd_l + s * vbd, vd_l)
        return [ch, body], limited

    def q(self, xp, X):
        if not np.any(self.p_cbd):
            return []
        s = self.pol
        vbd = s * (_nodes(X, self.si) - _nodes(X, self.di))
        qd, cd = depletion(xp, vbd, self.p_cbd, self.p_pb, self.p_mj, self.p_fc)
        return [_two_q(xp, self.si, self.di, s * qd, cd)]


# JFET -------------------------------------------------------------------------------------------
class JFETGroup(Group):
    kind = JFET
    state_keys = ("vgs", "vgd")

    def __init__(self, elements):
        super().__init__(elements)
        e = self.el
        self.pol = np.array([x.pol for x in e], dtype=float)
        self.g, self.di, self.si = self.ix(1), self.ix(3), self.ix(4)
        for k in ("vto", "beta", "lambda", "is", "cgs", "cgd", "pb", "m", "fc"):
            setattr(self, "p_" + k, self.par(k))
        self.nvt = np.array([x.nvt for x in e])
        self.vcrit = np.array([x.vcrit for x in e])

    def _normal(self, xp, vgs, vgd):
        vds = vgs - vgd
        vgst = vgs - self.p_vto
        betap = self.p_beta * (1.0 + self.p_lambda * vds)
        lin = vgst >= vds
        cd = xp.where(lin, betap * vds * (2.0 * vgst - vds), betap * vgst * vgst)
        gm = xp.where(lin, 2.0 * betap * vds, 2.0 * betap * vgst)
        gds = xp.where(lin, betap * 2.0 * (vgst - vds)
                       + self.p_beta * self.p_lambda * vds * (2.0 * vgst - vds),
                       self.p_beta * self.p_lambda * vgst * vgst)
        on = vgst > 0.0
        return xp.where(on, cd, 0.0), xp.where(on, gm + gds, 0.0), xp.where(on, -gds, 0.0)

    def channel(self, xp, vgs, vgd):
        cd_n, gs_n, gd_n = self._normal(xp, vgs, vgd)
        cd_i, gd_i, gs_i = self._normal(xp, vgd, vgs)
        fwd = (vgs - vgd) >= 0.0
        return (xp.where(fwd, cd_n, -cd_i), xp.where(fwd, gs_n, -gs_i),
                xp.where(fwd, gd_n, -gd_i))

    def nl(self, xp, X, st):
        s = self.pol
        vg = _nodes(X, self.g)
        vgs_raw, vgd_raw = s * (vg - _nodes(X, self.si)), s * (vg - _nodes(X, self.di))
        vgs = pnjlim(xp, vgs_raw, st["vgs"], self.nvt, self.vcrit)
        vgd = pnjlim(xp, vgd_raw, st["vgd"], self.nvt, self.vcrit)
        limited = _limited(xp, vgs, vgs_raw) or _limited(xp, vgd, vgd_raw)
        st["vgs"], st["vgd"] = vgs, vgd
        ig_s, ggs = junction(xp, vgs, self.p_is, self.nvt)
        ig_d, ggd = junction(xp, vgd, self.p_is, self.nvt)
        cd, dvgs, dvgd = self.channel(xp, vgs, vgd)
        S, M = cd.shape
        jac = xp.empty((S, M, 3, 3))
        jac[:, :, 0, :] = xp.stack([-(dvgd - ggd), dvgs + dvgd - ggd, -dvgs], axis=2)
        jac[:, :, 1, :] = xp.stack([-ggd, ggs + ggd, -ggs], axis=2)
        jac[:, :, 2, :] = -(jac[:, :, 0, :] + jac[:, :, 1, :])
        cur = xp.stack([s * (cd - ig_d), s * (ig_s + ig_d), s * (-cd - ig_s)], axis=2)
        vlin = xp.stack([vg - s * vgd, vg, vg - s * vgs], axis=2)
        return [(np.stack([self.di, self.g, self.si], axis=1), cur, jac, vlin)], limited

    def q(self, xp, X):
        s = self.pol
        vg = _nodes(X, self.g)
        out = []
        for cj, node, v in ((self.p_cgs, self.si, s * (vg - _nodes(X, self.si))),
                            (self.p_cgd, self.di, s * (vg - _nodes(X, self.di)))):
            if np.any(cj):
                qj, cc = depletion(xp, v, cj, self.p_pb, self.p_m, self.p_fc)
                out.append(_two_q(xp, self.g, node, s * qj, cc))
        return out


GROUPS = (DiodeGroup, BJTGroup, MOSGroup, JFETGroup)


def group_elements(elements):
    """Split ``elements`` into batched groups (one per device type present) and the rest."""
    groups, rest = [], []
    by = {g.kind: [] for g in GROUPS}
    for e in elements:
        if type(e) in by:
            by[type(e)].append(e)
        else:
            rest.append(e)
    for g in GROUPS:
        if by[g.kind]:
            groups.append(g(by[g.kind]))
    return groups, rest


# assembly ---------------------------------------------------------------------------------------
def host(a):
    """A numpy array from numpy or CuPy."""
    return a.get() if hasattr(a, "get") and not isinstance(a, np.ndarray) else np.asarray(a)


def _pairs(ix):
    """Row, column and mask of the (k, j) terminal pairs of index array ``ix`` (M, T)."""
    rr = np.repeat(ix[:, :, None], ix.shape[1], axis=2).ravel()
    cc = np.repeat(ix[:, None, :], ix.shape[1], axis=1).ravel()
    ok = (rr >= 0) & (cc >= 0)
    return rr[ok], cc[ok], ok


def norton(subs, S, n):
    """Sum current sub-stamps into ``f`` (S, n) (the Norton currents, as
    :func:`quirket.core.devices._stamp_terminals`) and the Jacobian's entries: local rows and
    columns (E,), the same at every sample, and values (S, E)."""
    f = np.zeros((S, n))
    rows, cols, data = [], [], []
    for ix, cur, jac, vlin in subs:
        cur, jac, vlin = host(cur), host(jac), host(vlin)
        ieq = cur - np.einsum("smkj,smj->smk", jac, vlin)
        flat = ix.ravel()
        ok = flat >= 0
        np.add.at(f, (slice(None), flat[ok]), ieq.reshape(S, -1)[:, ok])
        rr, cc, okp = _pairs(ix)
        rows.append(rr)
        cols.append(cc)
        data.append(jac.reshape(S, -1)[:, okp])
    if not rows:
        return f, np.zeros(0, int), np.zeros(0, int), np.zeros((S, 0))
    return f, np.concatenate(rows), np.concatenate(cols), np.concatenate(data, axis=1)


def charges(subs, S, n):
    """Sum charge sub-stamps into ``q`` (S, n) and the charge Jacobian's entries (as
    :func:`norton`)."""
    q = np.zeros((S, n))
    rows, cols, data = [], [], []
    for ix, qs, cq in subs:
        qs, cq = host(qs), host(cq)
        flat = ix.ravel()
        ok = flat >= 0
        np.add.at(q, (slice(None), flat[ok]), qs.reshape(S, -1)[:, ok])
        rr, cc, okp = _pairs(ix)
        rows.append(rr)
        cols.append(cc)
        data.append(cq.reshape(S, -1)[:, okp])
    if not rows:
        return q, np.zeros(0, int), np.zeros(0, int), np.zeros((S, 0))
    return q, np.concatenate(rows), np.concatenate(cols), np.concatenate(data, axis=1)
