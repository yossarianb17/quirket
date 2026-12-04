"""Semiconductor devices at the SPICE model level: bipolar transistor (Gummel-Poon), MOSFET
(level 1), JFET (level 1) and junction diode, with nonlinear junction and diffusion charge.

Each follows ngspice's equations for the parameters it accepts, so a part's vendor model card
runs the same in Quirket and in ngspice; a card's parameters this module does not model are
refused by name (``unsupported``) rather than dropped silently. Temperature is fixed at the
model's nominal 27 C (TNOM), so XTI, XTB and EG have no effect and are accepted.

Decision: vault/Milestones/M7-app/Decisions/App - outside board trial.md (fourth trial).
"""

from __future__ import annotations

import math

import numpy as np

from quirket.core.elements import Acc, Element, _v, pnjlim

GMIN = 1e-12  # junction shunt conductance, as SPICE's GMIN
VT = 1.380649e-23 * 300.15 / 1.602176634e-19  # kT/q at SPICE's nominal 27 C


def depletion(v, cj, vj, m, fc=0.5):
    """Depletion-layer charge and capacitance of a junction (SPICE): ``cj`` at zero bias, the
    graded form below ``fc vj`` and its linear extension above. Returns (q, c)."""
    if cj == 0.0:
        return 0.0, 0.0
    if v < fc * vj:
        arg = 1.0 - v / vj
        sarg = math.exp(-m * math.log(arg))
        return cj * vj * (1.0 - arg * sarg) / (1.0 - m), cj * sarg
    f1 = vj * (1.0 - (1.0 - fc) ** (1.0 - m)) / (1.0 - m)
    f2 = (1.0 - fc) ** (1.0 + m)
    f3 = 1.0 - fc * (1.0 + m)
    q = cj * f1 + cj / f2 * (f3 * (v - fc * vj) + m / (2.0 * vj) * (v * v - (fc * vj) ** 2))
    c = cj / f2 * (f3 + m * v / vj)
    return q, c


def _junction(v, i_s, nvt):
    """Diode current and conductance with SPICE's GMIN shunt."""
    e = math.exp(min(v / nvt, 200.0))
    return i_s * (e - 1.0) + GMIN * v, i_s * e / nvt + GMIN


def _stamp_terminals(ix, cur, jac, v, G: Acc, f):
    """Norton stamp of a multi-terminal nonlinear element: currents ``cur[k]`` into terminal k,
    ``jac[k][j]`` = d cur[k] / d v[j] at node voltages ``v``."""
    n = len(ix)
    for k in range(n):
        if ix[k] < 0:
            continue
        ieq = cur[k] - sum(jac[k][j] * v[j] for j in range(n))
        f[ix[k]] += ieq
        for j in range(n):
            if ix[j] >= 0 and jac[k][j]:
                G.add(ix[k], ix[j], jac[k][j])


def _stamp_charges(ix, qs, cjac, Cq: Acc, q):
    """Charges ``qs[k]`` at terminals with Jacobian ``cjac[k][j]`` (d q_k / d v_j)."""
    n = len(ix)
    for k in range(n):
        if ix[k] < 0:
            continue
        q[ix[k]] += qs[k]
        for j in range(n):
            if ix[j] >= 0 and cjac[k][j]:
                Cq.add(ix[k], ix[j], cjac[k][j])


class Unsupported(ValueError):
    pass


def _card(params: dict, known: dict, kind: str) -> dict:
    out = dict(known)
    bad = []
    for k, v in params.items():
        key = k.lower()
        if key not in known:
            bad.append(k.upper())
        else:
            out[key] = float(v)
    if bad:
        raise Unsupported(f"{kind}: parameters not modelled: {', '.join(sorted(bad))}")
    return out


BJT_DEFAULTS = {
    "is": 1e-16, "bf": 100.0, "nf": 1.0, "vaf": 0.0, "ikf": 0.0, "ise": 0.0, "ne": 1.5,
    "br": 1.0, "nr": 1.0, "var": 0.0, "ikr": 0.0, "isc": 0.0, "nc": 2.0,
    "rb": 0.0, "re": 0.0, "rc": 0.0,
    "cje": 0.0, "vje": 0.75, "mje": 0.33, "cjc": 0.0, "vjc": 0.75, "mjc": 0.33, "xcjc": 1.0,
    "fc": 0.5, "tf": 0.0, "xtf": 0.0, "vtf": 0.0, "itf": 0.0, "tr": 0.0,
    # temperature parameters: accepted, no effect at the nominal temperature
    "xti": 3.0, "xtb": 0.0, "eg": 1.11,
}
# parameters a vendor card often gives at their no-effect value; any other value is refused
BJT_NEUTRAL = {"cjs": 0.0, "isub": 0.0, "ptf": 0.0, "kf": 0.0, "af": 1.0, "vjs": None,
               "mjs": None}


