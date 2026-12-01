from quirket.boards.rs422 import make_channel
from quirket.digital import bit_errors


def test_channel_decodes_bytes():
    c = make_channel(10.0, 1_000_000, data=b"Hi!")
    r = c.run(40e-6)
    tx, rx = r.block("TX"), r.block("RX")
    assert bytes(rx.received) == b"Hi!"
    assert rx.framing_errors == 0
    assert bit_errors(tx.data, bytes(rx.received)) == (0, 24)
    assert r.stats["late_events"] == 0
    eye = r.eye(r.v("RXA") - r.v("RXB"), 1e-6, bits=tx.bits)
    assert eye.height > 5.0


def test_open_cable_idles_receiver_high():
    c = make_channel(10.0, 115_200, data=b"\x55", cable_connected=False)
    r = c.run(150e-6)
    assert [lv for _, lv in r.d("RXD").events] == [1]
    assert (r.v("RXA") - r.v("RXB")).min >= 0.2


def test_lossy_cable_runs_and_decodes():
    c = make_channel(100.0, 1_000_000, data=b"\xa5", cable_model="lossy")
    r = c.run(15e-6)
    assert bytes(r.block("RX").received) == b"\xa5"
