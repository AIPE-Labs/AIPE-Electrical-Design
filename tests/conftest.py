"""Test collection: the simulation and control tests need the ``sim`` extra, the Component Stress tests ``core``.

Without numpy they are not collected (and pytest says so in its header), so that the analytical
models can be tested on a standard-library-only installation; CI does exactly that in its ``core``
job and runs everything, with ngspice and zero skips allowed, in its ``full`` job.
"""

from __future__ import annotations

import importlib.util

SIM_TEST_MODULES = [
    "test_control_controllers.py",
    "test_control_modulator.py",
    "test_control_ngspice.py",
    "test_control_plant.py",
    "test_control_simulate.py",
    "test_dab_crosscheck.py",
    "test_dab_level2_ngspice.py",
    "test_dab_ngspice.py",
    "test_dataset.py",
    "test_gating.py",
    "test_inverter_circuit.py",
    "test_metrics.py",
    "test_rawfile.py",
    "test_sim_cli.py",
    "test_steady_state.py",
]

# Component Stress tests need aipe-core (extra ``core``); those on simulated data need the ``sim`` extra too.
CORE_TEST_MODULES = ["test_dab_stress.py", "test_inverter_stress.py", "test_stress_generic.py"]
CORE_AND_SIM_TEST_MODULES = ["test_dab_stress_ngspice.py", "test_inverter_ngspice.py", "test_stress_reduction.py"]

HAVE_SIM_EXTRA = all(importlib.util.find_spec(name) is not None for name in ("numpy", "h5py", "yaml"))
HAVE_CORE_EXTRA = all(importlib.util.find_spec(name) is not None for name in ("aipe_core", "jsonschema"))

collect_ignore = (
    ([] if HAVE_SIM_EXTRA else list(SIM_TEST_MODULES))
    + ([] if HAVE_CORE_EXTRA else list(CORE_TEST_MODULES))
    + ([] if HAVE_SIM_EXTRA and HAVE_CORE_EXTRA else list(CORE_AND_SIM_TEST_MODULES))
)


def pytest_report_header(config):
    parts = [
        f"{name} extra {'installed' if have else 'NOT installed'}"
        for name, have in (("sim", HAVE_SIM_EXTRA), ("core", HAVE_CORE_EXTRA))
    ]
    return f"aipe-electrical: {', '.join(parts)}; {len(collect_ignore)} test modules not collected"