class BJT(Element):
    """Bipolar transistor, SPICE Gummel-Poon (ngspice ``bjtload``) without RBM/IRB, substrate,
    excess phase or temperature: transport currents with Early effect (VAF, VAR) and high
    injection (IKF, IKR), leakage (ISE/NE, ISC/NC), series RB, RE, RC to internal nodes,
    depletion charge (CJE, CJC split by XCJC to the external base) and transit-time charge
    (TF with XTF/VTF/ITF, TR). ``polarity`` +1 NPN, -1 PNP.

    Nodes: c, b, e and the internal ci, bi, ei (each equal to its terminal when its resistance
    is zero).
    """

    nonlinear = True
    has_charge = True

    def __init__(self, name, c, b, e, ci, bi, ei, polarity=1, model=None, **params):
        super().__init__(name, [c, b, e, ci, bi, ei])
        self.pol = 1 if polarity >= 0 else -1
        self.model_name = model or ("NPN" if self.pol > 0 else "PNP")
        card = dict(params)
        for k in list(card):
            neutral = BJT_NEUTRAL.get(k.lower(), "absent")
            if neutral == "absent":
                continue
            v = card.pop(k)
            if neutral is not None and float(v) != neutral:
                raise Unsupported(f"BJT {name}: {k.upper()}={v} is not modelled")
        self.p = _card(card, BJT_DEFAULTS, f"BJT {name}")
        p = self.p
        self.vtf_n, self.vtr_n = p["nf"] * VT, p["nr"] * VT
        self.vcrit = self.vtf_n * math.log(self.vtf_n / (math.sqrt(2) * p["is"]))
        self.vbe = self.vbc = 0.0
        self.limited = False

    # ---------------------------------------------------------------------------------------
    def stamp_static(self, G, C):
        p = self.p
        c, b, e, ci, bi, ei = self.ix
        for r, a, k in ((p["rc"], c, ci), (p["rb"], b, bi), (p["re"], e, ei)):
            if r > 0:
                G.conductance(a, k, 1.0 / r)

    def _core(self, vbe, vbc):
        """Currents (ic, ib into ci, bi) and their derivatives wrt vbe, vbc, plus the charges."""
        p = self.p
        cbe, gbe = _junction(vbe, p["is"], self.vtf_n)
        cben, gben = _junction(vbe, p["ise"], p["ne"] * VT) if p["ise"] else (0.0, 0.0)
        cbc, gbc = _junction(vbc, p["is"], self.vtr_n)
        cbcn, gbcn = _junction(vbc, p["isc"], p["nc"] * VT) if p["isc"] else (0.0, 0.0)
        ivaf = 1.0 / p["vaf"] if p["vaf"] else 0.0
        ivar = 1.0 / p["var"] if p["var"] else 0.0
        oik = 1.0 / p["ikf"] if p["ikf"] else 0.0
        oikr = 1.0 / p["ikr"] if p["ikr"] else 0.0
        q1 = 1.0 / (1.0 - ivaf * vbc - ivar * vbe)
        if oik == 0.0 and oikr == 0.0:
            qb = q1
            dqbdve = q1 * qb * ivar
            dqbdvc = q1 * qb * ivaf
        else:
            q2 = oik * cbe + oikr * cbc
            arg = max(0.0, 1.0 + 4.0 * q2)
            sqarg = math.sqrt(arg) if arg != 0.0 else 1.0
            qb = q1 * (1.0 + sqarg) / 2.0
            dqbdve = q1 * (qb * ivar + oik * gbe / sqarg)
            dqbdvc = q1 * (qb * ivaf + oikr * gbc / sqarg)
        # transit-time (diffusion) charge, ngspice form
        tf = p["tf"]
        cbe_t, gbe_t, geqcb = cbe, gbe, 0.0
        if tf != 0.0 and vbe > 0.0:
            argtf = arg2 = arg3 = 0.0
            if p["xtf"] != 0.0:
                vtfac = 1.0 / (1.44 * p["vtf"]) if p["vtf"] else 0.0
                argtf = p["xtf"]
                if vtfac:
                    argtf *= math.exp(min(vbc * vtfac, 200.0))
                arg2 = argtf
                if p["itf"] != 0.0:
                    temp = cbe / (cbe + p["itf"])
                    argtf *= temp * temp
                    arg2 = argtf * (3.0 - temp - temp)
                arg3 = cbe * argtf * vtfac
            cbe_t = cbe * (1.0 + argtf) / qb
            gbe_t = (gbe * (1.0 + arg2) - cbe_t * dqbdve) / qb
            geqcb = tf * (arg3 - cbe_t * dqbdvc) / qb
        # currents
        cc = (cbe - cbc) / qb - cbc / p["br"] - cbcn
        cb = cbe / p["bf"] + cben + cbc / p["br"] + cbcn
        gpi = gbe / p["bf"] + gben
        gmu = gbc / p["br"] + gbcn
        gm = (gbe - (cbe - cbc) * dqbdve / qb) / qb
        go = (gbc + (cbe - cbc) * dqbdvc / qb) / qb
        dic_dvbe = gm
        dic_dvbc = -go - gmu  # cc = ... - cbc/br - cbcn
        dib_dvbe = gpi
        dib_dvbc = gmu
        # charges
        qbe_d, cbe_d = depletion(vbe, p["cje"], p["vje"], p["mje"], p["fc"])
        qbe = tf * cbe_t + qbe_d
        cqbe_be = tf * gbe_t + cbe_d
        cqbe_bc = geqcb
        qbc_d, cbc_d = depletion(vbc, p["cjc"] * p["xcjc"], p["vjc"], p["mjc"], p["fc"])
        qbc = p["tr"] * cbc + qbc_d
        cqbc_bc = p["tr"] * gbc + cbc_d
        return (cc, cb, dic_dvbe, dic_dvbc, dib_dvbe, dib_dvbc,
                qbe, cqbe_be, cqbe_bc, qbc, cqbc_bc)

    def _volts(self, x):
        s = self.pol
        _c, _b, _e, ci, bi, ei = self.ix
        return s * (_v(x, bi) - _v(x, ei)), s * (_v(x, bi) - _v(x, ci))

    def stamp_nl(self, x, G, f, x_old=None):
        s = self.pol
        vbe_raw, vbc_raw = self._volts(x)
        vbe = pnjlim(vbe_raw, self.vbe, self.vtf_n, self.vcrit)
        vbc = pnjlim(vbc_raw, self.vbc, self.vtr_n, self.vcrit)
        self.limited = (abs(vbe - vbe_raw) > 1e-9 + 1e-6 * abs(vbe_raw)
                        or abs(vbc - vbc_raw) > 1e-9 + 1e-6 * abs(vbc_raw))
        self.vbe, self.vbc = vbe, vbc
        cc, cb, a, b_, c_, d = self._core(vbe, vbc)[:6]
        # terminals (ci, bi, ei); vbe = vbi - vei, vbc = vbi - vci (polarity-scaled)
        ic, ib = s * cc, s * cb
        ie = -(ic + ib)
        # d i / d v_node: i is s*core(s*v) so the polarity cancels in the Jacobian
        jc = [-b_, a + b_, -a]  # dic/d(vci, vbi, vei)
        jb = [-d, c_ + d, -c_]
        je = [-(jc[k] + jb[k]) for k in range(3)]
        ix = self.ix[3:]
        # linearisation point: the (limited) junction voltages, mapped back to node voltages
        # through the base: v_ci = v_bi - s vbc, v_ei = v_bi - s vbe
        vb = _v(x, ix[1])
        vlin = [vb - s * vbc, vb, vb - s * vbe]
        _stamp_terminals(ix, [ic, ib, ie], [jc, jb, je], vlin, G, f)

    def stamp_q(self, x, Cq, q):
        s = self.pol
        vbe, vbc = self._volts(x)
        (_, _, _, _, _, _, qbe, cbe_be, cbe_bc, qbc, cbc_bc) = self._core(vbe, vbc)
        ci, bi, ei = self.ix[3:]
        # qbe between bi and ei (depends on vbe and vbc), qbc between bi and ci
        # node order (ci, bi, ei); d vbe = (0, 1, -1), d vbc = (-1, 1, 0)
        dqbe = [-cbe_bc, cbe_be + cbe_bc, -cbe_be]
        dqbc = [-cbc_bc, cbc_bc, 0.0]
        qs = [-s * qbc, s * (qbe + qbc), -s * qbe]
        cj = [[-dqbc[j] for j in range(3)],
              [dqbe[j] + dqbc[j] for j in range(3)],
              [-dqbe[j] for j in range(3)]]
        _stamp_charges([ci, bi, ei], qs, cj, Cq, q)
        p = self.p
        if p["xcjc"] < 1.0 and p["cjc"]:  # the rest of CJC from the external base to ci
            b = self.ix[1]
            vbx = s * (_v(x, b) - _v(x, ci))
            qx, cx = depletion(vbx, p["cjc"] * (1.0 - p["xcjc"]), p["vjc"], p["mjc"], p["fc"])
            _stamp_charges([b, ci], [s * qx, -s * qx], [[cx, -cx], [-cx, cx]], Cq, q)

    # SPICE ---------------------------------------------------------------------------------
    def _mname(self):
        return "Q_" + "".join(ch if ch.isalnum() else "_" for ch in self.name)

    def spice(self, nm):
        c, b, e = self.nodes[:3]
        return [f"Q{self.name} {nm(c)} {nm(b)} {nm(e)} {self._mname()}"]

    def spice_models(self):
        kind = "NPN" if self.pol > 0 else "PNP"
        body = " ".join(f"{k.upper()}={v:.6g}" for k, v in self.p.items())
        return [f".model {self._mname()} {kind}({body})"]


