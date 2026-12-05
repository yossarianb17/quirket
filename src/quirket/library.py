"""Part library and the default KiCad mapping rules (M3).

A board imports with no board-specific Python: each schematic component is mapped, in order, by

1. a ``Quirket`` field on the symbol: a library entry name (``AM26C32``), or ``skip: <reason>``
   to flag it on purpose; extra fields named ``Quirket.<param>`` set block parameters; then
   parts not fitted (KiCad's DNP flag, or a value such as ``DNI`` or ``100n DNP``) are flagged;
2. KiCad's own simulation fields (``Sim.Device``, ``Sim.Type``, ``Sim.Params``, ``Sim.Pins``)
   for passives and DC sources;
3. the part library, matched on the symbol value or library part name (``AM26C31*``);
4. built-in passives by symbol (``Device:R``, ``Device:C_Small`` ...) or reference prefix;
5. flags with a reason for parts that have no circuit model: connectors, mechanical parts,
   crystals, parts excluded from simulation in KiCad.

Anything else is flagged "no rule matches". ``params`` passed to :func:`default_rules` override
block parameters per reference (``{"U1": {"baud": 1e6}}``).
"""

from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass, field

from quirket.blocks import Capacitor, Diode, Inductor, ISource, Resistor, VSource
from quirket.io.kicad import Component, Rule, net_name, parse_value
from quirket.parts.analog_devices import AD8226
from quirket.parts.coils import AirCoil, ToroidCoil
from quirket.parts.diodes import ap1117_fixed, ap2120_fixed
from quirket.parts.microchip import ATmega328P, ATmega2560
from quirket.parts.minicircuits import GALI39
from quirket.parts.skyworks import Si5351A
from quirket.parts.ti import SN74AC74, SN74CBT3253, am26c31_channels, am26c32_channels


def bind_by_number(cls, ref: str, pins: dict, pin_map: dict | None = None, **params):
    """One block of ``cls``, its pins wired by the ``number`` each pin declares, or by
    ``pin_map`` ({block pin name: board pin number}) where given (a generic block, or a part
    in another package)."""
    pin_map = {str(k): str(v) for k, v in (pin_map or {}).items()}
    bad = sorted(set(pin_map) - set(cls.pins()))
    if bad:
        raise ValueError(f"{ref}: {cls.__name__} has no pin {bad[0]!r} (pins: "
                         f"{', '.join(cls.pins())})")
    kw = {name: pins.get(pin_map.get(name, p.number)) for name, p in cls.pins().items()
          if pin_map.get(name, p.number)}
    return [cls(ref, **kw, **params)]


@dataclass
class Part:
    """A library entry: ``make(ref, pins, **params) -> list of blocks``."""

    name: str
    patterns: list[str]
    make: object
    description: str = ""
    aliases: list[str] = field(default_factory=list)

    def matches(self, comp: Component) -> bool:
        keys = [comp.value.upper(), comp.part.upper(), _field(comp, "MPN").upper()]
        return any(fnmatch.fnmatchcase(k, p.upper()) for k in keys if k for p in self.patterns)


LIBRARY: dict[str, Part] = {}


def register(part: Part):
    LIBRARY[part.name.upper()] = part
    for a in part.aliases:
        LIBRARY[a.upper()] = part
    return part


register(Part("AM26C31", ["AM26C31*"], am26c31_channels,
              "TI quad RS-422 driver, SOIC-16 pinout; one block per used channel",
              aliases=["ti.AM26C31"]))
register(Part("AM26C32", ["AM26C32*"], am26c32_channels,
              "TI quad RS-422 receiver, SOIC-16 pinout; one block per used channel",
              aliases=["ti.AM26C32"]))
def _led(i_s, n):
    def make(ref, pins, **kw):
        kw.setdefault("i_s", i_s)
        kw.setdefault("n", n)
        return [Diode(ref, pins.get("2"), pins.get("1"), **kw)]  # KiCad LED: 1 = K, 2 = A

    return make


# Lite-On LTST-C191KGKT (AlInGaP green 0603), spec DS22-2000-228 rev L: VF 1.9-2.4 V at 20 mA
# (3.3), about 2.0 V on the typical IF-VF curve (fig. 2); n = 2 assumed, i_s from that point.
# Model note: vault/Shared/Models/LTST-C191KGKT.md.
register(Part("LTST-C191KGKT", ["LTST-C191KGKT*"], _led(3.2e-19, 2.0),
              "green 0603 LED, diode fitted to VF = 2.0 V at 20 mA (DS22-2000-228 fig. 2)"))
def _qpc6044(ref, pins, **kw):
    from quirket.parts.qorvo import QPC6044

    if pins.get("19") not in (None, "", "GND"):
        raise ValueError("QPC6044 with 3-pin control (V3, pin 19, not grounded) is not modelled")
    return bind_by_number(QPC6044, ref, pins, **kw)


