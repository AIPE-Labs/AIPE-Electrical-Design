"""Switched analytical model against an executed ngspice run of the three-phase inverter.

:func:`crosscheck_operating_point` runs the generated netlist of one operating point and compares it,
quantity by quantity, with the switched ideal model (:mod:`.spwm`): DC and AC power, phase current
(RMS, fundamental, peak, displacement), the stress of one switch position, the alternating part of
the bridge input current that the DC-link capacitor carries. Each row has the analytical value, the
simulated value, the difference and a stated tolerance. The classical closed forms are reported
next to both, and the Component Stress of both models is compared slot by slot. Nothing is
fabricated; a run that failed or is not a periodic steady state is reported as such.

What the two models share and what they do not
----------------------------------------------
Both switch at the instants of the same modulator (the netlist's gate edges are placed on them), so
the comparison is of the power stage, not of two modulators. The netlist adds what the ideal model
leaves out: on-resistance and phase resistance, finite gate edges, and the true curved current
between switching instants where the model takes it as linear.

The reference point has only 250 uH per phase, a reactance of 0.0785 Ohm at 50 Hz. With the
modulation fixed (no current control), a voltage drop of a fraction of a volt changes the current
noticeably: 3 mOhm in series shifts the delivered power by about +1.9 %. The default netlist is
therefore nearly lossless (0.2 mOhm), which is what makes it the reference of an ideal model; a
converter with a current controller does not have this sensitivity. ``report["sensitivity_note"]``
repeats this.

Reference points (:data:`REFERENCE_POINTS`): the 100 kW point of AIPE-Core's fixture, and a 10 kW
point with ten times the inductance, so that the per-unit operating point (modulation index, relative
ripple) is the same at both ends of the power range.
"""

from __future__ import annotations

import datetime as dt
import json
import math
import time
from pathlib import Path

from aipe_electrical import __version__ as PACKAGE_VERSION
from aipe_electrical import crosschecks
from aipe_electrical.ngspice.locate import NgspiceInfo
from aipe_electrical.topologies.three_phase_inverter import spwm
from aipe_electrical.topologies.three_phase_inverter.run import run_inverter
from aipe_electrical.topologies.three_phase_inverter.spec import InverterCircuitSpec

SCHEMA = "aipe-inverter-spwm-crosscheck/0.1"

# Relative tolerances (fraction of the analytical value). The powers and fundamental quantities of an
# open-loop L-filter inverter follow the small voltage across the inductor, so they get 1 %; RMS and
# switch stresses 1 %; peaks 2 % (a single sample); the displacement angle 2 %.
DEFAULT_TOLERANCES = {
    "power_dc": 0.01,
    "power_ac": 0.01,
    "dc_link_current_avg": 0.01,
    "phase_current_rms": 0.01,
    "phase_current_fundamental_peak": 0.01,
    "phase_current_peak": 0.02,
    "displacement_angle": 0.02,
    "switch_current_rms": 0.01,
    "switch_current_avg": 0.01,
    "dc_link_capacitor_current_rms": 0.01,
}


def reference_spec(power: float = 100e3) -> InverterCircuitSpec:
    """The reference circuit at a rated power: 800 V DC link, 400 V, 50 Hz, 201 pulses, power factor 0.9 lagging,
    and a phase inductance of 250 uH at 100 kW scaled inversely with the power (same per-unit reactance)."""
    return InverterCircuitSpec(name=f"inverter-{power / 1e3:g}kw-nominal", power=power, l_phase=250e-6 * 100e3 / power)


REFERENCE_POINTS = {"100kw": 100e3, "10kw": 10e3}


