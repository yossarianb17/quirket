from quirket.boards.rs422_revc import DEFAULT_NETLIST, make_board
from quirket.io.kicad import parse_sexpr, parse_value, read_netlist
from quirket.parts.microchip import ubrr_for


def test_parse_value():
    assert parse_value("4k7") == 4700.0
    assert abs(parse_value("100n") - 1e-7) < 1e-20
    assert parse_value("0R1") == 0.1
    assert parse_value("16MHz") == 16e6


def test_sexpr():
    assert parse_sexpr('(a (b "x y") c)') == ["a", ["b", "x y"], "c"]


def test_reconstructed_netlist_reads():
    nl = read_netlist(DEFAULT_NETLIST)
    assert len(nl.components) == 51
    assert nl.components["R11"].pins == {"1": "RX1_A", "2": "RX1_B"}


def test_ubrr_table_values():
    # datasheet UBRR examples at 16 MHz, 115.2k: U2X=0 -> 8, U2X=1 -> 16
    assert ubrr_for(115_200, 16e6, False) == 8
    assert ubrr_for(115_200, 16e6, True) == 16


def test_board_channels_both_ways():
    board, rows, _ = make_board(n_bytes=1)
    assert all(r.blocks or r.flag for r in rows)
    res = board.run(140e-6)
    mcu = res.block("U1")
    for ch, u in enumerate(mcu.channels(), start=1):
        assert bytes(u.received) == board.data[ch]
        assert bytes(res.block(f"F{ch}RX").received) == board.data[ch]