def _ti(cls_name):
    def make(ref, pins, **kw):
        from quirket.parts import ti

        return bind_by_number(getattr(ti, cls_name), ref, pins, **kw)
    return make


register(Part("SN74LVC2G17", ["SN74LVC2G17*", "74LVC2G17*"], _ti("SN74LVC2G17"),
              "TI dual Schmitt-trigger buffer, 6-pin SC70/SOT-23 (SCES381O)",
              aliases=["ti.SN74LVC2G17"]))
register(Part("SN74LVC1G14", ["SN74LVC1G14*", "74LVC1G14*"], _ti("SN74LVC1G14"),
              "TI single Schmitt-trigger inverter, 5-pin SC70/SOT-23 (SCES218AA)",
              aliases=["ti.SN74LVC1G14"]))
register(Part("QPC6044", ["QPC6044*"], _qpc6044,
              "Qorvo absorptive SP4T 5 MHz-6 GHz, 2-pin control (V3 grounded), QFN-24; "
              "S from the Rev. J tables (no published phase)", aliases=["qorvo.QPC6044"]))
register(Part("ATmega2560", ["ATMEGA2560*"],
              lambda ref, pins, **kw: bind_by_number(ATmega2560, ref, pins, **kw),
              "Microchip ATmega2560, TQFP-100 pin numbers", aliases=["microchip.ATmega2560"]))
register(Part("ATmega328P", ["ATMEGA328*"],
              lambda ref, pins, **kw: bind_by_number(ATmega328P, ref, pins, **kw),
              "Microchip ATmega328/P, TQFP-32 pin numbers; firmware as Python, TWI controller",
              aliases=["microchip.ATmega328P"]))
register(Part("Si5351A", ["SI5351A*"],
              lambda ref, pins, **kw: bind_by_number(Si5351A, ref, pins, **kw),
              "Skyworks Si5351A I2C clock generator, 10-MSOP; outputs as RF square-wave harmonics",
              aliases=["skyworks.Si5351A"]))
for _v, _code in ((1.5, "15"), (1.8, "18"), (2.5, "25"), (3.3, "33"), (5.0, "50")):
    register(Part(f"AP1117-{_code}", [f"AP1117*{_code}*"], ap1117_fixed(_v),
                  f"Diodes AP1117 {_v} V LDO regulator, SOT-223 pin numbers (DS31009 Rev. 24-3)",
                  aliases=[f"diodes.AP1117-{_code}"]))
for _v in ("1.2", "1.5", "1.8", "2.5", "3.3", "5.0"):
    register(Part(f"AP2120N-{_v}", [f"AP2120N-{_v}*"], ap2120_fixed(float(_v)),
                  f"Diodes AP2120 {_v} V low-noise LDO, SOT-23 (N) pin numbers (DS41206 Rev. 4-2)",
                  aliases=[f"diodes.AP2120N-{_v}"]))
register(Part("SN74AC74", ["SN74AC74*", "74AC74*"],
              lambda ref, pins, **kw: bind_by_number(SN74AC74, ref, pins, **kw),
              "TI dual D flip-flop, 14-pin; timing read at its supply, f_max / setup / hold "
              "checked (SCAS521H)", aliases=["ti.SN74AC74"]))
register(Part("SN74CBT3253", ["SN74CBT3253*", "74CBT3253*"],
              lambda ref, pins, **kw: bind_by_number(SN74CBT3253, ref, pins, **kw),
              "TI dual 1-of-4 FET multiplexer, 16-pin; switches of r_on (SCDS123B)",
              aliases=["ti.SN74CBT3253"]))
register(Part("AD8226", ["AD8226*"],
              lambda ref, pins, **kw: bind_by_number(AD8226, ref, pins, **kw),
              "Analog Devices instrumentation amplifier, SOIC/MSOP-8; gain from the board's RG "
              "(Rev. D)", aliases=["adi.AD8226"]))
register(Part("GALI-39", ["GALI-39*"],
              lambda ref, pins, **kw: bind_by_number(GALI39, ref, pins, **kw),
              "Mini-Circuits GALI-39 gain block, SOT-89; linear, DC bias (GALI-39-D+ REV. OR)",
              aliases=["minicircuits.GALI-39"]))


def _bind(module, cls_name):
    def make(ref, pins, **kw):
        import importlib

        cls = getattr(importlib.import_module(f"quirket.parts.{module}"), cls_name)
        return bind_by_number(cls, ref, pins, **kw)
    return make


