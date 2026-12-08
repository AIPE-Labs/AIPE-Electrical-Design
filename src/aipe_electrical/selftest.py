"""Self-test of an installed package: a few analytical results against stored values (standard library only).

``aipe-electrical self-test`` needs no repository file, no network and no ngspice. It recomputes
known results of both topology units and compares them with the values stored here; with aipe-core
installed (extra ``core``) it also builds the Component Stress documents and checks them with
AIPE-Core's validator. It reports, without failing, which optional parts are installed and whether
an ngspice executable is found.

A pass shows that the package is installed and its analytical models compute what they computed
when the release was made. It does not show that ngspice is installed or that an executed circuit
simulation agrees with the models: that is what the cross-check commands are for.
"""

from __future__ import annotations

import importlib.util
import math
import platform
from typing import Any

from aipe_electrical import __version__

__all__ = ["DOES_NOT_SHOW", "SHOWS", "run_self_test"]

RELATIVE_TOLERANCE = 1e-9

# The AIPE 10 kW dual active bridge: 800 V to 400 V, N_p/N_s = 2, 100 kHz, 35 uH, single phase shift.
DAB_10KW = {"v1": 800.0, "v2": 400.0, "turns_ratio_np_ns": 2.0, "f_sw": 100e3, "l_series_total": 35e-6}
DAB_10KW_EXPECTED = {
    "phase_shift_deg": 22.5,
    "power_W": 10e3,
    "max_power_W": 160e3 / 7,
    "series_current_rms_A": 100 / 7 * math.sqrt(11 / 12),  # flat for 7/8 of the half period, a ramp for 1/8
    "series_current_peak_A": 100 / 7,
}

# The 100 kW three-phase two-level inverter: 800 V DC link, 400 V, 50 Hz, 201 pulses, pf 0.9 lagging, 250 uH.
INVERTER_100KW = {
    "v_dc": 800.0,
    "v_ll_rms": 400.0,
    "f_out": 50.0,
    "pulses": 201,
    "power": 100e3,
    "power_factor": 0.9,
    "l_phase": 250e-6,
}
INVERTER_100KW_EXPECTED = {
    "modulation_index": 0.8368683651742603,
    "phase_current_rms_A": 160.5501427113816,
    "switch_current_rms_A": 113.5260946316853,
    "switch_current_avg_A": 41.66647066445527,
    "dc_link_capacitor_current_rms_A": 92.96946797040418,
}

SHOWS = (
    "The package is installed and importable, and its analytical models of the dual active bridge "
    "(single phase shift, 10 kW point) and of the three-phase two-level inverter (sine-triangle PWM, "
    "100 kW point) reproduce the values stored with this release. With aipe-core installed: the "
    "Component Stress documents of both points pass AIPE-Core's validator."
)
DOES_NOT_SHOW = (
    "That ngspice is installed, that a circuit simulation runs, or that simulated and analytical "
    "results agree. Check that with: aipe-electrical ngspice doctor; aipe-electrical dab-sim crosscheck "
    "--out DIR; aipe-electrical inverter-sim crosscheck --point 100kw --out DIR (they need the sim extra "
    "and ngspice). It is not a validation of the models against a measurement."
)


def _compare(name: str, computed: dict[str, float], expected: dict[str, float]) -> dict[str, Any]:
    quantities = []
    for key, reference in expected.items():
        value = computed[key]
        ok = math.isfinite(value) and abs(value - reference) <= RELATIVE_TOLERANCE * abs(reference)
        quantities.append({"quantity": key, "computed": value, "stored": reference, "passed": ok})
    return {"check": name, "passed": all(q["passed"] for q in quantities), "quantities": quantities}


def _dab() -> dict[str, Any]:
    from aipe_electrical.topologies.dab import sps

    phi = sps.phase_shift_for_power(**DAB_10KW, p=10e3)
    op = sps.SpsOperatingPoint(**DAB_10KW, phi_rad=phi)
    computed = {
        "phase_shift_deg": math.degrees(phi),
        "power_W": sps.power(op),
        "max_power_W": sps.max_power(**DAB_10KW),
        "series_current_rms_A": sps.current_rms(op),
        "series_current_peak_A": sps.current_peak(op),
    }
    return _compare("dab-sps-10kw", computed, DAB_10KW_EXPECTED)


