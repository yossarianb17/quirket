"""Communication figures of merit through a board (M6 stage E1): bit patterns, BPSK / QPSK
modems with root-raised-cosine shaping, complex-baseband channels from RF networks, noise from
noise figure, and BER versus Eb/N0 by Monte Carlo and by a semi-analytic method; receive chains at absolute
levels with nonlinear stages and interferers (stage C1, :mod:`quirket.comms.chain`); LO phase
noise and tracking receivers (stage E2, :mod:`quirket.comms.sync`).

Decision: vault/Milestones/M6-rf/Decisions/RF - comms.md.
"""

from quirket.comms.ber import Link, LinkResult, ber_theory, q_func
from quirket.comms.chain import ChainLink, Interferer, NoiseSource
from quirket.comms.channel import Channel, network_channel, switched
from quirket.comms.modem import Modem, bits, prbs, rrc
from quirket.comms.noise import K_B, T0, available_gain_db, cascade, n0_from_nf, passive_nf_db
from quirket.comms.sweep import Band, band_carriers, ber_table, format_table, ideal_ebn0
from quirket.comms.sync import Loop, LoopReceiver, PhaseNoise, ber_gaussian_phase

__all__ = [
    "K_B",
    "T0",
    "Band",
    "ChainLink",
    "Channel",
    "Interferer",
    "Link",
    "LinkResult",
    "Loop",
    "LoopReceiver",
    "Modem",
    "NoiseSource",
    "PhaseNoise",
    "available_gain_db",
    "band_carriers",
    "ber_gaussian_phase",
    "ber_table",
    "ber_theory",
    "bits",
    "cascade",
    "format_table",
    "ideal_ebn0",
    "n0_from_nf",
    "network_channel",
    "passive_nf_db",
    "prbs",
    "q_func",
    "rrc",
    "switched",
]