for _name, _pats, _mod, _cls, _desc in (
    ("MMBT3904", ["MMBT3904*"], "discretes", "MMBT3904",
     "NPN general purpose, SOT-23 pin numbers (a TO-92 2N3904 differs); Fairchild Process 23 card"),
    ("MMBT3906", ["MMBT3906*"], "discretes", "MMBT3906",
     "PNP general purpose, SOT-23; Fairchild Gummel-Poon card"),
    ("2SC3357", ["2SC3357*", "NE85634*"], "discretes", "NE85634",
     "NPN RF transistor, SOT-89; CEL NE856 series Gummel-Poon card"),
    ("BSS138", ["BSS138*"], "discretes", "BSS138",
     "N-MOSFET 50 V logic level, SOT-23; level-1 fit to onsemi BSS138L/D Rev. 2"),
    ("Si2369DS", ["SI2369*"], "discretes", "SI2369DS",
     "P-MOSFET 30 V, SOT-23; level-1 fit to Vishay 62865 Rev. A"),
    ("SN74LVC1G00", ["SN74LVC1G00*", "74LVC1G00*"], "ti", "SN74LVC1G00",
     "TI single 2-input NAND, 5-pin (SCES212AC)"),
    ("PCA9554A", ["PCA9554A*"], "ti", "PCA9554A",
     "TI 8-bit I2C I/O expander, TSSOP-16 (SCPS127F)"),
    ("MCP4725", ["MCP4725*"], "microchip", "MCP4725",
     "Microchip 12-bit I2C DAC, SOT-23-6 (DS22039D)"),
    ("24CW640", ["24CW640*"], "microchip", "EEPROM24CW",
     "Microchip 64-Kbit I2C EEPROM, SOT-23-5 (DS20005772C)"),
    ("AS169-73", ["AS169-73*"], "skyworks", "AS169_73",
     "SPDT GaAs switch, SOT-23-6; switches from insertion loss and isolation (11/99A)"),
    ("MMBFJ310", ["MMBFJ310*", "SMMBFJ310*"], "discretes", "MMBFJ310",
     ("N-JFET VHF/UHF, SOT-23 (1 D, 2 S, 3 G); level-1 card at typ / low / high corners "
      "inside the limits of MMBFJ309LT1/D Rev. 7 (no typical values published)")),
    ("BAT54", ["BAT54", "BAT54-7*", "BAT54-7-F"], "discretes", "BAT54",
     "Schottky diode, SOT-23 (1 A, 3 K); Diodes Inc. (Zetex) SPICE model v1.0"),
    ("ADE-1", ["ADE-1", "ADE-1+"], "minicircuits", "ADE1",
     "Mini-Circuits level 7 double-balanced mixer; diode ring fitted to its conversion loss"),
    ("LMC6482", ["LMC6482*"], "ti", "LMC6482",
     "TI dual CMOS rail-to-rail op-amp, SOIC-8; behavioural (SNOS674J)"),
    ("LM380", ["LM380*"], "ti", "LM380",
     "TI 2.5 W audio power amplifier, 14-pin PDIP; behavioural (SNAS546C)"),
    ("DG449", ["DG449*"], "vishay", "DG449",
     "Vishay SPDT analog switch, SOT23-8 (73897 Rev. B)"),
):
    register(Part(_name, _pats, _bind(_mod, _cls), _desc, aliases=[f"{_mod}.{_name}"]))


def _regulator(module, maker, vout):
    def make(ref, pins, **kw):
        import importlib

        return getattr(importlib.import_module(f"quirket.parts.{module}"), maker)(vout)(
            ref, pins, **kw)
    return make


# only the versions whose figures the model carries (other voltages: other columns)
for _v, _code in ((5.0, "5.0"),):
    register(Part(f"NCP1117-{_code}", [f"NCP1117*{_code}*"],
                  _regulator("onsemi", "ncp1117_fixed", _v),
                  f"onsemi NCP1117 {_v} V LDO, SOT-223 pin numbers (NCP1117/D Rev. 30)",
                  aliases=[f"onsemi.NCP1117-{_code}"]))
for _v in (8,):
    register(Part(f"MC78M{_v:02d}", [f"MC78M{_v:02d}*"], _regulator("onsemi", "mc78m_fixed", float(_v)),
                  f"onsemi MC78M{_v:02d} {_v} V regulator, DPAK pin numbers (MC78M00/D Rev. 7)",
                  aliases=[f"onsemi.MC78M{_v:02d}"]))
for _v, _code in ((3.3, "33"),):
    register(Part(f"ME6211A{_code}", [f"ME6211A{_code}M3*"], _regulator("microne", "me6211_fixed", _v),
                  f"Microne ME6211 {_v} V LDO, SOT23-3 A-version pin numbers (V20)",
                  aliases=[f"microne.ME6211A{_code}"]))