def _inverter() -> dict[str, Any]:
    from aipe_electrical.topologies.three_phase_inverter import spwm

    op = spwm.SpwmOperatingPoint.from_power_factor(**INVERTER_100KW)
    model = spwm.analyse(op)["switched_model"]
    computed = {
        "modulation_index": op.modulation_index,
        "phase_current_rms_A": model["phase_current_rms"]["value"],
        "switch_current_rms_A": model["high_side_switch"]["current_rms"]["value"],
        "switch_current_avg_A": model["high_side_switch"]["current_avg"]["value"],
        "dc_link_capacitor_current_rms_A": model["dc_link_capacitor_current_rms"]["value"],
    }
    return _compare("inverter-spwm-100kw", computed, INVERTER_100KW_EXPECTED)


def _component_stress() -> dict[str, Any]:
    """Both Component Stress documents through AIPE-Core's validator; skipped (not failed) without aipe-core."""
    if importlib.util.find_spec("aipe_core") is None or importlib.util.find_spec("jsonschema") is None:
        return {
            "check": "component-stress",
            "passed": True,
            "skipped": True,
            "reason": 'aipe-core is not installed (pip install "aipe-electrical[core]")',
        }
    import aipe_core

    from aipe_electrical.topologies.dab import sps
    from aipe_electrical.topologies.dab import stress as dab_stress
    from aipe_electrical.topologies.three_phase_inverter import spwm
    from aipe_electrical.topologies.three_phase_inverter import stress as inverter_stress

    dab = dab_stress.analytical_stress(
        sps.SpsOperatingPoint(**DAB_10KW, phi_rad=sps.phase_shift_for_power(**DAB_10KW, p=10e3))
    )
    inverter = inverter_stress.analytical_stress(spwm.SpwmOperatingPoint.from_power_factor(**INVERTER_100KW))
    documents = []
    for name, document, slots in (("dab-10kw", dab, 12), ("inverter-100kw", inverter, 10)):
        errors = aipe_core.validate(document.to_dict())
        count = len(document.switch_slots) + len(document.magnetic_slots) + len(document.capacitor_slots)
        documents.append(
            {"document": name, "validator_errors": len(errors), "slots": count, "passed": not errors and count == slots}
        )
    return {
        "check": "component-stress",
        "passed": all(d["passed"] for d in documents),
        "skipped": False,
        "aipe_core_version": getattr(aipe_core, "__version__", None),
        "documents": documents,
    }


def _environment() -> dict[str, Any]:
    """What is installed around the package. Informative only: nothing here makes the self-test fail."""
    extras = {
        "sim": all(importlib.util.find_spec(m) is not None for m in ("numpy", "h5py", "yaml")),
        "plot": importlib.util.find_spec("matplotlib") is not None,
        "core": all(importlib.util.find_spec(m) is not None for m in ("aipe_core", "jsonschema")),
    }
    ngspice: dict[str, Any] = {"found": False}
    try:
        from aipe_electrical.ngspice.locate import locate_ngspice

        info = locate_ngspice()
        if info is not None:
            ngspice = {"found": True, "path": str(info.path), "version": info.version}
    except Exception as exc:  # the report must not fail because of the solver search
        ngspice = {"found": False, "error": f"{type(exc).__name__}: {exc}"}
    if not ngspice["found"]:
        ngspice["note"] = "needed only for dab-sim run/crosscheck, dab-control verify and inverter-sim run/crosscheck"
    return {"python": platform.python_version(), "platform": platform.platform(), "extras": extras, "ngspice": ngspice}


def run_self_test() -> dict[str, Any]:
    """Run the checks and return the report; ``passed`` is true only if every executed check passed."""
    checks = []
    for check in (_dab, _inverter, _component_stress):
        try:
            checks.append(check())
        except Exception as exc:  # a crash is a failed check, reported like one
            checks.append(
                {"check": check.__name__.strip("_"), "passed": False, "error": f"{type(exc).__name__}: {exc}"}
            )
    return {
        "self_test": "aipe-electrical",
        "version": __version__,
        "passed": all(c["passed"] for c in checks),
        "checks": checks,
        "environment": _environment(),
        "a_pass_shows": SHOWS,
        "a_pass_does_not_show": DOES_NOT_SHOW,
    }
