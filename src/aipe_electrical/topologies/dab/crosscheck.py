"""Analytical SPS model against executed ngspice runs of the DAB switching circuit.

Two comparisons, both on run directories written by
:func:`aipe_electrical.topologies.dab.run.run_dab` (netlist, log, raw file, HDF5
dataset and summary with hashes); nothing here is fabricated, and a run that
failed or did not reach periodic steady state is reported as such:

:func:`crosscheck_operating_point`
    One operating point, quantity by quantity: port powers and DC currents,
    series-current RMS and peak, secondary current, the currents at the two
    bridges' switching instants and the measured phase shift, each with the
    analytical value (:mod:`aipe_electrical.topologies.dab.sps`), the simulated
    value, the difference and a stated relative tolerance. This is the check
    that ties the two models of the topology together in the test suite.

:func:`compare_power_with_ngspice`
    The power law used by the control plant
    (:mod:`aipe_electrical.topologies.dab.plant`) at several phase shifts.

The Level 1 netlist is not the lossless circuit of the analytical model: it has
the primary series resistance ``r_series_p`` (20 mOhm default), a switch
on-resistance (1 mOhm), antiparallel diodes, a finite magnetising inductance
(1 mH) and 10 ns gate edges. The simulated port-2 power is therefore expected
slightly below the lossless value, and the transformer and secondary currents
differ from ``n i_L`` by the magnetising current, which the analytical model
neglects (the magnetising branch sits on the transformer side of the series
inductance, so ``i_L`` itself is not affected). The comparison quantifies these
differences instead of hiding them. Runs start from the analytical series current at the time origin so
that the periodic state is reached within a few cycles; the steady-state
detector, not the initial condition, decides whether a run is valid.
"""

from __future__ import annotations

import datetime as dt
import json
import math
from collections.abc import Sequence
from pathlib import Path

from aipe_electrical import __version__ as PACKAGE_VERSION
from aipe_electrical.ngspice.locate import NgspiceInfo
from aipe_electrical.topologies.dab import sps
from aipe_electrical.topologies.dab.plant import (
    DabSpsPlantParameters,
    series_current_at,
    series_current_rms,
    sps_output_current,
    sps_power,
)
from aipe_electrical.topologies.dab.run import run_dab
from aipe_electrical.topologies.dab.spec import DabCircuitSpec

SCHEMA = "aipe-dab-sps-plant-verification/0.1"


def _rel(actual: float | None, expected: float) -> float | None:
    if actual is None or expected == 0:
        return None
    return (actual - expected) / abs(expected)