# generic power-entry and protection types: no part number to match; a project picks them with
# [blocks] U3 = { part = "LDO", pins = { VIN = "1", ... }, params = { vout = 3.3, ... } }
def _generic(cls_name):
    def make(ref, pins, pin_map=None, **kw):
        from quirket.parts import generic

        return bind_by_number(getattr(generic, cls_name), ref, pins, pin_map=pin_map, **kw)
    make.takes_pins = True
    return make


register(Part("LDO", [], _generic("LDO"),
              "generic linear regulator from its data sheet figures (vout +- tol, dropout, "
              "i_q, EN thresholds and pull, current limit); typ / low / high corners",
              aliases=["generic.LDO"]))
register(Part("TVS", [], _generic("TVS"),
              "generic TVS diode from its data sheet figures (v_rwm, v_br min / max at i_t, "
              "v_c at i_pp, i_r, c_j); uni- or bidirectional; typ / low / high corners",
              aliases=["generic.TVS"]))
register(Part("ESD", [], _generic("ESD"),
              "generic ESD protection for one line (c_io, breakdown and clamp figures); IO to "
              "GND, or steering diodes to VCC; typ / low / high corners",
              aliases=["generic.ESD"]))


# hand-wound coils: no part number to match; picked with [blocks] L1 = { part = "AirCoil", ... }
register(Part("AirCoil", [], lambda ref, pins, **kw: [AirCoil(ref, pins.get("1"), pins.get("2"), **kw)],
              "single-layer air-cored coil from its winding (turns, former, wire, pitch)",
              aliases=["coils.AirCoil"]))
register(Part("ToroidCoil", [], lambda ref, pins, **kw: [ToroidCoil(ref, pins.get("1"), pins.get("2"), **kw)],
              "wire on a toroid core of datasheet AL (turns, core size, wire)",
              aliases=["coils.ToroidCoil"]))


# crystals and crystal filters: the part number does not give the motional figures, so a
# project picks them with [blocks] Y1 = { part = "Crystal", params = { f = ..., cm = ... } }
register(Part("Crystal", [], lambda ref, pins, **kw: bind_by_number(
    __import__("quirket.parts.crystals", fromlist=["Crystal"]).Crystal, ref, pins, **kw),
    "quartz crystal, Butterworth-Van Dyke (f, cl, cm, rm, c0)", aliases=["crystals.Crystal"]))
register(Part("CoupledResonatorFilter", [], lambda ref, pins, **kw: bind_by_number(
    __import__("quirket.parts.crystals", fromlist=["CoupledResonatorFilter"]).CoupledResonatorFilter,
    ref, pins, **kw),
    "two-pole monolithic crystal filter from its data sheet (f0, bw, loss, termination)",
    aliases=["crystals.CoupledResonatorFilter", "MCF2"]))


# ---------------------------------------------------------------------------------------------
_TWO_PIN = {"R": (Resistor, "r"), "C": (Capacitor, "c"), "L": (Inductor, "l")}
_PASSIVE_SYMBOLS = {"R": "R", "C": "C", "L": "L"}


def _field(comp: Component, name: str, default: str = "") -> str:
    for k, v in comp.fields.items():
        if k.lower() == name.lower():
            return v
    return default


def _sim_params(text: str) -> dict[str, str]:
    """``key=value`` pairs from a Sim.Params field (values may be quoted)."""
    return {k.lower(): v for k, v in re.findall(r'(\w+)\s*=\s*"?([^"\s]+)"?', text)}


def _sim_pin_order(comp: Component) -> list[str]:
    """Symbol pin numbers in model-pin order (+ / 1 first) from ``Sim.Pins``; default 1, 2."""
    spec = _field(comp, "Sim.Pins")
    if not spec:
        return ["1", "2"]
    pairs = dict(tok.split("=", 1) for tok in spec.split() if "=" in tok)
    rank = {"1": 0, "+": 0, "a": 0, "2": 1, "-": 1, "k": 1}
    order = sorted(pairs, key=lambda sym: rank.get(pairs[sym].lower(), 9))
    return order if len(order) == 2 else ["1", "2"]


def _user_params(comp: Component, params: dict) -> dict:
    out = {}
    for k, v in comp.fields.items():
        if k.lower().startswith("quirket.") and v:
            name = k.split(".", 1)[1]
            try:
                out[name] = parse_value(v)
            except ValueError:
                out[name] = v
    out.update(params.get(comp.ref, {}))
    return out


def _value(text: str) -> float:
    """Lenient component value: first word, decimal comma allowed ('4,7uF', '22uF 10V')."""
    t = text.strip().split()[0] if text.strip() else text
    return parse_value(t.replace(",", "."))


def _prefix(ref: str) -> str:
    m = re.match(r"[A-Za-z_#]+", ref)
    return m.group(0).upper() if m else ""