MOS_DEFAULTS = {
    "vto": 0.0, "kp": 2e-5, "lambda": 0.0, "rd": 0.0, "rs": 0.0, "rg": 0.0,
    "cgso": 0.0, "cgdo": 0.0, "cbd": 0.0, "pb": 0.8, "mj": 0.5, "fc": 0.5,
    "is": 1e-14,
}


def fetlim(vnew: float, vold: float, vto: float) -> float:
    """SPICE DEVfetlim: limit a MOSFET gate voltage step by the region it starts in."""
    vtsthi = abs(2.0 * (vold - vto)) + 2.0
    vtstlo = vtsthi / 2.0 + 2.0
    vtox = vto + 3.5
    delv = vnew - vold
    if vold >= vto:
        if vold >= vtox:
            if delv <= 0.0:
                if vnew >= vtox:
                    if -delv > vtstlo:
                        vnew = vold - vtstlo
                else:
                    vnew = max(vnew, vto + 2.0)
            elif delv >= vtsthi:
                vnew = vold + vtsthi
        elif delv <= 0.0:
            vnew = max(vnew, vto - 0.5)
        else:
            vnew = min(vnew, vto + 4.0)
    elif delv <= 0.0:
        if -delv > vtsthi:
            vnew = vold - vtsthi
    else:
        vtemp = vto + 0.5
        if vnew <= vtemp:
            if delv > vtstlo:
                vnew = vold + vtstlo
        else:
            vnew = vtemp
    return vnew