def compare_power_with_ngspice(
    phi_deg_values: Sequence[float] = (10.0, 22.5, 35.0),
    out_dir: str | Path = "dab-plant-verification",
    ngspice: str | NgspiceInfo | None = None,
    cycles: int = 12,
    max_step_fraction: int = 200,
    params: DabSpsPlantParameters | None = None,
    v2: float = 400.0,
) -> dict:
    """Run the Level 1 model at each phase shift and tabulate the deviation from the lossless plant law."""
    params = params or DabSpsPlantParameters()
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    solver = None
    for phi_deg in phi_deg_values:
        phi = math.radians(phi_deg)
        spec = DabCircuitSpec(
            name=f"dab-level1-plant-verification-phi{phi_deg:g}",
            v1=params.v1,
            v2=v2,
            f_sw=params.f_sw,
            phi_deg=phi_deg,
            n_ratio=params.n_ratio,
            l_ext=params.l_total,
        )
        spec.sim.cycles = cycles
        spec.sim.max_step_fraction = max_step_fraction
        spec.sim.use_initial_conditions = True
        spec.sim.initial_series_current = series_current_at(
            params.v1, v2, params.n_ratio, params.f_sw, params.l_total, phi, 0.0, "centre"
        )
        result = run_dab(spec, out / f"phi_{phi_deg:g}".replace(".", "p"), ngspice=ngspice)
        p_plant = sps_power(params.v1, v2, params.n_ratio, params.f_sw, params.l_total, phi)
        i2_plant = sps_output_current(params.v1, params.n_ratio, params.f_sw, params.l_total, phi)
        i_l_rms_plant = series_current_rms(params.v1, v2, params.n_ratio, params.f_sw, params.l_total, phi)
        row = {
            "phi_deg": phi_deg,
            "status": result.status,
            "succeeded": result.succeeded,
            "valid": result.valid,
            "p_plant_W": p_plant,
            "i2_plant_A": i2_plant,
            "i1_plant_A": p_plant / params.v1,
            "i_l_rms_plant_A": i_l_rms_plant,
            "p2_ngspice_W": None,
            "p1_ngspice_W": None,
            "i2_ngspice_A": None,
            "i_l_rms_ngspice_A": None,
            "phi_measured_deg": None,
            "rel_err_p2": None,
            "rel_err_p1": None,
            "rel_err_i2": None,
            "rel_err_i_l_rms": None,
            "run_dir": result.run_dir,
            "netlist_sha256": result.run.get("netlist_sha256"),
            "dataset_sha256": result.dataset_sha256,
            "messages": result.messages,
        }
        if result.succeeded and result.valid:
            s = result.summary
            ports = s["ports"]
            row.update(
                {
                    "p2_ngspice_W": ports["port2"]["power_avg"]["value"],
                    "p1_ngspice_W": ports["port1"]["power_avg"]["value"],
                    "i2_ngspice_A": ports["port2"]["current_avg"]["value"],
                    "i_l_rms_ngspice_A": s["series_path"]["i_L_rms"]["value"],
                    "phi_measured_deg": s["bridges"]["measured_phase_shift"].get("phi_deg_mean", {}).get("value"),
                    "steady_state_window_cycles": s["steady_state"]["cycles_in_window"],
                }
            )
            row["rel_err_p2"] = _rel(row["p2_ngspice_W"], p_plant)
            row["rel_err_p1"] = _rel(row["p1_ngspice_W"], p_plant)
            row["rel_err_i2"] = _rel(row["i2_ngspice_A"], i2_plant)
            row["rel_err_i_l_rms"] = _rel(row["i_l_rms_ngspice_A"], i_l_rms_plant)
        solver = solver or {
            "version": result.run.get("ngspice_version"),
            "path": result.run.get("ngspice_path"),
            "platform": result.run.get("platform"),
        }
        rows.append(row)
    valid_rows = [r for r in rows if r["valid"]]
    report = {
        "schema": SCHEMA,
        "created_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "producer": {"id": "aipe.electrical-design.dab.control", "version": PACKAGE_VERSION},
        "plant_parameters": {**params.to_dict(), "v2_V": v2},
        "ngspice": solver,
        "level1_model_note": "ngspice Level 1: ideal switches with Ron = 1 mOhm, antiparallel diodes, r_series_p = 20 mOhm, L_m = 1 mH, "
        "stiff voltage-source ports; the control plant is lossless",
        "sim_settings": {
            "cycles": cycles,
            "max_step_fraction": max_step_fraction,
            "initial_series_current": "analytic lossless i_L at the centre origin",
        },
        "rows": rows,
        "all_valid": bool(valid_rows) and len(valid_rows) == len(rows),
        "max_abs_rel_err_p2": max((abs(r["rel_err_p2"]) for r in valid_rows), default=None),
        "max_abs_rel_err_p1": max((abs(r["rel_err_p1"]) for r in valid_rows), default=None),
        "max_abs_rel_err_i_l_rms": max((abs(r["rel_err_i_l_rms"]) for r in valid_rows), default=None),
    }
    (out / "plant_verification.json").write_text(
        json.dumps(report, indent=2, sort_keys=True, default=str), encoding="utf-8"
    )
    (out / "plant_verification.md").write_text(format_comparison_table(report), encoding="utf-8", newline="\n")
    report["report_path"] = str(out / "plant_verification.json")
    return report