def _passive_kind(comp: Component) -> str | None:
    lib_part = comp.part.split(":")[-1]
    for kind in _PASSIVE_SYMBOLS:
        if comp.lib in ("Device", "") and re.fullmatch(rf"{kind}(_.*)?", lib_part):
            return kind
    if _prefix(comp.ref) in _TWO_PIN:
        try:
            _value(comp.value)
            return _prefix(comp.ref)
        except ValueError:
            return None
    return None


def is_zero_ohm(comp: Component) -> bool:
    """A 0 ohm resistor (a jumper link): a resistor whose value parses to 0."""
    if _passive_kind(comp) != "R":
        return False
    try:
        return _value(comp.value) == 0.0
    except ValueError:
        return False


NOT_FITTED = re.compile(r"(?i)(?<![A-Z0-9])(DNI|DNP|DNF|NF|NO[ _-]?FIT|NOT[ _-]?FITTED|NO[ _-]?POP)"
                        r"(?![A-Z0-9])")
JUMPER_R = 1e-3  # ohm: a 0 ohm link whose nets stay apart (typical jumper resistance is mohm)


def zero_ohm_merges(nl, skip=(), apart=()) -> dict[str, str]:
    """Nets that 0 ohm links join: {dropped: kept}, raw netlist names. Of each link's two nets
    the one higher in the sheet hierarchy (fewer '/'), then the shorter name, is kept, so a
    connector's net keeps its name. Parts in ``skip`` (given a model in the project) stay, and so
    do links touching a net in ``apart`` (its copper is modelled, pin by pin): those become a
    ``JUMPER_R`` resistor instead."""
    merges: dict[str, str] = {}

    def root(n):
        while n in merges:
            n = merges[n]
        return n

    for ref, comp in sorted(nl.components.items()):
        own = any(k.lower().startswith(("sim.", "quirket")) or k.lower() in ("exclude_from_sim", "dnp")
                  for k in comp.fields)  # an earlier rule decides these
        if ref in skip or own or not is_zero_ohm(comp):
            continue
        a, b = (root(comp.pins.get(p, "")) for p in ("1", "2"))
        if not a or not b or a == b or net_name(a) in apart or net_name(b) in apart:
            continue
        keep, drop = sorted((a, b), key=lambda n: (n.strip("/").count("/"), len(n), n))
        merges[drop] = keep
    return {d: root(d) for d in merges}