def limvds(vnew: float, vold: float) -> float:
    """SPICE DEVlimvds: limit a MOSFET drain-source voltage step."""
    if vold >= 3.5:
        if vnew > vold:
            vnew = min(vnew, 3.0 * vold + 2.0)
        elif vnew < 3.5:
            vnew = max(vnew, 2.0)
    elif vnew > vold:
        vnew = min(vnew, 4.0)
    else:
        vnew = max(vnew, -0.5)
    return vnew


class MOSFET(Element):
    """MOSFET, SPICE level 1 (Shichman-Hodges, ngspice ``mos1``) with W = L = 1 so KP is the
    device's transconductance factor (A/V^2), bulk tied to source (a discrete part): square-law
    drain current with LAMBDA, series RD/RS/RG to internal nodes (RG as a resistor in SPICE),
    constant gate-source and gate-drain capacitance (CGSO, CGDO), and the drain-bulk body
    diode (IS, emission coefficient 1) with its
    depletion capacitance (CBD, PB, MJ, FC). ``polarity`` +1 N-channel, -1 P-channel.

    Nodes: d, g, s and the internal di, gi, si.
    """

    nonlinear = True
    has_charge = True

    def __init__(self, name, d, g, s, di, gi, si, polarity=1, **params):
        super().__init__(name, [d, g, s, di, gi, si])
        self.pol = 1 if polarity >= 0 else -1
        self.p = _card(params, MOS_DEFAULTS, f"MOSFET {name}")
        self.nvt = VT
        self.vcrit = self.nvt * math.log(self.nvt / (math.sqrt(2) * self.p["is"]))
        self.vbd = 0.0
        self.vgs = self.vds = 0.0
        self.limited = False

    def stamp_static(self, G, C):
        p = self.p
        d, g, s, di, gi, si = self.ix
        for r, a, k in ((p["rd"], d, di), (p["rg"], g, gi), (p["rs"], s, si)):
            if r > 0:
                G.conductance(a, k, 1.0 / r)
        if p["cgso"]:
            C.conductance(gi, si, p["cgso"])
        if p["cgdo"]:
            C.conductance(gi, di, p["cgdo"])

    def _limit(self, vgs, vds):
        """SPICE's step limits on the channel voltages between Newton iterations (DEVfetlim on
        the gate voltage of the side acting as source, DEVlimvds on vds), so an iterate far off
        cannot overflow the square law or wander off; Newton converges only unlimited."""
        vto = self.p["vto"] * self.pol
        if self.vds >= 0.0:
            vgs = fetlim(vgs, self.vgs, vto)
            vds = limvds(vds, self.vds)
        else:
            vgd = fetlim(vgs - vds, self.vgs - self.vds, vto)
            vds = -limvds(-vds, -self.vds)
            vgs = vgd + vds
        return vgs, vds

    def _ids(self, vgs, vds):
        """Drain current (into drain) for vds >= 0 and its derivatives (gm, gds)."""
        p = self.p
        vov = vgs - p["vto"] * self.pol  # vto given with its sign; polarity-scaled below
        lam = p["lambda"]
        if vov <= 0.0:
            return 0.0, 0.0, 0.0
        beta = p["kp"]
        if vds < vov:  # linear
            ids = beta * vds * (vov - vds / 2.0) * (1.0 + lam * vds)
            gm = beta * vds * (1.0 + lam * vds)
            gds = beta * (vov - vds) * (1.0 + lam * vds) + beta * vds * (vov - vds / 2.0) * lam
        else:
            ids = beta / 2.0 * vov * vov * (1.0 + lam * vds)
            gm = beta * vov * (1.0 + lam * vds)
            gds = beta / 2.0 * vov * vov * lam
        return ids, gm, gds

    def stamp_nl(self, x, G, f, x_old=None):
        s_ = self.pol
        di, gi, si = self.ix[3:]
        vd, vg, vs = _v(x, di), _v(x, gi), _v(x, si)
        vgs_raw, vds_raw = s_ * (vg - vs), s_ * (vd - vs)
        vgs, vds = self._limit(vgs_raw, vds_raw)
        ch_limited = (abs(vgs - vgs_raw) > 1e-9 + 1e-6 * abs(vgs_raw)
                      or abs(vds - vds_raw) > 1e-9 + 1e-6 * abs(vds_raw))
        self.vgs, self.vds = vgs, vds
        vg, vd = vs + s_ * vgs, vs + s_ * vds  # the linearisation point, from the limited values
        # channel: symmetric device, swap drain and source when vds < 0
        if vds >= 0.0:
            ids, gm, gds = self._ids(vgs, vds)
            # i into di = s*ids; d/d(vd, vg, vs)
            jd = [gds, gm, -(gm + gds)]
            idd = s_ * ids
        else:
            vgd = s_ * (vg - vd)
            ids, gm, gds = self._ids(vgd, -vds)
            # current flows source -> drain inside: i into di = -s*ids(vgd, vsd)
            jd = [gm + gds, -gm, -gds]  # d(-s ids(vgd, vsd))/d(vd, vg, vs)
            idd = -s_ * ids
        jac = [jd, [0.0, 0.0, 0.0], [-v for v in jd]]
        cur = [idd, 0.0, -idd]
        _stamp_terminals([di, gi, si], cur, jac, [vd, vg, vs], G, f)
        # body diode: bulk (= source) to drain for N; anode at source for N, at drain for P
        vbd_raw = s_ * (vs - vd)
        vbd = pnjlim(vbd_raw, self.vbd, self.nvt, self.vcrit)
        self.limited = ch_limited or abs(vbd - vbd_raw) > 1e-9 + 1e-6 * abs(vbd_raw)
        self.vbd = vbd
        i, g = _junction(vbd, self.p["is"], self.nvt)
        # current s*i from source to drain through the diode: into si = s*i, into di = -s*i
        vlin_s = vd + s_ * vbd
        _stamp_terminals([si, di], [s_ * i, -s_ * i], [[g, -g], [-g, g]], [vlin_s, vd], G, f)

    def stamp_q(self, x, Cq, q):
        p = self.p
        if not p["cbd"]:
            return
        s_ = self.pol
        di, si = self.ix[3], self.ix[5]
        vbd = s_ * (_v(x, si) - _v(x, di))
        qd, cd = depletion(vbd, p["cbd"], p["pb"], p["mj"], p["fc"])
        _stamp_charges([si, di], [s_ * qd, -s_ * qd], [[cd, -cd], [-cd, cd]], Cq, q)

    def _mname(self):
        return "M_" + "".join(ch if ch.isalnum() else "_" for ch in self.name)

    def spice(self, nm):
        d, g, s, _di, gi, _si = self.nodes
        out = [f"M{self.name} {nm(d)} {nm(gi)} {nm(s)} {nm(s)} {self._mname()} L=1 W=1"]
        if self.p["rg"]:  # level 1 has no gate resistance: an explicit resistor
            out.append(f"R{self.name}_G {nm(g)} {nm(gi)} {self.p['rg']:.6g}")
        return out

    def spice_models(self):
        kind = "NMOS" if self.pol > 0 else "PMOS"
        p = dict(self.p)
        p.pop("rg")
        body = " ".join(f"{k.upper()}={v:.6g}" for k, v in p.items())
        return [f".model {self._mname()} {kind}(LEVEL=1 {body})"]


