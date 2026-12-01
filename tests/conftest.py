"""Test collection: the simulation and control tests need the ``sim`` extra.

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
    "test_metrics.py",
    "test_rawfile.py",
    "test_sim_cli.py",
    "test_steady_state.py",
]

HAVE_SIM_EXTRA = all(importlib.util.find_spec(name) is not None for name in ("numpy", "h5py", "yaml"))

collect_ignore = [] if HAVE_SIM_EXTRA else list(SIM_TEST_MODULES)


def pytest_report_header(config):
    if HAVE_SIM_EXTRA:
        return "aipe-electrical: sim extra installed, all test modules collected"
    n = len(SIM_TEST_MODULES)
    return f"aipe-electrical: sim extra NOT installed, {n} simulation/control test modules not collected"