def default_rules(params: dict | None = None) -> list[Rule]:
    params = params or {}

    # 1. explicit Quirket field
    def quirket_field(comp, pins):
        q = _field(comp, "Quirket").strip()
        if q.lower().startswith("skip"):
            return q.split(":", 1)[1].strip() if ":" in q else "skipped by its Quirket field"
        part = LIBRARY.get(q.upper())
        if part is None:
            return f"Quirket field names {q!r}, which is not in the part library"
        return part.make(comp.ref, pins, **_user_params(comp, params))

    # 1b. not fitted: KiCad's DNP flag, or a value that says so ("DNI", "100n DNP")
    def not_fitted(comp):
        return (_field(comp, "DNP").strip().lower() in ("1", "yes", "true")
                or NOT_FITTED.search(comp.value or "") is not None)

    # 2. excluded in KiCad
    def excluded(comp):
        return (_field(comp, "Sim.Enable") in ("0", "false")
                or _field(comp, "exclude_from_sim") in ("1", "yes", "true"))

    # 2b. KiCad simulation fields
    def sim_fields(comp, pins):
        dev = _field(comp, "Sim.Device").upper()
        sp = _sim_params(_field(comp, "Sim.Params"))
        kind = (_field(comp, "Sim.Type") or sp.get("type", "")).upper()
        a, b = (pins.get(p) for p in _sim_pin_order(comp))
        up = _user_params(comp, params)
        if dev == "SPICE":  # Sim.Params: type="C" model="100n"  or  type="V" model="DC 5"
            dev = sp.get("type", "").upper()
            model = re.search(r'model\s*=\s*"([^"]*)"', _field(comp, "Sim.Params"))
            model = model.group(1).strip() if model else ""
            m = re.fullmatch(r"(?i)(?:dc\s+)?(\S+)", model)
            if dev in _TWO_PIN and m:
                sp[_TWO_PIN[dev][1]] = m.group(1)
            elif dev in ("V", "I") and m:
                sp["dc"] = m.group(1)
            else:
                return f"KiCad SPICE model {model!r} has no Quirket equivalent yet"
        if dev in _TWO_PIN:
            cls, key = _TWO_PIN[dev]
            text = sp.get(key) or comp.value
            return [cls(comp.ref, a, b, _value(text), **up)]
        if dev in ("V", "I") and kind in ("", "DC"):
            text = sp.get("dc") or ("0" if "ac" in sp else comp.value)
            cls = VSource if dev == "V" else ISource
            return [cls(comp.ref, p=a, n=b, dc=_value(text), **up)]
        if dev == "D" and not _field(comp, "Sim.Name"):
            return [Diode(comp.ref, a, b, **up)]
        what = " ".join(x for x in (dev, kind, _field(comp, "Sim.Name")) if x)
        return f"KiCad sim model {what!r} has no Quirket equivalent yet"

    # 3. library by value / part name
    def library_match(comp):
        return any(p.matches(comp) for p in LIBRARY.values())

    def library_make(comp, pins):
        part = next(p for p in LIBRARY.values() if p.matches(comp))
        return part.make(comp.ref, pins, **_user_params(comp, params))

    # 4. built-in passives
    def passive(comp, pins):
        cls, key = _TWO_PIN[_passive_kind(comp) or _prefix(comp.ref)]
        up = _user_params(comp, params)
        if cls is Resistor and "3" in comp.pins:  # three pins: a potentiometer, wiper on 2
            from quirket.blocks import Potentiometer

            value = up.pop("r") if "r" in up else _value(comp.value)
            ends = {k: pins[n] for k, n in (("a", "1"), ("w", "2"), ("b", "3")) if pins.get(n)}
            return [Potentiometer(comp.ref, r=value, **ends, **up)]
        value = up.pop(key) if key in up else _value(comp.value)  # [params] may give a bare part its value
        return [cls(comp.ref, pins.get("1"), pins.get("2"), value, **up)]

    def is_connector(c):
        return c.lib.lower().startswith("connector") or _prefix(c.ref) in ("J", "P", "CN", "X")

    def is_mechanical(c):
        return (c.lib.lower().startswith("mechanical")
                or _prefix(c.ref) in ("H", "MH", "TP", "FID", "LOGO", "REF**"))

    def is_crystal(c):
        """A crystal, resonator or oscillator module (``X`` is used for these as well as for
        connectors: the symbol, footprint or value decides)."""
        text = f"{c.lib}:{c.part} {c.footprint}".lower()
        return (any(w in text for w in ("crystal", "resonator", "oscillator"))
                or _prefix(c.ref) == "Y"
                or (_prefix(c.ref) == "X" and re.search(r"\d\s*mhz", c.value.lower()) is not None))

    def bare_passive(c):
        """A resistor, capacitor or inductor drawn with no value (just "R")."""
        lib_part = c.part.split(":")[-1]
        return (_prefix(c.ref) in _TWO_PIN and c.value.strip().upper() in ("", "R", "C", "L", "~")
                and (c.lib in ("Device", "") or not lib_part or lib_part.upper().startswith(_prefix(c.ref))))

    return [
        Rule("Quirket field", lambda c: bool(_field(c, "Quirket").strip()), quirket_field),
        Rule("not fitted", not_fitted, lambda c, p: f"not fitted ({c.value or 'DNP'})"),
        Rule("excluded in KiCad", excluded, lambda c, p: "excluded from simulation in KiCad"),
        Rule("KiCad Sim fields", lambda c: bool(_field(c, "Sim.Device")), sim_fields),
        Rule("part library", library_match, library_make),
        Rule("0 ohm link", is_zero_ohm,
             lambda c, p: ("0 ohm link: its two nets are one node" if p.get("1") == p.get("2")
                           else [Resistor(c.ref, p.get("1"), p.get("2"), JUMPER_R)])),
        Rule("passive", lambda c: (_passive_kind(c) is not None and not bare_passive(c)) or (
            bare_passive(c) and _TWO_PIN[_prefix(c.ref)][1] in _user_params(c, params)), passive),
        Rule("no value", bare_passive,
             lambda c, p: f"no value on the schematic ({c.value or 'blank'}); give one in [params] "
                          f"({c.ref} = {{ {_TWO_PIN[_prefix(c.ref)][1]} = ... }}) or [blocks]"),
        Rule("crystal", is_crystal, lambda c, p: "no analog model; the clock is a part parameter"),
        Rule("connector", is_connector,
             lambda c, p: "board edge; a fixture or supply attaches to its nets"),
        Rule("mechanical", is_mechanical, lambda c, p: "mechanical part, no electrical model"),
        Rule("no model", lambda c: True,
             lambda c, p: f"no model for {c.value or c.part!r} in the part library"),
    ]


