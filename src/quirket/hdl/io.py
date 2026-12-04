"""I/O bank standards: what an FPGA or CPLD pin's logic level means in volts.

An output's analog drive is the pin's output resistance to its bank supply (``r_oh``) or to
ground (``r_ol``) with a transition time (``t_out``); an input is read high above ``v_ih`` and
low below ``v_il``. These become the :class:`~quirket.blocks.LogicOutput` and
:class:`~quirket.blocks.LogicInput` bridges where a pin meets analog parts
(``quirket.library.bridge_analog_outputs`` / ``bridge_analog_inputs``); between logic parts
nothing analog is solved.

Thresholds and output levels: AMD DS181 (v1.27, 2022-02-10) Table 8, SelectIO DC input and
output levels, which follow the JEDEC LVCMOS standards. The output resistance is the table's
VOL max (VCCO - VOH min) at the drive current, so a bound: a real pin is stronger. Slew times
are assumed (no datasheet number for the edge into an arbitrary load): ``"fast"`` 1 ns,
``"slow"`` 3 ns. A standard not in the table is given with its own numbers
(``{"v_ih": ..., "v_il": ..., "r_oh": ..., "r_ol": ..., "t_out": ...}``).
"""

from __future__ import annotations

# name: (VCCO, VIH min, VIL max, VOL max at the drive current, default drive A, drives A)
STANDARDS = {
    "LVCMOS33": (3.3, 2.0, 0.8, 0.40, 12e-3, (4e-3, 8e-3, 12e-3, 16e-3)),
    "LVCMOS25": (2.5, 1.7, 0.7, 0.40, 12e-3, (4e-3, 8e-3, 12e-3, 16e-3)),
    "LVCMOS18": (1.8, 0.65 * 1.8, 0.35 * 1.8, 0.45, 12e-3, (4e-3, 8e-3, 12e-3, 16e-3, 24e-3)),
    "LVCMOS15": (1.5, 0.65 * 1.5, 0.35 * 1.5, 0.25 * 1.5, 12e-3, (4e-3, 8e-3, 12e-3, 16e-3)),
    "LVCMOS12": (1.2, 0.65 * 1.2, 0.35 * 1.2, 0.40, 8e-3, (4e-3, 8e-3, 12e-3)),
}
SLEW = {"fast": 1e-9, "slow": 3e-9}  # assumed, see the module text
SOURCE = "AMD DS181 v1.27 Table 8 (thresholds, VOL/VOH at drive); slew assumed"


def _amps(drive) -> float:
    if isinstance(drive, str):
        d = drive.strip().lower().removesuffix("ma")
        return float(d) * 1e-3
    d = float(drive)
    return d * 1e-3 if d >= 1 else d  # 12 means 12 mA


def pin_drive(standard="LVCMOS33", drive=None, slew="fast", **own) -> dict:
    """Analog figures of one pin: ``{"v_ih", "v_il", "r_oh", "r_ol", "t_out"}``. ``drive`` in
    mA (``12`` or ``"12mA"``) or A; ``own`` numbers override the table's."""
    out: dict = {}
    std = str(standard).upper() if standard else ""
    if std:
        if std not in STANDARDS:
            raise ValueError(f"I/O standard {standard!r} is not in the table "
                             f"({', '.join(STANDARDS)}); give v_ih, v_il, r_oh, r_ol, t_out")
        _vcco, vih, vil, vol, dflt, drives = STANDARDS[std]
        i = _amps(drive) if drive is not None else dflt
        if not any(abs(i - d) < 1e-6 for d in drives):
            raise ValueError(f"{std} drives {', '.join(f'{d * 1e3:g}' for d in drives)} mA, "
                             f"not {i * 1e3:g} mA")
        r = vol / i
        out = {"v_ih": vih, "v_il": vil, "r_oh": r, "r_ol": r}
    if slew is not None:
        if slew not in SLEW:
            raise ValueError(f"slew {slew!r}: 'fast' or 'slow' (or give t_out)")
        out["t_out"] = SLEW[slew]
    out.update({k: float(v) for k, v in own.items()
                if k in ("v_ih", "v_il", "r_oh", "r_ol", "t_out")})
    bad = set(own) - {"v_ih", "v_il", "r_oh", "r_ol", "t_out", "vcco"}
    if bad:
        raise ValueError(f"unknown I/O setting {min(bad)!r}")
    return out
