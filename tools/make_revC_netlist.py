"""Write a RECONSTRUCTED KiCad netlist of rs422_uart rev C from the design facts we have.

The real rev C KiCad files were not reachable from this project, so this script builds the
board from the scope doc facts (ATmega2560, AM26C31/AM26C32 at 5 V, 120 ohm termination and
1 k idle bias on every RX pair, 8 channels) plus assumptions listed in
vault/Milestones/M2-board/Decisions/Import - rev C netlist.md. Replace the output with KiCad's
own export (File > Export > Netlist, KiCad format) when the real files are available.

Usage: python tools/make_revC_netlist.py [out.net]
"""

from __future__ import annotations

import sys
from pathlib import Path

DEFAULT_OUT = Path(__file__).resolve().parent.parent / "boards" / "rs422_uart_revC" / \
    "rs422_uart_revC_RECONSTRUCTED.net"

# channel -> (MCU TX pin, MCU RX pin, driver package, driver channel, receiver package, channel)
MCU_TX = ["3", "46", "13", "64", "89", "88", "87", "86"]  # TXD0 TXD1 TXD2 TXD3 PK0..PK3
MCU_RX = ["2", "45", "12", "63", "85", "84", "83", "82"]  # RXD0 RXD1 RXD2 RXD3 PK4..PK7
DRV_PINS = {1: ("1", "2", "3"), 2: ("7", "6", "5"), 3: ("9", "10", "11"), 4: ("15", "14", "13")}
RCV_PINS = {1: ("2", "1", "3"), 2: ("6", "7", "5"), 3: ("10", "9", "11"), 4: ("14", "15", "13")}


def q(s):
    return '"' + str(s) + '"'


def main(out=DEFAULT_OUT):
    comps = []  # (ref, value, footprint, lib, part)
    nets: dict[str, list[tuple[str, str]]] = {}

    def comp(ref, value, fp, lib, part):
        comps.append((ref, value, fp, lib, part))

    def conn(net, ref, pin):
        nets.setdefault(net, []).append((ref, pin))

    comp("U1", "ATmega2560-16AU", "Package_QFP:TQFP-100_14x14mm_P0.5mm",
         "MCU_Microchip_ATmega", "ATmega2560-16A")
    for p in ("10", "31", "61", "80", "100"):
        conn("+5V", "U1", p)
    for p in ("11", "32", "62", "81", "99"):
        conn("GND", "U1", p)
    comp("Y1", "16MHz", "Crystal:Crystal_HC49-U_Vertical", "Device", "Crystal")
    comp("C1", "22p", "Capacitor_SMD:C_0603_1608Metric", "Device", "C")
    comp("C2", "22p", "Capacitor_SMD:C_0603_1608Metric", "Device", "C")
    conn("XTAL1", "U1", "34"), conn("XTAL1", "Y1", "1"), conn("XTAL1", "C1", "1")
    conn("XTAL2", "U1", "33"), conn("XTAL2", "Y1", "2"), conn("XTAL2", "C2", "1")
    conn("GND", "C1", "2"), conn("GND", "C2", "2")
    comp("R1", "10k", "Resistor_SMD:R_0603_1608Metric", "Device", "R")
    conn("RESET", "U1", "30"), conn("RESET", "R1", "1"), conn("+5V", "R1", "2")
    # decoupling: one 100 nF per MCU VCC pin and per interface IC, one 10 uF bulk
    k = 3
    for _ in range(8):
        comp(f"C{k}", "100n", "Capacitor_SMD:C_0603_1608Metric", "Device", "C")
        conn("+5V", f"C{k}", "1"), conn("GND", f"C{k}", "2")
        k += 1
    comp(f"C{k}", "10u", "Capacitor_SMD:C_1206_3216Metric", "Device", "C")
    conn("+5V", f"C{k}", "1"), conn("GND", f"C{k}", "2")
    comp("J9", "Power_5V", "Connector:Conn_01x02", "Connector", "Conn_01x02")
    conn("+5V", "J9", "1"), conn("GND", "J9", "2")
    for ref, part in (("U2", "AM26C31"), ("U3", "AM26C31"), ("U4", "AM26C32"),
                      ("U5", "AM26C32")):
        comp(ref, part + "IDR", "Package_SO:SOIC-16_3.9x9.9mm_P1.27mm", "Interface_UART",
             part + "xD")
        conn("+5V", ref, "16"), conn("GND", ref, "8")
        conn("+5V", ref, "4"), conn("GND", ref, "12")  # enables active
    for ch in range(1, 9):
        drv = "U2" if ch <= 4 else "U3"
        rcv = "U4" if ch <= 4 else "U5"
        sub = (ch - 1) % 4 + 1
        a, y, z = DRV_PINS[sub]
        ra, rb, ry = RCV_PINS[sub]
        conn(f"TX{ch}_TTL", "U1", MCU_TX[ch - 1]), conn(f"TX{ch}_TTL", drv, a)
        conn(f"TX{ch}_A", drv, y), conn(f"TX{ch}_B", drv, z)
        conn(f"RX{ch}_TTL", "U1", MCU_RX[ch - 1]), conn(f"RX{ch}_TTL", rcv, ry)
        conn(f"RX{ch}_A", rcv, ra), conn(f"RX{ch}_B", rcv, rb)
        comp(f"J{ch}", f"CH{ch}", "Connector:Conn_01x05", "Connector", "Conn_01x05")
        for pin, net in (("1", f"TX{ch}_A"), ("2", f"TX{ch}_B"), ("3", f"RX{ch}_A"),
                         ("4", f"RX{ch}_B"), ("5", "GND")):
            conn(net, f"J{ch}", pin)
        for ref, val, n1, n2 in ((f"R{10 + ch}", "120", f"RX{ch}_A", f"RX{ch}_B"),
                                 (f"R{20 + ch}", "1k", "+5V", f"RX{ch}_A"),
                                 (f"R{30 + ch}", "1k", f"RX{ch}_B", "GND")):
            comp(ref, val, "Resistor_SMD:R_0603_1608Metric", "Device", "R")
            conn(n1, ref, "1"), conn(n2, ref, "2")
    lines = ['(export (version "E")',
             ('  (design (source "rs422_uart_revC RECONSTRUCTED by tools/make_revC_netlist.py; '
              'not the real board files")'),
             '    (tool "quirket tools/make_revC_netlist.py"))', "  (components"]
    for ref, value, fp, lib, part in comps:
        lines.append(f"    (comp (ref {q(ref)}) (value {q(value)}) (footprint {q(fp)}) "
                     f"(libsource (lib {q(lib)}) (part {q(part)}) (description \"\")))")
    lines += ["  )", "  (nets"]
    for code, (name, nodes) in enumerate(sorted(nets.items()), start=1):
        nd = " ".join(f"(node (ref {q(r)}) (pin {q(p)}))" for r, p in nodes)
        lines.append(f"    (net (code {q(code)}) (name {q(name)}) {nd})")
    lines += ["  )", ")"]
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text("\n".join(lines) + "\n")
    print(f"wrote {out}: {len(comps)} components, {len(nets)} nets")


if __name__ == "__main__":
    main(*sys.argv[1:2])