def bridge_pull_resistors(circuit, rails=("+5V", "+3V3", "VCC", "GND")):
    """Turn resistors between a digital net and a rail into weak digital pulls (``Pull``).

    The engine keeps analog and digital nets apart; a 10 k pull-up on a UART line would join
    them. Returns the references converted. Call after every block (fixtures too) is added.
    """
    from quirket.blocks import Pull

    digital = set()
    for blk in circuit.blocks.values():
        for pname, pin in blk.pins().items():
            net = blk._nets.get(pname)
            if net and pin.domain == "digital" and not isinstance(blk, Resistor):
                digital.add(net)
    done = []
    for name, blk in list(circuit.blocks.items()):
        if not isinstance(blk, Resistor):
            continue
        a, b = blk._nets.get("a"), blk._nets.get("b")
        for sig, rail in ((a, b), (b, a)):
            if sig in digital and rail in rails:
                del circuit.blocks[name]
                circuit.add(Pull(name, y=sig, rail=rail, level="L" if rail == "GND" else "H",
                                 r=blk.r))
                done.append(name)
                break
    return done


def adapt_logic_inputs(circuit):
    """Make a Schmitt input a logic input where its net is otherwise all logic.

    The engine keeps analog and digital nets apart. A Schmitt-trigger part (``GATES``) watches
    an analog voltage, but on a board its input may be fed by another logic output; there a
    logic edge crosses both thresholds at once, so the input becomes a logic input. Returns the
    pins changed, as ``block.pin``. Call after every block is added.
    """
    domains: dict[str, set] = {}
    for blk in circuit.blocks.values():
        for pname, pin in blk.pins().items():
            net = blk._nets.get(pname)
            if net:
                domains.setdefault(net, set()).add((blk.name, pname, pin.domain))
    changed = []
    for name, blk in list(circuit.blocks.items()):
        gates = getattr(blk, "GATES", None)
        if not gates:
            continue
        logic = []
        for a in gates:
            net = blk._nets.get(a)
            others = {d for b, p, d in domains.get(net, ()) if (b, p) != (name, a)}
            if net and "digital" in others and not others - {"digital"}:
                logic.append(a)
        if logic:
            kw = {k: v for k, v in blk._params.items()}
            nets = {p: n for p, n in blk._nets.items() if n}
            del circuit.blocks[name]
            cls = getattr(blk, "schmitt_class", type(blk))
            prior = tuple(getattr(blk, "logic_inputs", ()))
            circuit.add(cls(name, logic_inputs=prior + tuple(a for a in logic if a not in prior),
                            **nets, **kw))
            changed += [f"{name}.{a}" for a in logic]
    return changed


def tie_rail_inputs(circuit, rails=("+5V", "+3V3", "VCC", "GND")):
    """Strap digital inputs that sit on a supply rail net to a constant level (``Tie``).

    A schematic may wire a logic input, such as a driver enable, straight to +5V or GND, but the
    engine keeps analog and digital nets apart. Each such input moves to a digital net
    ``<rail>~tie`` driven by one ``Tie`` block per rail (level 0 for GND, else 1). Returns the
    pins moved, as ``block.pin`` names. Call after every block (fixtures too) is added.
    """
    from quirket.blocks import Tie

    moved, ties = [], {}
    for blk in list(circuit.blocks.values()):
        if isinstance(blk, Tie):
            continue
        for pname, pin in blk.pins().items():
            net = blk._nets.get(pname)
            if net not in rails or pin.domain != "digital":
                continue
            tnet = f"{net}~tie"
            if net not in ties:
                ties[net] = circuit.add(Tie(f"TIE_{net}", y=tnet, rail=net,
                                            level=0 if net == "GND" else 1))
            blk._nets[pname] = tnet
            moved.append(f"{blk.name}.{pname}")
    return moved


def pin_io(blk, pname) -> dict:
    """Per-pin analog figures a block gives for one pin (``Block.pin_io(pname)``: any of
    ``r_oh``, ``r_ol``, ``t_out``, ``v_ih``, ``v_il``, ``out_rail``, ``out_gnd``), over its
    block-wide ones. An FPGA's pins each have their bank's I/O standard and supply."""
    fn = getattr(blk, "pin_io", None)
    return dict(fn(pname) or {}) if callable(fn) else {}