def crosscheck_operating_point(
    spec: InverterCircuitSpec | None = None,
    out_dir: str | Path = "inverter-crosscheck",
    ngspice: str | NgspiceInfo | None = None,
    tolerances: dict | None = None,
) -> dict:
    """Run the switching circuit of ``spec`` and compare it with the switched analytical model.

    ``spec`` defaults to the 100 kW reference point. Returns the report (also written to
    ``crosscheck.json`` and ``crosscheck.md`` in ``out_dir``); ``all_within_tolerance`` is true only for
    a valid steady-state run with every row inside its tolerance and, when aipe-core is installed, the
    Component Stress comparison passing too. ``timing`` holds the measured run times. Requires ngspice.
    """
    spec = spec or reference_spec()
    tol = {**DEFAULT_TOLERANCES, **(tolerances or {})}
    op = spec.operating_point()
    out = Path(out_dir)
    started = time.perf_counter()
    solution = spwm.solve(op)
    analytical = spwm.analyse(op, solution)
    t_analytical = time.perf_counter() - started
    started = time.perf_counter()
    result = run_inverter(spec, out / "run", ngspice=ngspice)
    t_run = time.perf_counter() - started
    model, closed = analytical["switched_model"], analytical["closed_forms"]
    simulated: dict = {}
    if result.succeeded and result.valid:
        s = result.summary
        phase_a, high = s["phases"]["a"], s["switches"][0]
        simulated = {
            "power_dc": s["dc_link"]["power_avg"]["value"],
            "power_ac": s["ac_side"]["power_avg"]["value"],
            "dc_link_current_avg": s["dc_link"]["current_avg"]["value"],
            "phase_current_rms": phase_a["current_rms"]["value"],
            "phase_current_fundamental_peak": phase_a["current_fundamental_peak"]["value"],
            "phase_current_peak": phase_a["current_peak_abs"]["value"],
            "displacement_angle": phase_a["current_lags_source_voltage"]["value"],
            "switch_current_rms": high["current_rms"]["value"],
            "switch_current_avg": high["current_avg"]["value"],
            "dc_link_capacitor_current_rms": s["dc_link"]["bridge_current_alternating_rms"]["value"],
        }
    table = [  # (row, unit, analytical value, closed form or None, note)
        ("power_dc", "W", model["power_from_dc_link"]["value"], op.power, "drawn from the DC link"),
        ("power_ac", "W", model["power_from_dc_link"]["value"], op.power, "delivered to the three-phase source; the model is lossless"),
        ("dc_link_current_avg", "A", model["dc_link_current_avg"]["value"], op.power / op.v_dc, ""),
        ("phase_current_rms", "A", model["phase_current_rms"]["value"], analytical["fundamental"]["phase_current_rms"]["value"], "phase a; the closed form is the fundamental alone"),
        ("phase_current_fundamental_peak", "A", analytical["fundamental"]["phase_current_peak"]["value"], None, "phase a"),
        ("phase_current_peak", "A", model["phase_current_peak"]["value"], None, "phase a, with ripple"),
        ("displacement_angle", "rad", op.displacement_angle, None, "fundamental current lags the source voltage"),
        ("switch_current_rms", "A", model["high_side_switch"]["current_rms"]["value"], closed["position_current_rms"]["value"], "phase a high side, whole position"),
        ("switch_current_avg", "A", model["high_side_switch"]["current_avg"]["value"], closed["position_current_avg"]["value"], "phase a high side, signed"),
        ("dc_link_capacitor_current_rms", "A", model["dc_link_capacitor_current_rms"]["value"], closed["dc_link_capacitor_current_rms"]["value"], "alternating part of the bridge input current"),
    ]  # fmt: skip
    rows = [
        crosschecks.make_row(name, unit, value, simulated.get(name), tol[name], note, closed_form=closed_form)
        for name, unit, value, closed_form, note in table
    ]
    summary = crosschecks.summarise_rows(rows)
    report = {
        "schema": SCHEMA,
        "created_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "producer": {"id": "aipe.electrical-design.three-phase-inverter", "version": PACKAGE_VERSION},
        "analytical_model": spwm.MODEL_ID,
        "operating_point": {
            "v_dc_V": op.v_dc,
            "v_ll_rms_V": op.v_ll_rms,
            "f_out_Hz": op.f_out,
            "pulses": op.pulses,
            "f_sw_Hz": op.f_sw,
            "power_W": op.power,
            "power_factor": op.power_factor,
            "l_phase_H": op.l_phase,
            "modulation_index": op.modulation_index,
        },
        "simulation": {
            "status": result.status,
            "succeeded": result.succeeded,
            "valid": result.valid,
            "ngspice_version": result.run.get("ngspice_version"),
            "platform": result.run.get("platform"),
            "periods": spec.sim.periods,
            "max_step_fraction": spec.sim.max_step_fraction,
            "run_dir": result.run_dir,
            "spec_sha256": result.spec_sha256,
            "netlist_sha256": result.run.get("netlist_sha256"),
            "dataset_sha256": result.dataset_sha256,
            "messages": result.messages,
            "samples": (result.summary.get("numerical", {}).get("timestep", {}) or {}).get("n_points"),
            "non_idealities": {
                "r_phase_Ohm": spec.r_phase,
                "switch_r_on_Ohm": spec.switch.r_on,
                "gate_rise_fall_s": spec.switch.gate_rise_fall,
                "phase_reactance_Ohm": op.omega * op.l_phase,
            },
        },
        "sensitivity_note": (
            f"Open loop with a phase reactance of {op.omega * op.l_phase:.3g} Ohm: a series resistance R shifts the "
            f"fundamental current by about R / (w L) of its value in quadrature ({(spec.r_phase + spec.switch.r_on) / (op.omega * op.l_phase) * 100:.2g} % "
            "for this netlist). The netlist is nearly lossless on purpose; a current controller removes the sensitivity."
        ),
        "rows": rows,
        "all_within_tolerance": bool(result.succeeded and result.valid and summary["all_within_tolerance"]),
        "max_abs_relative_difference": summary["max_abs_relative_difference"],
    }
    out.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    report["component_stress"] = _component_stress_check(op, solution, result, out)
    t_stress = time.perf_counter() - started
    if report["component_stress"]["available"]:
        report["all_within_tolerance"] = bool(
            report["all_within_tolerance"] and report["component_stress"]["all_within_tolerance"]
        )
    report["timing"] = {
        "analytical_model_s": t_analytical,
        "simulation_and_summary_s": t_run,
        "solver_s": result.run.get("duration_s"),
        "component_stress_s": t_stress,
        "simulated_time_s": spec.t_stop,
    }
    (out / "crosscheck.json").write_text(json.dumps(report, indent=2, sort_keys=True, default=str), encoding="utf-8")
    (out / "crosscheck.md").write_text(format_crosscheck_table(report), encoding="utf-8", newline="\n")
    report["report_path"] = str(out / "crosscheck.json")
    return report


