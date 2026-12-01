"""Topology-independent discrete control: compensators and z-domain loop analysis.

``controllers``  discrete PI and 2P2Z (DF22) compensators with saturation and anti-windup, design
                 rules from a crossover/phase-margin target and loop analysis (crossover frequency,
                 phase and gain margins) including computation and measurement delays.
``ztf``          rational transfer functions in z.

Plants and modulators belong to their topology (:mod:`aipe_electrical.topologies`). Needs numpy
(the ``sim`` extra).
"""

from aipe_electrical.control.controllers import (  # noqa: F401
    Df22Compensator,
    DiscretePI,
    design_2p2z,
    design_pi_for_static_plant,
    stability_margins,
)
from aipe_electrical.control.ztf import ZTransfer  # noqa: F401
