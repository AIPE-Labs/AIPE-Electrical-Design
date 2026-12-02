"""aipe_electrical: circuit-level design of power converters for the AIPE ecosystem.

One topology is one unit under :mod:`aipe_electrical.topologies`: its analytical
model, its switching-circuit (ngspice) generator, its control plant and a
cross-check of the analytical against the simulated results.

Sub-packages
------------
- :mod:`aipe_electrical.topologies` -- one sub-package per topology. ``dab``: lossless
  single-phase-shift (SPS) analysis and design sweep, ngspice netlist generation and
  execution (ideal Level 1, behavioural Level 2), SPS modulator, cycle-averaged plant,
  closed-loop control baseline and the analytical-versus-simulated cross-check.
- :mod:`aipe_electrical.ngspice` -- locate and qualify ngspice, run netlists, read raw files.
- :mod:`aipe_electrical.waveforms` -- exact metrics of piecewise-linear waveforms
  (``piecewise``, standard library) and, for sampled solver output, the dataset
  (HDF5 + JSON), metrics and steady-state detection.
- :mod:`aipe_electrical.stress` -- Component Stress (AIPE-Core 0.2 contract) helpers shared by the
  topologies; needs the ``core`` extra (aipe-core).
- :mod:`aipe_electrical.control` -- topology-independent discrete controllers (PI, 2P2Z)
  and z-domain loop analysis.
- :mod:`aipe_electrical.analysis` -- continuous-conduction DC-DC sizing formulas and a
  first-order buck loss estimate.
- :mod:`aipe_electrical.optimisation` -- generic Pareto helpers.
- :mod:`aipe_electrical.interfaces` -- JSON in/out helpers and the ``aipe-electrical``
  command line.

The analytical models, ``analysis``, ``optimisation`` and the JSON interface use the
standard library only. Simulation, sampled-waveform analysis and control design need the
``sim`` extra (numpy, h5py, PyYAML); executing a simulation also needs ngspice.

Every quantity is in SI units unless the name carries an explicit unit suffix. Analytical
results are exact consequences of the stated idealised models; simulated results come only
from executed solver runs, and a run that failed or did not reach periodic steady state
is reported as such. None is a measured value.
"""

__version__ = "0.4.0"

__all__ = ["__version__"]
