"""Quirket: a pin-level circuit simulator.

Pin API v0.1: vault/Milestones/M0-setup/Baselines/Pin API sketch.md
"""

import os

# The engine solves many small systems; multithreaded BLAS on small matrices oversubscribes the
# CPU and slowed board runs ~1000x when other processes were busy (vault lesson). Respect any
# setting the user made; this only works if quirket is imported before numpy.
for _var in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_var, "1")

from quirket.core.block import RF, Analog, Block, Bus, Digital, Param
from quirket.core.circuit import Circuit
from quirket.core.waveform import DigitalTrace, Eye, Result, Waveform

__version__ = "0.1.0.dev0"

__all__ = ["RF", "Analog", "Block", "Bus", "Circuit", "Digital", "DigitalTrace", "Eye", "Param", "Result",
           "Waveform", "__version__"]
