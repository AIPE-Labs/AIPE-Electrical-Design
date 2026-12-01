"""Generic multi-objective helpers (Pareto front and weighted ranking).

Topology-specific sweeps live with their topology (``aipe_electrical.topologies.dab.sweep``).
"""

from aipe_electrical.optimisation import pareto

__all__ = ["pareto"]
