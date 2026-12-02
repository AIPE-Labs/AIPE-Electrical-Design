"""End-to-end inverter experiment: specification -> netlist -> ngspice -> dataset -> summary.

The run directory is that of every topology (:mod:`aipe_electrical.ngspice.experiment`). The
summary (schema ``aipe-inverter-waveform-summary/0.1``) holds, for the last simulated fundamental
period: DC-link and AC powers, per-phase RMS, mean and fundamental current, per-switch RMS and
average current, the alternating part of the bridge input current, and the steady-state check
(last period against the one before).
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from aipe_electrical.ngspice import experiment
from aipe_electrical.ngspice.locate import NgspiceInfo
from aipe_electrical.topologies.three_phase_inverter.netlist import (
    HIGH_SIDE,
    PHASES,
    SAVED_VECTORS,
    SWITCH_NODES,
    SWITCHES,
    build_inverter_netlist,
    switch_table,
)
from aipe_electrical.topologies.three_phase_inverter.spec import InverterCircuitSpec
from aipe_electrical.waveforms.dataset import WaveformDataset
from aipe_electrical.waveforms.metrics import average, average_power, peak, rms

SUMMARY_SCHEMA = "aipe-inverter-waveform-summary/0.1"
PRODUCER_ID = "aipe.electrical-design.three-phase-inverter"


def _q(value: float, unit: str) -> dict:
    return {"value": float(value), "unit": unit}


def netlist_metadata(spec: InverterCircuitSpec) -> dict:
    op = spec.operating_point()
    return {
        "spec": spec.to_dict(),
        "spec_sha256": spec.sha256(),
        "switches": switch_table(),
        "saved_vectors": list(SAVED_VECTORS),
        "modulation": {
            "scheme": "sine-triangle PWM, natural sampling",
            "pulses": spec.pulses,
            "modulation_index": op.modulation_index,
            "bridge_voltage_angle_rad": op.bridge_voltage_angle,
            "switching_frequency_Hz": op.f_sw,
        },
        "t_max_s": spec.t_max,
        "t_stop_s": spec.t_stop,
    }


def build_dataset(plot, spec: InverterCircuitSpec, run_record: dict, metadata: dict) -> WaveformDataset:
    """Convert the ngspice transient plot into a WaveformDataset with derived channels."""
    t = np.asarray(plot.time, dtype=np.float64)
    ds = WaveformDataset(
        t,
        {},
        {
            "format_note": "AIPE three-phase inverter waveform dataset; see conventions",
            "spec": spec.to_dict(),
            "spec_sha256": spec.sha256(),
            "modulation": metadata["modulation"],
            "switches": metadata["switches"],
            "solver": {
                "id": "ngspice",
                "version": run_record["ngspice_version"],
                "path": run_record["ngspice_path"],
                "platform": run_record["platform"],
                "command": run_record["command"],
            },
            "netlist_sha256": run_record["netlist_sha256"],
            "created_at": experiment.now(),
            "producer": {"id": PRODUCER_ID, "version": run_record["producer"]["version"]},
            "conventions": {
                "time_origin": "start of a carrier period; the phase-a reference has the operating point's angle",
                "phase_current": "i_a, i_b, i_c out of the bridge into the inductor",
                "i_dc": "-i(Vdc), delivered by the DC link to the bridge",
                "switch_current": "positive = drain-to-source conduction",
                "i_bridge": "sum of the high-side switch currents, from the DC node into the bridge",
            },
        },
    )
    g = plot.get
    zeros = np.zeros_like(t)
    v = {name: np.real(g(f"v({name})")) for name in ("p_pos", "nstar", *PHASES, *[f"e{p}" for p in PHASES])}
    v["0"] = zeros
    ds.add("v_dc", v["p_pos"], "V", "DC-link voltage")
    ds.add("i_dc", -np.real(g("i(Vdc)")), "A", "DC-link source current", "positive into the bridge")
    for p in PHASES:
        ds.add(f"v_{p}", v[p], "V", f"leg {p} mid-node voltage against the negative rail")
        ds.add(f"e_{p}", v[f"e{p}"] - v["nstar"], "V", f"source phase voltage of phase {p} against the star point")
        ds.add(f"i_{p}", np.real(g(f"i(L{p})")), "A", f"phase {p} inductor current", "out of the bridge")
        ds.add(f"v_L{p}", v[p] - v[f"e{p}"], "V", f"voltage across the phase {p} inductor and its resistance")
    for s in SWITCHES:
        drain, source = SWITCH_NODES[s]
        ds.add(f"i_{s}", np.real(g(f"i(Vs{s})")), "A", f"{s} switch-position current", "positive = drain to source")
        ds.add(f"v_ds_{s}", v[drain] - v[source], "V", f"{s} drain-source voltage")
        ds.add(f"g_{s}", np.real(g(f"v(g{s.lower()})")), "V", f"{s} gate signal")
    ds.add(
        "i_bridge",
        sum(ds.get(f"i_{s}") for s in HIGH_SIDE),
        "A",
        "bridge DC-side current: sum of the high-side switch currents",
        "positive from the DC node into the bridge",
    )
    return ds


def _fundamental(t: np.ndarray, x: np.ndarray, omega: float, period: float) -> tuple[float, float]:
    """Amplitude and phase (rad, cosine reference) of the fundamental of ``x`` over one period."""
    a = 2 / period * np.trapezoid(x * np.cos(omega * t), t)
    b = 2 / period * np.trapezoid(x * np.sin(omega * t), t)
    return float(np.hypot(a, b)), float(np.arctan2(-b, a))


def analyse_inverter_dataset(
    ds: WaveformDataset, spec: InverterCircuitSpec, rel_tol: float = 2e-3, offset_tol: float = 5e-3
) -> dict:
    """Summary of the last simulated fundamental period and the steady-state check.

    Steady state: the RMS phase currents of the last period differ from those of the period before by
    less than ``rel_tol``, and no phase current has a mean above ``offset_tol`` times its RMS value.
    """
    op = spec.operating_point()
    T, omega = spec.period, op.omega
    t = ds.time
    n_periods = int(np.floor(t[-1] / T + 1e-9))
    summary: dict = {
        "schema": SUMMARY_SCHEMA,
        "spec_sha256": spec.sha256(),
        "dataset_sha256": ds.sha256(),
        "conventions": dict(ds.metadata["conventions"]),
        "numerical": {"timestep": ds.timestep_statistics(), "t_max_requested": spec.t_max},
    }
    if n_periods < 2:
        summary.update(
            valid=False,
            status="not_steady_state",
            steady_state={"ok": False, "reason": f"only {n_periods} complete fundamental period(s); need 2"},
        )
        return summary
    t1 = n_periods * T
    last, previous = ds.window(t1 - T, t1), ds.window(t1 - 2 * T, t1 - T)
    tw = last.time
    changes, offsets = {}, {}
    for p in PHASES:
        now, before = rms(tw, last.get(f"i_{p}")), rms(previous.time, previous.get(f"i_{p}"))
        changes[p] = abs(now - before) / now if now else 0.0
        offsets[p] = abs(average(tw, last.get(f"i_{p}"))) / now if now else 0.0
    ok = max(changes.values()) <= rel_tol and max(offsets.values()) <= offset_tol
    reason = (
        "phase currents repeat from one fundamental period to the next and have no offset"
        if ok
        else f"phase currents still change between periods (largest relative RMS change {max(changes.values()):.3g}, "
        f"limit {rel_tol:g}) or carry an offset (largest mean over RMS {max(offsets.values()):.3g}, limit {offset_tol:g})"
    )
    summary["steady_state"] = {
        "ok": bool(ok),
        "reason": reason,
        "t0": t1 - T,
        "t1": t1,
        "periods_simulated": n_periods,
        "rms_change_between_periods": changes,
        "mean_over_rms": offsets,
        "rel_tol": rel_tol,
        "offset_tol": offset_tol,
    }
    summary["valid"] = bool(ok)
    summary["status"] = "steady_state" if ok else "not_steady_state"
    summary["window"] = {"t0": t1 - T, "t1": t1, "periods": 1, "samples": last.n_points}

    v_dc, i_dc = last.get("v_dc"), last.get("i_dc")
    p_dc = average_power(tw, v_dc, i_dc)
    p_ac = sum(average_power(tw, last.get(f"e_{p}"), last.get(f"i_{p}")) for p in PHASES)
    summary["dc_link"] = {
        "voltage_avg": _q(average(tw, v_dc), "V"),
        "current_avg": _q(average(tw, i_dc), "A"),
        "power_avg": _q(p_dc, "W"),
        "bridge_current_rms": _q(rms(tw, last.get("i_bridge")), "A"),
        "bridge_current_alternating_rms": _q(
            float(np.sqrt(max(rms(tw, last.get("i_bridge")) ** 2 - average(tw, last.get("i_bridge")) ** 2, 0.0))), "A"
        ),
    }
    phases = {}
    for k, p in enumerate(PHASES):
        i = last.get(f"i_{p}")
        amplitude, phase = _fundamental(tw - tw[0], i, omega, T)
        e_amplitude, e_phase = _fundamental(tw - tw[0], last.get(f"e_{p}"), omega, T)
        lag = (e_phase - phase + np.pi) % (2 * np.pi) - np.pi
        phases[p] = {
            "current_rms": _q(rms(tw, i), "A"),
            "current_avg": _q(average(tw, i), "A"),
            "current_peak_abs": _q(peak(tw, i)["abs_max"], "A"),
            "current_fundamental_peak": _q(amplitude, "A"),
            "current_lags_source_voltage": _q(float(lag), "rad"),
            "source_voltage_fundamental_peak": _q(e_amplitude, "V"),
            "source_power_avg": _q(average_power(tw, last.get(f"e_{p}"), i), "W"),
            "index": k,
        }
    summary["phases"] = phases
    summary["ac_side"] = {
        "power_avg": _q(p_ac, "W"),
        "loss_total": _q(p_dc - p_ac, "W"),
        "efficiency": _q(p_ac / p_dc, "1") if p_dc > 0 and p_ac > 0 else None,
    }
    summary["switches"] = [
        {
            "id": s,
            "side": "high" if s in HIGH_SIDE else "low",
            "current_rms": _q(rms(tw, last.get(f"i_{s}")), "A"),
            "current_avg": _q(average(tw, last.get(f"i_{s}")), "A"),
            "current_max": _q(peak(tw, last.get(f"i_{s}"))["max"], "A"),
            "current_min": _q(peak(tw, last.get(f"i_{s}"))["min"], "A"),
            "v_ds_max": _q(float(np.max(last.get(f"v_ds_{s}"))), "V"),
        }
        for s in SWITCHES
    ]
    return summary


def run_inverter(
    spec: InverterCircuitSpec, out_dir: str | Path, ngspice: str | NgspiceInfo | None = None
) -> experiment.RunResult:
    """Execute the experiment and write the run directory; see :mod:`aipe_electrical.ngspice.experiment`."""
    problems = spec.validate()
    if problems:
        raise ValueError("invalid inverter specification: " + "; ".join(problems))
    return experiment.execute(
        spec_dict=spec.to_dict(),
        spec_sha256=spec.sha256(),
        netlist=build_inverter_netlist(spec),
        metadata=netlist_metadata(spec),
        out_dir=out_dir,
        producer_id=PRODUCER_ID,
        build_dataset=lambda plot, run_record, metadata: build_dataset(plot, spec, run_record, metadata),
        summarise=lambda ds: analyse_inverter_dataset(ds, spec),
        ngspice=ngspice,
        timeout_s=spec.sim.timeout_s,
    )


def load_run(run_dir: str | Path) -> tuple[InverterCircuitSpec, dict, dict, WaveformDataset]:
    """Specification, summary, run record and dataset of a stored run directory."""
    run_dir = Path(run_dir)
    spec = InverterCircuitSpec.from_dict(json.loads((run_dir / "spec.json").read_text(encoding="utf-8")))
    summary = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
    run = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    return spec, summary, run, WaveformDataset.load_hdf5(run_dir / "waveforms.h5")
