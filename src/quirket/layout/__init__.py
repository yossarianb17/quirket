"""Layout-aware simulation (M5): PCB copper as circuit elements between pins.

Stage A: `build_graphs` turns the copper of each net into a graph of pads, vias, junctions and
zone islands joined by track segments, with routed lengths and pad-to-pad paths.
"""

from quirket.layout.graph import (
    NetGraph,
    Node,
    Segment,
    build_graph,
    build_graphs,
    check_connectivity,
)

__all__ = ["NetGraph", "Node", "Segment", "build_graph", "build_graphs", "check_connectivity"]
