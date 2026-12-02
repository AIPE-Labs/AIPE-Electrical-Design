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

Not every unit has every part: a topology without a screening sweep has no ``sweep``.

Generic parts live outside and are shared by all units:

* :mod:`aipe_electrical.ngspice` (rawfile reader, runner, :mod:`~aipe_electrical.ngspice.experiment`),
  :mod:`aipe_electrical.netlists` (ideal switch position, device models, solver lines),
* :mod:`aipe_electrical.waveforms`, :mod:`aipe_electrical.control`, :mod:`aipe_electrical.optimisation`,
* :mod:`aipe_electrical.stress` (Component Stress building, stress sets, comparison) and
  :mod:`aipe_electrical.stress_reduction` (sampled waveforms to Component Stress records),
* :mod:`aipe_electrical.crosschecks` (cross-check rows, summary, Component Stress comparison).

Adding a topology means adding one sub-package here with these parts, its commands in
:mod:`aipe_electrical.interfaces` and a cross-check test. No other unit and nothing generic has to change.

Available:

* :mod:`aipe_electrical.topologies.dab` (dual active bridge, single phase shift),
* :mod:`aipe_electrical.topologies.three_phase_inverter` (two-level, sine-triangle PWM).
"""
