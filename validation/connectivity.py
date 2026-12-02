"""Quirket's PCB copper connectivity against the design's KiCad netlist.

Usage: python validation/connectivity.py BOARD.kicad_pcb NETLIST.net [...pairs]

Reference: the netlist KiCad exported from the schematic (its DRC holds the copper to it).
Pass: every net's pads are one copper piece in Quirket's graph and every pad carries its
netlist net in the PCB file (exact). Pins with no pad (mechanical or unplaced parts) are listed.
"""

import sys

from quirket.io.kicad import read_netlist
from quirket.io.kicad_pcb import read_pcb
from quirket.layout import check_connectivity


def main(args) -> int:
    ok = True
    for pcb, net in zip(args[::2], args[1::2], strict=True):
        r = check_connectivity(read_pcb(pcb), read_netlist(net))
        good = not r["split"] and not r["wrong_net"]
        ok &= good
        print(f"{'PASS' if good else 'FAIL'} {pcb}: {r['checked']} nets with 2+ pads; "
              f"split {r['split'] or 'none'}; pads on another net {r['wrong_net'] or 'none'}; "
              f"pins with no pad {len(r['no_pad'])}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