JFET_DEFAULTS = {
    "vto": -2.0, "beta": 1e-4, "lambda": 0.0, "rd": 0.0, "rs": 0.0,
    "cgs": 0.0, "cgd": 0.0, "pb": 1.0, "is": 1e-14, "n": 1.0, "fc": 0.5, "m": 0.5,
}
# accepted at their no-effect value only (B: ngspice's doping-tail term, 1 = square law)
JFET_NEUTRAL = {"b": 1.0, "kf": 0.0, "af": 1.0, "betatce": 0.0, "vtotc": 0.0, "xti": None,
                "tnom": None}


class JFET(Element):
    """Junction FET, SPICE level 1 (Shichman-Hodges, ngspice ``jfet`` with B = 1): drain
    current BETA (1 + LAMBDA vds) (2 vgst - vds) vds in the linear region and
    BETA (1 + LAMBDA vds) vgst^2 in saturation (vgst = vgs - VTO, so IDSS = BETA VTO^2),
    symmetric in drain and source; gate-source and gate-drain junctions (IS, N) with
    depletion charge (CGS, CGD at zero bias, PB, M, FC); series RD, RS to internal nodes.
    ``polarity`` +1 N-channel, -1 P-channel; VTO is negative for both (depletion), as in SPICE.

    Nodes: d, g, s and the internal di, si.
    """

    nonlinear = True
    has_charge = True

    def __init__(self, name, d, g, s, di, si, polarity=1, **params):
        super().__init__(name, [d, g, s, di, si])
        self.pol = 1 if polarity >= 0 else -1
        card = dict(params)
        for k in list(card):
            neutral = JFET_NEUTRAL.get(k.lower(), "absent")
            if neutral == "absent":
                continue
            v = card.pop(k)
            if neutral is not None and float(v) != neutral:
                raise Unsupported(f"JFET {name}: {k.upper()}={v} is not modelled")
        self.p = _card(card, JFET_DEFAULTS, f"JFET {name}")
        self.nvt = self.p["n"] * VT
        self.vcrit = self.nvt * math.log(self.nvt / (math.sqrt(2) * self.p["is"]))
        self.vgs = self.vgd = 0.0
        self.limited = False

    def stamp_static(self, G, C):
        d, _g, s, di, si = self.ix
        for r, a, k in ((self.p["rd"], d, di), (self.p["rs"], s, si)):
            if r > 0:
                G.conductance(a, k, 1.0 / r)

    def channel(self, vgs, vgd):
        """Drain current (into the internal drain, N-channel sense) and its derivatives
        (d/dvgs, d/dvgd) for junction voltages ``vgs``, ``vgd`` (ngspice ``jfetload``, B = 1)."""
        p = self.p
        vds = vgs - vgd
        if vds >= 0.0:  # normal mode
            vgst = vgs - p["vto"]
            if vgst <= 0.0:
                return 0.0, 0.0, 0.0
            betap = p["beta"] * (1.0 + p["lambda"] * vds)
            if vgst >= vds:  # linear
                cd = betap * vds * (2.0 * vgst - vds)
                gm = 2.0 * betap * vds
                gds = betap * 2.0 * (vgst - vds) + p["beta"] * p["lambda"] * vds * (2.0 * vgst - vds)
            else:
                cd = betap * vgst * vgst
                gm = 2.0 * betap * vgst
                gds = p["beta"] * p["lambda"] * vgst * vgst
            # vds = vgs - vgd: d/dvgs = gm + gds, d/dvgd = -gds
            return cd, gm + gds, -gds
        # inverse mode: the drain acts as source
        cd, dvgd, dvgs = self.channel(vgd, vgs)
        return -cd, -dvgs, -dvgd

    def _volts(self, x):
        _d, g, _s, di, si = self.ix
        s_ = self.pol
        return s_ * (_v(x, g) - _v(x, si)), s_ * (_v(x, g) - _v(x, di))

    def stamp_nl(self, x, G, f, x_old=None):
        s_ = self.pol
        _d, g, _s, di, si = self.ix
        vgs_raw, vgd_raw = self._volts(x)
        vgs = pnjlim(vgs_raw, self.vgs, self.nvt, self.vcrit)
        vgd = pnjlim(vgd_raw, self.vgd, self.nvt, self.vcrit)
        self.limited = (abs(vgs - vgs_raw) > 1e-9 + 1e-6 * abs(vgs_raw)
                        or abs(vgd - vgd_raw) > 1e-9 + 1e-6 * abs(vgd_raw))
        self.vgs, self.vgd = vgs, vgd
        ig_s, ggs = _junction(vgs, self.p["is"], self.nvt)
        ig_d, ggd = _junction(vgd, self.p["is"], self.nvt)
        cd, dvgs, dvgd = self.channel(vgs, vgd)
        # currents into (di, g, si), N sense; vgs = vg - vsi, vgd = vg - vdi
        # into di: cd - ig_d; into g: ig_s + ig_d; into si: -cd - ig_s
        jd = [-(dvgd - ggd), dvgs + dvgd - ggd, -dvgs]  # d(cd - ig_d)/d(vdi, vg, vsi)
        jg = [-ggd, ggs + ggd, -ggs]
        js = [-(jd[k] + jg[k]) for k in range(3)]
        vg = _v(x, g)
        vlin = [vg - s_ * vgd, vg, vg - s_ * vgs]
        cur = [s_ * (cd - ig_d), s_ * (ig_s + ig_d), s_ * (-cd - ig_s)]
        _stamp_terminals([di, g, si], cur, [jd, jg, js], vlin, G, f)

    def stamp_q(self, x, Cq, q):
        p = self.p
        s_ = self.pol
        _d, g, _s, di, si = self.ix
        vgs, vgd = self._volts(x)
        for cj, node, v in ((p["cgs"], si, vgs), (p["cgd"], di, vgd)):
            if cj:
                qj, cc = depletion(v, cj, p["pb"], p["m"], p["fc"])
                _stamp_charges([g, node], [s_ * qj, -s_ * qj], [[cc, -cc], [-cc, cc]], Cq, q)

    def _mname(self):
        return "J_" + "".join(ch if ch.isalnum() else "_" for ch in self.name)

    def spice(self, nm):
        d, g, s = self.nodes[:3]
        return [f"J{self.name} {nm(d)} {nm(g)} {nm(s)} {self._mname()}"]

    def spice_models(self):
        kind = "NJF" if self.pol > 0 else "PJF"
        # ngspice's JFET has no emission coefficient: N is written only when it is not 1
        body = " ".join(f"{k.upper()}={v:.6g}" for k, v in self.p.items()
                        if k != "n" or v != 1.0)
        return [f".model {self._mname()} {kind}(LEVEL=1 {body})"]


