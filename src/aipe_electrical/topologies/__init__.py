"""Topologies: one sub-package per converter topology.

A topology unit holds everything this repository knows about that topology at circuit level:

==========================  =====================================================================
``sps`` (or the scheme)     analytical model of the modulation scheme (standard library only)
``sweep``                   design-space screening built on the analytical model
``spec``, ``gating``,       typed circuit specification, gate timing and the ngspice netlist
``netlist``, ``run``        generator with its end-to-end runner
``waveform_analysis``       engineering summary of an executed run
``modulator``, ``plant``,   modulator, averaged control plant and the closed-loop control baseline
``control_baseline``
``crosscheck``              analytical against simulated results at stated tolerances
``stress``                  AIPE-Core Component Stress from the analytical model and from an executed run
==========================  =====================================================================

Generic parts live outside: :mod:`aipe_electrical.ngspice`, :mod:`aipe_electrical.waveforms`,
:mod:`aipe_electrical.control`, :mod:`aipe_electrical.optimisation`, :mod:`aipe_electrical.stress`.
Adding a topology means adding
one sub-package here with the same parts and a cross-check test; nothing generic has to change.

Available: :mod:`aipe_electrical.topologies.dab` (dual active bridge, single phase shift).
"""