def bridge_analog_outputs(circuit, rails=()):
    """Drive analog loads from logic outputs through a :class:`~quirket.blocks.LogicOutput`.

    Where a net holds logic outputs and analog parts other than pull resistors to a rail
    (a transistor base resistor, a MOSFET level shifter, a filter), each output moves to its
    own digital net ``<net>~<block>.<pin>`` and a ``LogicOutput`` drives the analog net from it
    with the block's output resistances (``r_oh``, ``r_ol``, ``t_out``) between its
    ``out_rail`` and ``out_gnd`` pins; an ``open_drain`` pin only pulls low. The net's level
    is read back onto the moved net, so a pin that is both output and input (I2C SDA) sees
    the bus. Returns the pins moved, as ``block.pin``. Call before
    :func:`bridge_analog_inputs` (which then reads the net for the remaining inputs) and
    :func:`bridge_pull_resistors`.
    """
    from quirket.blocks import LogicInput, LogicOutput, Pull, Tie

    rails = set(rails) | {"GND"}
    pins: dict[str, list] = {}
    for blk in circuit.blocks.values():
        for pname, pin in blk.pins().items():
            net = blk._nets.get(pname)
            if net:
                pins.setdefault(net, []).append((blk, pname, pin))

    def is_pull(blk, pname):
        if not isinstance(blk, Resistor):
            return False
        other = blk._nets.get("b" if pname == "a" else "a")
        return other in rails

    def attr(blk, name, default):
        v = getattr(blk, name, default)
        return getattr(v, "value", v)

    moved = []
    for net, on in pins.items():
        if net in ("GND", "0", "gnd"):
            continue
        outputs = [p for p in on if p[2].domain == "digital" and p[2].out]
        loads = [p for p in on if p[2].domain != "digital" and not is_pull(p[0], p[1])]
        if not outputs or not loads:
            continue
        if any(isinstance(b, (Tie, Pull, LogicInput, LogicOutput)) for b, _, _ in outputs):
            continue
        for blk, pname, pin in outputs:
            od = bool(getattr(pin, "open_drain", False))
            pins_b = blk.pins()
            own = pin_io(blk, pname)
            lo = blk._nets.get(own.get("out_gnd") or attr(blk, "out_gnd", "GND")) or "GND"
            hi = blk._nets.get(own.get("out_rail") or attr(blk, "out_rail", "VCC"))
            if hi is None and not od:
                raise ValueError(
                    f"{blk.name}.{pname}: a logic output on analog net {net!r} needs its "
                    f"supply pin; give {type(blk).__name__} out_rail (a pin name) "
                    f"(pins: {', '.join(pins_b)})")
            dnet = f"{net}~{blk.name}.{pname}"
            kw = {k: attr(blk, k, None) for k in ("r_oh", "r_ol", "t_out", "v_ih", "v_il")}
            kw = {k: float(v) for k, v in kw.items() if v is not None}
            kw.update({k: float(own[k]) for k in ("r_oh", "r_ol", "t_out", "v_ih", "v_il")
                       if own.get(k) is not None})
            circuit.add(LogicOutput(f"OUT_{blk.name}_{pname}", y=dnet, a=net, hi=hi or lo,
                                    lo=lo, open_drain=od, **kw))
            blk._nets[pname] = dnet
            moved.append(f"{blk.name}.{pname}")
    return moved


def bridge_analog_inputs(circuit):
    """Read logic inputs on analog nets through a :class:`~quirket.blocks.LogicInput`.

    A schematic may strap a logic input (a preset, an enable) to a net that is a supply only
    after a filter or a jumper, so not a rail :func:`tie_rail_inputs` knows. Where a net has
    analog pins, digital inputs and no digital output, each such net gets one ``LogicInput``
    that watches its voltage, and the inputs move to its digital net ``<net>~in``. Where the
    input blocks give thresholds (``v_ih`` / ``v_il``), the highest ``v_ih`` and lowest ``v_il``
    apply, so a level is read only once every input on the net would read it; else TTL levels. Returns the
    pins moved, as ``block.pin``. Call after :func:`tie_rail_inputs` and every block is added.
    """
    from quirket.blocks import LogicInput, Tie

    pins: dict[str, list] = {}
    for blk in circuit.blocks.values():
        for pname, pin in blk.pins().items():
            net = blk._nets.get(pname)
            if net:
                pins.setdefault(net, []).append((blk, pname, pin))
    moved = []
    for net, on in pins.items():
        if net in ("GND", "0", "gnd"):
            continue
        analog = [p for p in on if p[2].domain != "digital"]
        inputs = [p for p in on if p[2].domain == "digital" and not p[2].out]
        outputs = [p for p in on if p[2].domain == "digital" and p[2].out]
        if not analog or not inputs or outputs or any(isinstance(b, Tie) for b, _, _ in on):
            continue
        dnet = f"{net}~in"
        th = {}
        for k, pick in (("v_ih", max), ("v_il", min)):
            vals = [getattr(v, "value", v) for v in (pin_io(blk, pn).get(k, getattr(blk, k, None))
                                                    for blk, pn, _ in inputs)]
            vals = [float(v) for v in vals if isinstance(v, (int, float))]
            if vals:
                th[k] = pick(vals)
        if th.get("v_ih", 2.0) <= th.get("v_il", 0.8):
            th = {}
        circuit.add(LogicInput(f"IN_{net}", a=net, y=dnet, **th))
        for blk, pname, _ in inputs:
            blk._nets[pname] = dnet
            moved.append(f"{blk.name}.{pname}")
    return moved