def _component_stress_check(op, solution, result, out: Path) -> dict:
    def analytical():
        from aipe_electrical.topologies.three_phase_inverter import stress

        return stress.analytical_stress(op, "stress.inverter-crosscheck-analytical", solution=solution)

    def simulated():
        from aipe_electrical.topologies.three_phase_inverter import stress

        return stress.simulated_stress(result.run_dir, "stress.inverter-crosscheck-simulated")

    return crosschecks.component_stress_check(analytical, simulated, bool(result.succeeded and result.valid), out)


def format_crosscheck_table(report: dict) -> str:
    """Markdown table of the comparison, with the closed forms, the Component Stress result and the run time."""
    lines = crosschecks.format_rows(report["rows"])
    closed = [r for r in report["rows"] if r.get("closed_form") is not None]
    if closed:
        lines.append("")
        lines.append(
            "Closed forms (sinusoidal current, no ripple): "
            + "; ".join(f"{r['quantity']} {r['closed_form']:.6g} {r['unit']}" for r in closed)
            + "."
        )
    lines += crosschecks.format_stress_note(report.get("component_stress"))
    sim, point, timing = report["simulation"], report["operating_point"], report.get("timing") or {}
    lines.append("")
    lines.append(
        f"{point['power_W'] / 1e3:g} kW, {point['v_dc_V']:g} V DC link, {point['v_ll_rms_V']:g} V, {point['f_out_Hz']:g} Hz, "
        f"{point['pulses']} pulses ({point['f_sw_Hz']:g} Hz), power factor {point['power_factor']:.3g}, "
        f"{point['l_phase_H'] * 1e6:g} uH per phase, modulation index {point['modulation_index']:.4f}."
    )
    lines.append(
        f"ngspice {sim.get('ngspice_version') or '?'} on {sim.get('platform') or '?'}; status {sim['status']}, "
        f"{sim['periods']} fundamental periods, t_max = T_sw/{sim['max_step_fraction']}, {sim.get('samples') or '?'} samples; "
        f"r_phase = {sim['non_idealities']['r_phase_Ohm']:g} Ohm, R_on = {sim['non_idealities']['switch_r_on_Ohm']:g} Ohm."
    )
    if timing:
        solver = timing.get("solver_s")
        lines.append(
            f"Run time: analytical model {timing['analytical_model_s']:.2f} s; simulation with dataset and summary "
            f"{timing['simulation_and_summary_s']:.1f} s"
            + (f" (solver {solver:.1f} s)" if isinstance(solver, (int, float)) else "")
            + f" for {timing['simulated_time_s'] * 1e3:g} ms of circuit time; Component Stress of both and their "
            f"comparison {timing['component_stress_s']:.1f} s."
        )
    lines.append(report["sensitivity_note"])
    return "\n".join(lines) + "\n"


def displacement_of(power_factor: float) -> float:
    """Displacement angle in degrees of a lagging power factor (helper for specifications)."""
    return math.degrees(math.acos(power_factor))