def format_comparison_table(report: dict) -> str:
    """Markdown table of the plant-versus-ngspice comparison."""
    lines = [
        "| phi (deg) | P plant (W) | P2 ngspice (W) | err P2 (%) | P1 ngspice (W) | err P1 (%) | i_L RMS plant (A) | i_L RMS ngspice (A) | err (%) | phi measured (deg) | status |",
        "| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
    ]

    def pct(value: float | None) -> str:
        return "n/a" if value is None else f"{value * 100:+.3f}"

    def num(value: float | None, fmt: str = "{:.1f}") -> str:
        return "n/a" if value is None else fmt.format(value)

    for r in report["rows"]:
        lines.append(
            f"| {r['phi_deg']:g} | {r['p_plant_W']:.1f} | {num(r['p2_ngspice_W'])} | {pct(r['rel_err_p2'])} | {num(r['p1_ngspice_W'])} | "
            f"{pct(r['rel_err_p1'])} | {r['i_l_rms_plant_A']:.3f} | {num(r['i_l_rms_ngspice_A'], '{:.3f}')} | {pct(r['rel_err_i_l_rms'])} | "
            f"{num(r['phi_measured_deg'], '{:.3f}')} | {r['status']} |"
        )
    solver = report.get("ngspice") or {}
    lines.append("")
    lines.append(
        f"ngspice {solver.get('version', '?')} on {solver.get('platform', '?')}; cycles = {report['sim_settings']['cycles']}, "
        f"t_max = T/{report['sim_settings']['max_step_fraction']}; {report['level1_model_note']}."
    )
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------ one operating point, quantity by quantity

CROSSCHECK_SCHEMA = "aipe-dab-sps-crosscheck/0.1"

# Base relative tolerances of the cross-check (fraction of the analytical value). They bound the
# differences between the lossless analytical circuit and the Level 1 netlist at the 10 kW point that
# come from the conduction loss of r_series_p and R_on, the 10 ns gate edges and the solver step
# (T/400), with margin for the solver version; the measured differences are recorded in
# docs/validation.md and are several times smaller.
#
# The rows in MAGNETISING_AFFECTED are currents on the transformer side of the magnetising branch.
# The analytical model has no magnetising current, the netlist has i_m with the peak
# n V2 T / (4 L_m) (primary referred). Because |metric(i - i_m) - metric(i)| <= peak(i_m) for the
# RMS, the peak and an instantaneous value alike, their tolerance is the base tolerance plus that
# peak divided by the analytical value: a bound, not a fit.
DEFAULT_TOLERANCES = {
    "power_port1": 0.01,
    "power_port2": 0.01,
    "dc_current_port1": 0.01,
    "dc_current_port2": 0.01,
    "series_current_rms_primary": 0.01,
    "series_current_peak_primary": 0.02,
    "transformer_primary_current_rms": 0.01,
    "secondary_current_rms": 0.01,
    "secondary_current_peak": 0.02,
    "primary_switching_current": 0.03,
    "secondary_switching_current": 0.03,
    "phase_shift_deg": 0.005,
}


MAGNETISING_AFFECTED = {  # row -> factor referring the primary-side magnetising current to the row's side
    "transformer_primary_current_rms": "primary",
    "secondary_current_rms": "secondary",
    "secondary_current_peak": "secondary",
    "secondary_switching_current": "secondary",
}


def magnetising_current_peak_primary(spec: DabCircuitSpec) -> float:
    """Peak of the triangular magnetising current, primary referred: ``n V2 T / (4 L_m)`` (A)."""
    return spec.v2_referred * spec.period / (4 * spec.l_m)


def operating_point_of(spec: DabCircuitSpec) -> sps.SpsOperatingPoint:
    """The analytical operating point described by a circuit specification (total primary-referred inductance)."""
    return sps.SpsOperatingPoint(spec.v1, spec.v2, spec.n_ratio, spec.f_sw, spec.l_total_primary, spec.phi_rad)


def _mean_at(ds, name: str, instants: Sequence[float]) -> float | None:
    from aipe_electrical.waveforms.metrics import interp_at

    values = [float(interp_at(ds.time, ds.get(name), t)[0]) for t in instants if ds.time[0] <= t <= ds.time[-1]]
    return sum(values) / len(values) if values else None


