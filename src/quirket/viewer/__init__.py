"""Waveform viewer linked to the board (M4): ``quirket view RESULT.qres [--pcb BOARD.kicad_pcb]``."""

from quirket.viewer.data import ViewerData
from quirket.viewer.server import serve

__all__ = ["ViewerData", "serve"]