DIODE_DEFAULTS = {"is": 1e-14, "n": 1.0, "rs": 0.0, "cjo": 0.0, "vj": 1.0, "m": 0.5, "fc": 0.5,
                  "tt": 0.0, "ikf": 0.0, "isr": 0.0, "nr": 2.0, "bv": 0.0, "ibv": 1e-3,
                  "nbv": 0.0}
DIODE_NEUTRAL = {"xti": None, "eg": None, "kf": 0.0, "af": 1.0, "tnom": None}


def breakdown_voltage(bv, ibv, i_s, nbv_vt):
    """ngspice ``diotemp``: the junction voltage where the reverse breakdown current reaches
    IBV, so the breakdown exponential joins the reverse current."""
    if ibv < i_s * bv / VT:
        return bv
    xbv = bv - nbv_vt * math.log(1 + ibv / i_s)
    for _ in range(25):
        xbv = bv - nbv_vt * math.log(ibv / i_s + 1 - xbv / VT)
        xcbv = i_s * (math.exp((bv - xbv) / nbv_vt) - 1 + xbv / VT)
        if abs(xcbv - ibv) <= 1e-3 * ibv:
            break
    return xbv


class JunctionDiode(Element):
    """Diode, SPICE level 1 (ngspice ``dio`` at its nominal temperature): Shockley current
    (IS, N) with the cubic reverse tail below -3 N Vt, recombination current (ISR, NR, shaped
    by VJ and M), high-injection knee IKF, reverse breakdown (BV, IBV, NBV), GMIN; series RS to
    an internal anode; depletion charge (CJO, VJ, M, FC) and diffusion charge TT x current.
    A vendor card runs unchanged; parameters it does not model are refused by name.

    Nodes: a, k and the internal ai (= a when RS is 0).
    """

    nonlinear = True
    has_charge = True

    def __init__(self, name, a, k, ai, **params):
        super().__init__(name, [a, k, ai])
        card = {("cjo" if key.lower() == "cj0" else key.lower()): v for key, v in params.items()}
        for key in list(card):
            neutral = DIODE_NEUTRAL.get(key, "absent")
            if neutral == "absent":
                continue
            v = card.pop(key)
            if neutral is not None and float(v) != neutral:
                raise Unsupported(f"diode {name}: {key.upper()}={v} is not modelled")
        self.given = set(card)
        self.p = _card(card, DIODE_DEFAULTS, f"diode {name}")
        p = self.p
        self.vte = p["n"] * VT
        self.vtr = p["nr"] * VT
        self.vtb = (p["nbv"] or p["n"]) * VT
        self.vcrit = self.vte * math.log(self.vte / (math.sqrt(2) * p["is"]))
        self.xbv = breakdown_voltage(p["bv"], p["ibv"], p["is"], self.vtb) if p["bv"] else 0.0
        self.vd = 0.0
        self.limited = False

    def current(self, vd):
        """Junction current (anode to cathode, GMIN excluded) and its conductance."""
        p, vte, i_s = self.p, self.vte, self.p["is"]
        if vd >= -3 * vte:
            evd = math.exp(min(vd / vte, 200.0))
            cd, gd = i_s * (evd - 1), i_s * evd / vte
            if p["isr"]:
                er = math.exp(min(vd / self.vtr, 200.0))
                cr, gr = p["isr"] * (er - 1), p["isr"] * er / self.vtr
                t1 = (1 - vd / p["vj"]) ** 2 + 0.005
                fac = t1 ** (p["m"] / 2)
                dfac = -p["m"] * (1 - vd / p["vj"]) / p["vj"] * t1 ** (p["m"] / 2 - 1)
                cd, gd = cd + cr * fac, gd + gr * fac + cr * dfac
            if p["ikf"] and cd > 1e-18:
                sq = math.sqrt(cd / p["ikf"])
                gd = ((1 + sq) * gd - cd * gd / (2 * sq * p["ikf"])) / (1 + 2 * sq + cd / p["ikf"])
                cd = cd / (1 + sq)
            return cd, gd
        rec = 0.0
        if p["isr"]:
            v3 = -3 * vte
            rec = (((1 - v3 / p["vj"]) ** 2 + 0.005) ** (p["m"] / 2)
                   * p["isr"] * (math.exp(v3 / self.vtr) - 1))
        if not p["bv"] or vd >= -self.xbv:
            arg = (3 * vte / (vd * math.e)) ** 3
            return -i_s * (1 + arg) + rec, i_s * 3 * arg / vd
        ev = math.exp(min(-(self.xbv + vd) / self.vtb, 200.0))
        return -i_s * ev + rec, i_s * ev / self.vtb

    def _limit(self, v_raw):
        p = self.p
        if p["bv"] and v_raw < min(0.0, -self.xbv + 10 * self.vtb):
            vt = -(v_raw + self.xbv)
            vt = pnjlim(vt, -(self.vd + self.xbv), self.vtb, self.vcrit)
            return -(vt + self.xbv)
        return pnjlim(v_raw, self.vd, self.vte, self.vcrit)

    def stamp_static(self, G, C):
        a, _k, ai = self.ix
        if self.p["rs"] > 0:
            G.conductance(a, ai, 1.0 / self.p["rs"])

    def stamp_nl(self, x, G, f, x_old=None):
        _a, k, ai = self.ix
        v_raw = _v(x, ai) - _v(x, k)
        vd = self._limit(v_raw)
        self.limited = abs(vd - v_raw) > 1e-9 + 1e-6 * abs(v_raw)
        self.vd = vd
        i, g = self.current(vd)
        i, g = i + GMIN * vd, g + GMIN
        vk = _v(x, k)
        _stamp_terminals([ai, k], [i, -i], [[g, -g], [-g, g]], [vk + vd, vk], G, f)

    def stamp_q(self, x, Cq, q):
        p = self.p
        _a, k, ai = self.ix
        vd = _v(x, ai) - _v(x, k)
        qd, cd = depletion(vd, p["cjo"], p["vj"], p["m"], p["fc"])
        if p["tt"]:
            i, g = self.current(vd)
            qd += p["tt"] * i
            cd += p["tt"] * g
        if qd or cd:
            _stamp_charges([ai, k], [qd, -qd], [[cd, -cd], [-cd, cd]], Cq, q)

    def _mname(self):
        return "D_" + "".join(ch if ch.isalnum() else "_" for ch in self.name)

    def spice(self, nm):
        return [f"D{self.name} {nm(self.nodes[0])} {nm(self.nodes[1])} {self._mname()}"]

    def spice_models(self):
        body = " ".join(f"{k.upper()}={v:.6g}" for k, v in self.p.items()
                        if k in self.given or k in ("is", "n"))
        return [f".model {self._mname()} D({body})"]

def ids_level1(vgs, vds, vto, kp, lam=0.0):
    """Level-1 drain current for vds >= 0 (N-channel sign convention); a helper for fits."""
    vov = vgs - vto
    if vov <= 0:
        return 0.0
    if vds < vov:
        return kp * vds * (vov - vds / 2) * (1 + lam * vds)
    return kp / 2 * vov * vov * (1 + lam * vds)


__all__ = ["BJT", "JFET", "MOSFET", "JunctionDiode", "Unsupported", "depletion", "ids_level1", "np"]