def crosscheck_operating_point(
    spec: DabCircuitSpec | None = None,
    out_dir: str | Path = "dab-crosscheck",
    ngspice: str | NgspiceInfo | None = None,
    cycles: int = 12,
    max_step_fraction: int = 400,
    tolerances: dict | None = None,
) -> dict:
    """Run the switching circuit of ``spec`` and compare it with the analytical SPS model, quantity by quantity.

    ``spec`` defaults to the Level 1 benchmark (800 V -> 400 V, n = 2, 100 kHz, 35 uH, 22.5 deg: 10 kW).
    Returns the report (also written to ``crosscheck.json`` and ``crosscheck.md`` in ``out_dir``); the
    key ``all_within_tolerance`` is true only for a valid steady-state run with every row inside its
    tolerance. Requires ngspice.
    """
    from aipe_electrical.waveforms.dataset import WaveformDataset

    spec = spec or DabCircuitSpec()
    tol = {**DEFAULT_TOLERANCES, **(tolerances or {})}
    op = operating_point_of(spec)
    spec.sim.cycles = cycles
    spec.sim.max_step_fraction = max_step_fraction
    spec.sim.use_initial_conditions = True
    spec.sim.initial_series_current = sps.current_at(op, 0.0, "centre")
    out = Path(out_dir)
    result = run_dab(spec, out / "run", ngspice=ngspice)
    analytical = sps.analyse(op)["derived"]
    simulated: dict = {}
    if result.succeeded and result.valid:
        s = result.summary
        ports, series = s["ports"], s["series_path"]
        ds = WaveformDataset.load_hdf5(result.dataset_path)
        t0, t1, T = s["window"]["t0"], s["window"]["t1"], spec.period
        # Centre origin: v_ab rises at (k - 1/4) T, v_cd at (k - 1/4) T + t_phi; sampled in the steady-state window.
        k_range = range(int(math.ceil(t0 / T)) + 1, int(math.floor(t1 / T)) + 1)
        primary_edges = [(k - 0.25) * T for k in k_range]
        secondary_edges = [t + spec.t_phi for t in primary_edges]
        simulated = {
            "power_port1": ports["port1"]["power_avg"]["value"],
            "power_port2": ports["port2"]["power_avg"]["value"],
            "dc_current_port1": ports["port1"]["current_avg"]["value"],
            "dc_current_port2": ports["port2"]["current_avg"]["value"],
            "series_current_rms_primary": series["i_L_rms"]["value"],
            "series_current_peak_primary": series["i_L_peak_abs"]["value"],
            "transformer_primary_current_rms": series["i_p_ideal_rms"]["value"],
            "secondary_current_rms": series["i_s_rms"]["value"],
            "secondary_current_peak": series["i_s_peak_abs"]["value"],
            "primary_switching_current": _mean_at(ds, "i_L", primary_edges),
            "secondary_switching_current": _mean_at(ds, "i_s", secondary_edges),
            "phase_shift_deg": s["bridges"]["measured_phase_shift"].get("phi_deg_mean", {}).get("value"),
        }
    table = [  # (row id, analytical key, unit, note)
        ("power_port1", "power", "W", "simulated: average of v_dc1 * i_dc1"),
        ("power_port2", "power", "W", "simulated: average of v_dc2 * i_dc2; conduction loss lowers it"),
        ("dc_current_port1", "dc_current_port1", "A", ""),
        ("dc_current_port2", "dc_current_port2", "A", ""),
        ("series_current_rms_primary", "series_current_rms_primary", "A", "simulated: current of the series inductor"),
        (
            "series_current_peak_primary",
            "series_current_peak_primary",
            "A",
            "simulated: current of the series inductor",
        ),
        ("transformer_primary_current_rms", "series_current_rms_primary", "A", "simulated: i_s / n = i_L - i_m"),
        ("secondary_current_rms", "secondary_current_rms", "A", "simulated: i_s = n (i_L - i_m)"),
        ("secondary_current_peak", "secondary_current_peak", "A", "simulated: i_s = n (i_L - i_m)"),
        (
            "primary_switching_current",
            "primary_switching_current",
            "A",
            "simulated: i_L at the ideal rising instants of v_ab",
        ),
        (
            "secondary_switching_current",
            "secondary_switching_current",
            "A",
            "simulated: i_s at the ideal rising instants of v_cd",
        ),
        ("phase_shift_deg", None, "deg", "simulated: from the zero crossings of v_ab and v_cd"),
    ]
    i_m_peak = magnetising_current_peak_primary(spec)
    rows = []
    for name, key, unit, note in table:
        expected = op.phi_deg if key is None else analytical[key]["value"]
        actual = simulated.get(name)
        diff = None if actual is None else actual - expected
        rel = _rel(actual, expected)
        allowance = 0.0
        if name in MAGNETISING_AFFECTED:
            referred = i_m_peak * (spec.n_ratio if MAGNETISING_AFFECTED[name] == "secondary" else 1.0)
            allowance = referred / abs(expected)
            note += f"; tolerance = {tol[name] * 100:g} % + magnetising-current bound {allowance * 100:.3g} %"
        limit = tol[name] + allowance
        rows.append(
            {
                "quantity": name,
                "unit": unit,
                "analytical": expected,
                "simulated": actual,
                "difference": diff,
                "relative_difference": rel,
                "tolerance_relative": limit,
                "tolerance_base_relative": tol[name],
                "magnetising_current_allowance_relative": allowance,
                "within_tolerance": rel is not None and abs(rel) <= limit,
                "note": note,
            }
        )
    report = {
        "schema": CROSSCHECK_SCHEMA,
        "created_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "producer": {"id": "aipe.electrical-design.dab", "version": PACKAGE_VERSION},
        "analytical_model": sps.MODEL_ID,
        "operating_point": {
            "v1_V": op.v1,
            "v2_V": op.v2,
            "turns_ratio_np_ns": op.turns_ratio_np_ns,
            "f_sw_Hz": op.f_sw,
            "l_series_total_H": op.l_series_total,
            "phi_deg": op.phi_deg,
        },
        "simulation": {
            "level": spec.level,
            "status": result.status,
            "succeeded": result.succeeded,
            "valid": result.valid,
            "ngspice_version": result.run.get("ngspice_version"),
            "platform": result.run.get("platform"),
            "cycles": cycles,
            "max_step_fraction": max_step_fraction,
            "run_dir": result.run_dir,
            "spec_sha256": result.spec_sha256,
            "netlist_sha256": result.run.get("netlist_sha256"),
            "dataset_sha256": result.dataset_sha256,
            "messages": result.messages,
            "initial_series_current": "analytical i_L at the centre origin",
            "non_idealities": {
                "r_series_p_Ohm": spec.r_series_p,
                "r_series_s_Ohm": spec.r_series_s,
                "switch_r_on_Ohm": spec.switch.r_on,
                "magnetising_inductance_H": spec.l_m,
                "dead_time_s": spec.dead_time,
                "c_oss_F": spec.switch.c_oss,
                "gate_rise_fall_s": spec.switch.gate_rise_fall,
                "magnetising_current_peak_primary_A": i_m_peak,
            },
        },
        "rows": rows,
        "all_within_tolerance": bool(result.succeeded and result.valid and all(r["within_tolerance"] for r in rows)),
        "max_abs_relative_difference": max(
            (abs(r["relative_difference"]) for r in rows if r["relative_difference"] is not None), default=None
        ),
    }
    out.mkdir(parents=True, exist_ok=True)
    (out / "crosscheck.json").write_text(json.dumps(report, indent=2, sort_keys=True, default=str), encoding="utf-8")
    (out / "crosscheck.md").write_text(format_crosscheck_table(report), encoding="utf-8", newline="\n")
    report["report_path"] = str(out / "crosscheck.json")
    return report


def format_crosscheck_table(report: dict) -> str:
    """Markdown table of the analytical-versus-simulated comparison."""
    lines = [
        "| quantity | unit | analytical | simulated | difference | difference (%) | tolerance (%) | within |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for r in report["rows"]:
        if r["simulated"] is None:
            lines.append(
                f"| {r['quantity']} | {r['unit']} | {r['analytical']:.6g} | n/a | n/a | n/a | {r['tolerance_relative'] * 100:.3g} | no |"
            )
        else:
            lines.append(
                f"| {r['quantity']} | {r['unit']} | {r['analytical']:.6g} | {r['simulated']:.6g} | {r['difference']:+.4g} | "
                f"{r['relative_difference'] * 100:+.3f} | {r['tolerance_relative'] * 100:.3g} | {'yes' if r['within_tolerance'] else 'no'} |"
            )
    sim = report["simulation"]
    lines.append("")
    non_ideal = sim.get("non_idealities") or {}
    lines.append(
        f"ngspice {sim.get('ngspice_version') or '?'} on {sim.get('platform') or '?'}; Level {sim['level']} netlist, status {sim['status']}, "
        f"cycles = {sim['cycles']}, t_max = T/{sim['max_step_fraction']}"
        + (
            f"; r_series_p = {non_ideal['r_series_p_Ohm']:g} Ohm, R_on = {non_ideal['switch_r_on_Ohm']:g} Ohm, "
            f"L_m = {non_ideal['magnetising_inductance_H']:g} H (magnetising current peak "
            f"{non_ideal['magnetising_current_peak_primary_A']:.4g} A primary referred)"
            if non_ideal
            else ""
        )
        + "."
    )
    return "\n".join(lines) + "\n"
