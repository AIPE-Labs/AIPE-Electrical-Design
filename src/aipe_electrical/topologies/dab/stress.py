"""Component Stress of the dual active bridge: from the analytical SPS model and from an executed run.

Both producers describe the same eleven slots, so that a consumer (device loss, magnetics,
capacitor, thermal model) reads either document the same way and the two can be compared:

==============================  ===========================================================
``switch.s1`` .. ``switch.s8``  the eight switch positions (S1..S4 primary legs A and B,
                                S5..S8 secondary legs C and D), currents positive forward
``magnetic.series-inductor``    all series inductance, on the primary side
``magnetic.transformer``        windings ``winding.primary`` and ``winding.secondary``
``capacitor.port1``, ``.port2``  the capacitor bank of each DC port
==============================  ===========================================================

Time origin of every document: the rising edge of ``v_ab`` (S1 and S4 turn on at ``t = 0``).

:func:`analytical_stress`
    From :mod:`aipe_electrical.topologies.dab.sps`, with or without its magnetising inductance.
    Two switch classes (primary, secondary) with time shifts 0 and T/2; exact piecewise-linear
    waveforms; soft or hard decided from the current direction. Standard library and aipe-core only.
:func:`analytical_stress_set`
    The operating points a design is judged over, each with its role.
:func:`simulated_stress`
    Reduction of the waveform dataset of an executed ngspice run (needs the ``sim`` extra): one
    class per switch position, every solver sample a breakpoint, events at the gate edges. Refuses
    a run that is not a valid periodic steady state.

The typed objects and the writer are AIPE-Core's (``aipe_core``, extra ``core``); nothing here
assembles a document dictionary by hand.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from aipe_electrical import stress as generic
from aipe_electrical.topologies.dab import sps
from aipe_electrical.topologies.dab.gating import HIGH_SIDE, LEG_OF, PRIMARY, SWITCHES

__all__ = [
    "PRIMARY_CLASS",
    "SECONDARY_CLASS",
    "TOPOLOGY",
    "analytical_stress",
    "analytical_stress_set",
    "default_design_points",
    "simulated_stress",
    "slots",
]

TOPOLOGY = "dual-active-bridge"
PRIMARY_CLASS = "class.primary-bridge-switch"
SECONDARY_CLASS = "class.secondary-bridge-switch"

_SWITCH_TEXT = {
    "S1": "Primary leg A, high side",
    "S2": "Primary leg A, low side",
    "S3": "Primary leg B, high side",
    "S4": "Primary leg B, low side",
    "S5": "Secondary leg C, high side",
    "S6": "Secondary leg C, low side",
    "S7": "Secondary leg D, high side",
    "S8": "Secondary leg D, low side",
}
# Switches that conduct together with S1 (primary) or S5 (secondary): the positive pattern.
_POSITIVE_PATTERN = ("S1", "S4", "S5", "S8")


def _slot_id(switch: str) -> str:
    return f"switch.{switch.lower()}"


def slots(
    period: float,
    turns_ratio_np_ns: float,
    l_series_total: float | None = None,
    l_magnetising: float | None = None,
    one_class_per_switch: bool = False,
):
    """The DAB's slots as ``(switch_slots, magnetic_slots, capacitor_slots)`` of ``aipe_core.Slot``.

    With ``one_class_per_switch`` (simulated data) every switch position is its own class without a
    time shift; otherwise S1..S4 and S5..S8 form two classes, the members that conduct in the other
    half period shifted by T/2.
    """
    core = generic.require_core()
    switch_slots = []
    for s in SWITCHES:
        primary = s in PRIMARY
        if one_class_per_switch:
            symmetry_class, shift = f"class.{s.lower()}", 0.0
        else:
            symmetry_class = PRIMARY_CLASS if primary else SECONDARY_CLASS
            shift = 0.0 if s in _POSITIVE_PATTERN else period / 2
        group = "primary-bridge" if primary else "secondary-bridge"
        switch_slots.append(core.Slot(_slot_id(s), "switch", symmetry_class, shift, group, _SWITCH_TEXT[s]))
    magnetic_slots = (
        core.Slot(
            "magnetic.series-inductor",
            "magnetic",
            "class.series-inductor",
            description="Series inductor on the primary side (external inductance plus leakage, lumped)",
            kind="inductor",
            windings=(core.Winding("winding.series-inductor"),),
            inductance=l_series_total,
        ),
        core.Slot(
            "magnetic.transformer",
            "magnetic",
            "class.transformer",
            description="Isolation transformer",
            kind="transformer",
            windings=(
                core.Winding("winding.primary", 1.0),
                core.Winding("winding.secondary", 1.0 / turns_ratio_np_ns),
            ),
            inductance=l_magnetising,
        ),
    )
    capacitor_slots = (
        core.Slot("capacitor.port1", "capacitor", "class.port1-capacitor", description="Port 1 DC-link capacitor"),
        core.Slot("capacitor.port2", "capacitor", "class.port2-capacitor", description="Port 2 DC-link capacitor"),
    )
    return tuple(switch_slots), magnetic_slots, capacitor_slots


def _operating_point(identifier: str, v1: float, v2: float, power: float, f_sw: float, description: str):
    """Core operating point. Core's output power is not negative: for reverse flow port 2 is the input."""
    core = generic.require_core()
    if power >= 0:
        return core.OperatingPoint(identifier, v1, v2, power, f_sw, description=description)
    return core.OperatingPoint(
        identifier,
        v2,
        v1,
        -power,
        f_sw,
        description=description + " Power flows from port 2 to port 1: port 2 is the input.",
    )


# ------------------------------------------------------------------ analytical


def analytical_stress(op: sps.SpsOperatingPoint, identifier: str | None = None, description: str | None = None):
    """``aipe_core.ComponentStress`` of one SPS operating point from the analytical model.

    Everything is exact within the model (see :func:`aipe_electrical.topologies.dab.sps.analyse`
    for its assumptions): the conduction intervals are the linear pieces of the series current,
    the events are the two gate edges of each position with the current of the model at that
    instant, and soft or hard is the current-direction condition (``commutation_basis =
    "current_direction"``, never a ZVS guarantee). With ``op.l_magnetising`` the secondary
    positions, the secondary winding and the port-2 capacitor carry ``n (i_L - i_m)``.

    The DC ports are stiff, so each port capacitor carries the whole alternating part of its
    bridge current. The transformer flux linkage is the integral of the primary winding voltage,
    which is the referred port-2 voltage because all series inductance is outside the transformer.
    """
    core = generic.require_core()
    T, half, n = op.period, op.period / 2, op.turns_ratio_np_ns
    t_phi = op.t_phi
    report = sps.analyse(op)
    p = sps.power(op)
    name = identifier or f"stress.dab-sps-{_tag(op)}"
    prov = generic.provenance("analytical", "ideal_switching", sps.MODEL_ID, _assumptions(op, report))

    knots = generic.distinct_knots((t for t, _ in sps.breakpoints(op)), T)

    def i_l(t: float) -> float:
        return sps.current_at(op, t)

    def i_s(t: float) -> float:  # secondary current, out of the transformer into node c
        return n * (sps.current_at(op, t) - sps.magnetising_current_at(op, t))

    # S1 is on while v_ab is positive, 0 .. T/2, and carries i_L.
    primary = generic.pieces_of(i_l, [t for t in knots if t <= half])
    # S5 is on while v_cd is positive, t_phi .. t_phi + T/2, and carries -i_s.
    inner = [t + k * T for t in knots for k in (-1, 0, 1) if t_phi < t + k * T < t_phi + half]
    window = generic.distinct_knots([t_phi, *inner], T)
    window = [t for t in window if t_phi + half - t > 1e-12 * T] + [t_phi + half]
    secondary = generic.pieces_of(lambda t: -i_s(t), window)

    def v_ab_sign(t: float) -> float:
        return 1.0 if (t % T) < half else -1.0

    def v_cd_sign(t: float) -> float:
        return 1.0 if ((t - t_phi) % T) < half else -1.0

    bridge1 = generic.pieces_of(i_l, knots, v_ab_sign)  # drawn from port 1
    bridge2 = generic.pieces_of(i_s, knots, v_cd_sign)  # fed into port 2
    capacitor1 = [(t0, p / op.v1 - a, t1, p / op.v1 - b) for t0, a, t1, b in bridge1]
    capacitor2 = [(t0, a - p / op.v2, t1, b - p / op.v2) for t0, a, t1, b in bridge2]

    flux_peak = op.v2_primary_referred * T / 4

    def flux(t: float) -> float:  # zero-mean integral of the primary winding voltage n v_cd
        x = ((t - t_phi) % T) / half
        return flux_peak * (2 * x - 1) if x <= 1 else flux_peak * (3 - 2 * x)

    series_current = generic.to_waveform(generic.pieces_of(i_l, knots), "A", T)
    secondary_current = generic.to_waveform(generic.pieces_of(i_s, knots), "A", T, "Out of the dotted terminal.")
    magnetics = {
        "class.series-inductor": core.MagneticStress(
            "class.series-inductor",
            T,
            {"winding.series-inductor": series_current},
            "winding.series-inductor",
            generic.to_waveform(
                generic.pieces_of(lambda t: op.l_series_total * i_l(t), knots),
                "V*s",
                T,
                "Linear inductor: L times the current.",
            ),
            0.0,
            prov,
        ),
        "class.transformer": core.MagneticStress(
            "class.transformer",
            T,
            {
                "winding.primary": generic.to_waveform(
                    generic.pieces_of(i_l, knots), "A", T, "Into the dotted terminal."
                ),
                "winding.secondary": secondary_current,
            },
            "winding.primary",
            generic.to_waveform(
                generic.pieces_of(flux, generic.distinct_knots([0.0, t_phi % T, (t_phi + half) % T, T], T)), "V*s", T
            ),
            0.0,
            prov,
        ),
    }
    capacitors = {
        "class.port1-capacitor": core.CapacitorStress(
            "class.port1-capacitor",
            T,
            op.v1,
            generic.to_waveform(capacitor1, "A", T, "Into the positive terminal."),
            (),
            None,
            prov,
        ),
        "class.port2-capacitor": core.CapacitorStress(
            "class.port2-capacitor",
            T,
            op.v2,
            generic.to_waveform(capacitor2, "A", T, "Into the positive terminal."),
            (),
            None,
            prov,
        ),
    }
    switch_slots, magnetic_slots, capacitor_slots = slots(T, n, op.l_series_total, op.l_magnetising)
    return core.ComponentStress(
        id=name,
        topology=TOPOLOGY,
        operating_point=_operating_point(
            name.replace("stress.", "operating-point.", 1),
            op.v1,
            op.v2,
            p,
            op.f_sw,
            f"Operating point of the analytical model at {p / 1e3:g} kW (phase shift {op.phi_deg:.6g} deg); "
            "not a measurement.",
        ),
        provenance=prov,
        period=T,
        switching_periods=1,
        periodic=True,
        switch_slots=switch_slots,
        magnetic_slots=magnetic_slots,
        capacitor_slots=capacitor_slots,
        switch_classes={
            PRIMARY_CLASS: generic.ideal_switch_stress(
                PRIMARY_CLASS,
                T,
                op.v1,
                [primary],
                prov,
                "Reference member S1: gate on from 0 to T/2, carries i_L.",
            ),
            SECONDARY_CLASS: generic.ideal_switch_stress(
                SECONDARY_CLASS,
                T,
                op.v2,
                [secondary],
                prov,
                "Reference member S5: gate on from t_phi to t_phi + T/2, carries -n (i_L - i_m).",
            ),
        },
        magnetic_classes=magnetics,
        capacitor_classes=capacitors,
        description=description
        or "Lossless single-phase-shift model of a dual active bridge (analytical). "
        "Not a simulation or measurement result.",
    )


def _tag(op: sps.SpsOperatingPoint) -> str:
    """Short id fragment for an operating point: power in W, sign spelt out."""
    p = round(sps.power(op))
    return f"{'reverse-' if p < 0 else ''}{abs(p)}w"


def _assumptions(op: sps.SpsOperatingPoint, report: dict) -> list[str]:
    magnetising = (
        f"Magnetising inductance {op.l_magnetising:g} H across the transformer primary; the secondary side "
        "carries n (i_L - i_m)."
        if op.l_magnetising is not None
        else "Magnetising current neglected: no magnetising ripple in the transformer and secondary currents."
    )
    return [
        *report["assumptions"],
        "Stiff DC ports: each port capacitor carries the whole alternating part of its bridge current.",
        f"Turns ratio N_p/N_s = {op.turns_ratio_np_ns:g}; total series inductance {op.l_series_total:g} H on the "
        "primary side, outside the transformer, so the primary winding voltage is the referred port-2 voltage.",
        magnetising,
        f"Phase shift {op.phi_deg:.6g} degrees.",
        "Soft commutation is decided from the current direction only; it is a necessary condition, "
        "not a charge-based ZVS verification. Dead time and output capacitance are not modelled.",
    ]


def default_design_points(rated: sps.SpsOperatingPoint) -> list[dict[str, Any]]:
    """The points the 10 kW design is judged over, derived from its rated point.

    Rated power, half and one-fifth load in the forward direction, and rated power in reverse (the
    design is bidirectional). No voltage corner: the specification this repository holds states
    fixed port voltages. No weights: a mission profile is not part of the specification, so every
    member is for sizing unless the caller supplies weights.
    """

    def at(fraction: float) -> sps.SpsOperatingPoint:
        circuit = {
            "v1": rated.v1,
            "v2": rated.v2,
            "turns_ratio_np_ns": rated.turns_ratio_np_ns,
            "f_sw": rated.f_sw,
            "l_series_total": rated.l_series_total,
        }
        phi = sps.phase_shift_for_power(**circuit, p=fraction * sps.power(rated))
        return sps.SpsOperatingPoint(**circuit, phi_rad=phi, l_magnetising=rated.l_magnetising)

    return [
        {"id": "member.rated", "role": "rated", "op": rated, "description": "Rated power, port 1 to port 2"},
        {"id": "member.half-load", "role": "partial_load", "op": at(0.5), "description": "Half load"},
        {"id": "member.fifth-load", "role": "partial_load", "op": at(0.2), "description": "One-fifth load"},
        {
            "id": "member.reverse-rated",
            "role": "other",
            "op": at(-1.0),
            "description": "Rated power in the reverse direction, port 2 to port 1",
        },
    ]


def analytical_stress_set(
    rated: sps.SpsOperatingPoint,
    points: Sequence[dict[str, Any]] | None = None,
    identifier: str = "stress-set.dab-sps",
    weight_basis: str | None = None,
    as_files: bool = False,
):
    """``aipe_core.StressSet`` of analytical documents for a list of design points.

    ``points`` defaults to :func:`default_design_points`; each entry has ``id``, ``role``, ``op`` and
    optionally ``weight`` and ``description``. With ``as_files`` the members are references
    (``<member id>.json`` next to the set file, written by :func:`aipe_electrical.stress.write_stress`);
    otherwise they are embedded.
    """
    core = generic.require_core()
    members = []
    for point in points if points is not None else default_design_points(rated):
        suffix = point["id"].split(".", 1)[1]
        document = analytical_stress(point["op"], f"stress.dab-sps-{suffix}")
        reference = {"uri": f"{suffix}.json", "media_type": "application/json", "role": "component-stress"}
        members.append(
            core.StressSetMember(
                point["id"],
                point["role"],
                document,
                point.get("weight"),
                point.get("description"),
                reference if as_files else None,
            )
        )
    if any(m.weight is not None for m in members) and weight_basis is None:
        raise ValueError("weight_basis ('time' or 'energy') is required when a member has a weight")
    return core.StressSet(
        identifier,
        tuple(members),
        weight_basis,
        "Dual active bridge, single phase shift: analytical Component Stress at the design's operating points.",
    )


# ------------------------------------------------------------------ simulated


def simulated_stress(
    run_dir: str | Path,
    identifier: str | None = None,
    cycles: int | None = 1,
    current_threshold: float = 1e-3,
):
    """``aipe_core.ComponentStress`` reduced from the waveform dataset of an executed run.

    ``run_dir`` is a directory written by :func:`aipe_electrical.topologies.dab.run.run_dab`. The
    document covers whole switching periods taken from the end of the steady-state window that the
    run's summary identified: the last ``cycles`` of them (default 1, which keeps the document small and
    directly comparable with the analytical one; ``None`` takes the whole window), shifted so that
    ``t = 0`` is the rising edge of ``v_ab``. Raises ``ValueError`` when the run is not a valid periodic steady state.

    * Switch positions: one class per position. A conduction interval per pair of consecutive solver
      samples in which the current exceeds ``current_threshold`` times the largest switch current,
      with the gate state of the interval. Events at the gate edges, with the current the position
      takes over (turn-on) or gives up (turn-off): the leg current at the edge, ``i_this -
      i_complement``, which is continuous through the commutation. Turn-on carries the drain-source
      voltage just before the edge, turn-off the voltage after it. A reverse-recovery event where the
      leg current is still reverse for the position when the complementary switch turns on. A model with dead time decides soft or
      hard turn-on from the drain-source voltage before the edge (``voltage_waveform``); a model
      without dead time has no commutation interval, so there the current direction decides
      (``current_direction``), as in the analytical model.
    * Magnetics: winding currents ``i_L`` and ``i_s``; flux linkage as the running integral of the
      winding voltage with its mean removed; DC bias from the mean magnetising or inductor current.
    * Capacitors: the bank of each port carries the bridge DC-side current (the sum of the two
      high-side switch currents, dataset channels ``i_bridge1``, ``i_bridge2``) minus what the source
      or the load carries; for a stiff voltage-source port that is the alternating part of the
      bridge current.
    """
    import json

    import numpy as np

    from aipe_electrical.topologies.dab.spec import DabCircuitSpec
    from aipe_electrical.waveforms.dataset import WaveformDataset
    from aipe_electrical.waveforms.metrics import threshold_crossings

    core = generic.require_core()
    run_dir = Path(run_dir)
    summary = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
    if not summary.get("valid"):
        reason = summary.get("steady_state", {}).get("reason", summary.get("status"))
        raise ValueError(f"the run in {run_dir} is not a valid periodic steady state ({reason}); no stress is derived")
    spec = DabCircuitSpec.from_dict(json.loads((run_dir / "spec.json").read_text(encoding="utf-8")))
    run = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    ds = WaveformDataset.load_hdf5(run_dir / "waveforms.h5")
    T, n = spec.period, spec.n_ratio
    t_all = ds.time

    # Whole periods from the end of the steady-state window, starting a quarter period early: the dataset's
    # origin is the centre of the primary positive half-cycle, the document's the rising edge of v_ab.
    t1 = summary["window"]["t1"] - T / 4
    available = int(math.floor((t1 - max(summary["window"]["t0"] - T / 4, float(t_all[0])) + 1e-9 * T) / T))
    count = available if cycles is None else cycles
    if count < 1 or count > available:
        raise ValueError(f"cycles must be between 1 and {available} (the steady-state window), got {cycles}")
    t0 = t1 - count * T
    span = count * T

    inside = (t_all > t0) & (t_all < t1)
    time = np.concatenate([[0.0], t_all[inside] - t0, [span]])

    def channel(name: str) -> np.ndarray:
        x = ds.get(name)
        return np.concatenate([[np.interp(t0, t_all, x)], x[inside], [np.interp(t1, t_all, x)]])

    def at(name: str, instants: np.ndarray) -> np.ndarray:
        return np.interp(instants, t_all, ds.get(name))

    def waveform(values: np.ndarray, unit: str, description: str | None = None):
        return core.Waveform(tuple(float(t) for t in time), tuple(float(v) for v in values), unit, description)

    def flux_linkage(voltage: np.ndarray):
        integral = np.concatenate([[0.0], np.cumsum(0.5 * (voltage[1:] + voltage[:-1]) * np.diff(time))])
        integral -= integral[-1] * time / span  # a residual mean voltage would be a drift, not a flux swing
        mean = float(np.sum(0.5 * (integral[1:] + integral[:-1]) * np.diff(time)) / span)
        return waveform(integral - mean, "V*s")

    dataset_artifact = {
        "uri": "waveforms.h5",
        "media_type": "application/x-hdf5",
        "sha256": run.get("run", {}).get("dataset_file_sha256") or _sha256(run_dir / "waveforms.h5"),
        "role": "waveform-dataset",
        "description": f"aipe-waveform-dataset/0.1, content hash {ds.sha256()}",
    }
    dead_time_modelled = spec.dead_time > 0
    solver = summary.get("run", {}).get("solver")
    prov = generic.provenance(
        "simulated",
        "detailed_switching" if spec.level >= 2 else "ideal_switching",
        f"ngspice transient of the generated DAB netlist, Level {spec.level} (specification {spec.name})",
        [
            f"ngspice {solver}; netlist SHA-256 {summary.get('run', {}).get('netlist_sha256')}; maximum step T/"
            f"{spec.sim.max_step_fraction}.",
            f"Reduced from {count} switching period(s) at the end of the steady-state window; t = 0 is the rising "
            "edge of v_ab. Every solver sample is a breakpoint; nothing is averaged.",
            f"Series resistance {spec.r_series_p:g} Ohm, switch on-resistance {spec.switch.r_on:g} Ohm, magnetising "
            f"inductance {spec.l_m:g} H, dead time {spec.dead_time:g} s, output capacitance {spec.switch.c_oss:g} F.",
            "Switch currents are those of the whole position (channel, anti-parallel diode, output-capacitance and "
            "snubber branches).",
            (
                "Soft or hard turn-on is read from the drain-source voltage just before the gate edge "
                "(soft below 5 % of the blocking voltage)."
                if dead_time_modelled
                else "The netlist has no dead time, hence no commutation interval: soft or hard is decided from the "
                "current direction at the gate edge, a necessary condition only."
            ),
            "Capacitor current: bridge DC-side current minus the source or load current; for a stiff voltage-source "
            "port, the alternating part of the bridge current.",
            "Behavioural device models with datasheet-sourced or assumed parameters; no manufacturer SPICE model.",
        ],
        [dataset_artifact],
    )

    # ---- switch positions
    vg_half = spec.switch.gate_voltage / 2
    edge_margin = 2 * spec.t_max
    edge_slack = 0.25 * spec.switch.gate_rise_fall if spec.switch.gate_rise_fall > 0 else 1e-9 * T
    i_scale = max(float(np.max(np.abs(channel(f"i_{s}")))) for s in SWITCHES)
    threshold = current_threshold * i_scale
    edges: dict[str, dict[str, np.ndarray]] = {}
    for s in SWITCHES:
        crossing = {kind: threshold_crossings(t_all, ds.get(f"g_{s}"), vg_half, kind) for kind in ("rising", "falling")}
        # A gate edge of the ideal model sits exactly on the window boundary (t = 0 is the rising edge of v_ab).
        # Its crossing time is interpolated and may fall a rounding error to either side, so the window for
        # edges is opened a fraction of the gate edge time early: the edge at the start is counted once, the
        # same edge one window later not at all.
        edges[s] = {kind: x[(x >= t0 - edge_slack) & (x < t1 - edge_slack)] for kind, x in crossing.items()}
    complement = {s: next(o for o in SWITCHES if o != s and LEG_OF[o] == LEG_OF[s]) for s in SWITCHES}

    switch_classes = {}
    for s in SWITCHES:
        i, gate, v_ds = channel(f"i_{s}"), channel(f"g_{s}"), channel(f"v_ds_{s}")
        blocking = float(np.max(v_ds))
        intervals = []
        for k in range(len(time) - 1):
            if time[k + 1] > time[k] and max(abs(i[k]), abs(i[k + 1])) > threshold:
                state = "on" if 0.5 * (gate[k] + gate[k + 1]) > vg_half else "off"
                intervals.append(
                    core.ConductionInterval(float(time[k]), float(time[k + 1]), float(i[k]), float(i[k + 1]), state)
                )
        events = []
        on, off = edges[s]["rising"], edges[s]["falling"]
        other = complement[s]

        def position_current(instants: np.ndarray, s: str = s, other: str = other) -> np.ndarray:
            # i_this - i_complement is the current the leg exchanges with the AC side, signed as this position
            # carries it. It is continuous through the commutation, so its value at the gate edge is the current
            # the position takes over (turn-on) or gives up (turn-off), without choosing a sampling offset.
            return at(f"i_{s}", instants) - at(f"i_{other}", instants)

        i_on, v_before_on = position_current(on), at(f"v_ds_{s}", on - edge_margin)
        i_off, v_after_off = position_current(off), at(f"v_ds_{s}", off + 4 * spec.t_max)
        for k, t in enumerate(on):
            if dead_time_modelled:
                soft = v_before_on[k] < 0.05 * blocking
            else:
                soft = i_on[k] <= threshold
            voltage = min(max(float(v_before_on[k]), 0.0), blocking) if dead_time_modelled else blocking
            events.append(
                core.SwitchingEvent(
                    max(float(t - t0), 0.0), "turn_on", voltage, float(i_on[k]), "soft" if soft else "hard"
                )
            )
        for k, t in enumerate(off):
            hard = i_off[k] > threshold
            voltage = min(max(float(v_after_off[k]), 0.0), blocking)
            events.append(
                core.SwitchingEvent(
                    max(float(t - t0), 0.0), "turn_off", voltage, float(i_off[k]), "hard" if hard else "soft"
                )
            )
        other_on = edges[other]["rising"]
        i_before = position_current(other_on)
        v_after = at(f"v_ds_{s}", other_on + 4 * spec.t_max)
        for k, t in enumerate(other_on):
            if i_before[k] < -threshold:  # still conducting in reverse when the complementary switch turns on
                voltage = min(max(float(v_after[k]), 0.0), blocking)
                events.append(
                    core.SwitchingEvent(
                        max(float(t - t0), 0.0), "reverse_recovery", voltage, float(i_before[k]), "hard"
                    )
                )
        order = {"turn_on": 0, "turn_off": 1, "reverse_recovery": 2}
        switch_classes[f"class.{s.lower()}"] = core.SwitchStress(
            f"class.{s.lower()}",
            span,
            blocking,
            tuple(intervals),
            tuple(sorted(events, key=lambda e: (e.time, order[e.kind]))),
            "voltage_waveform" if dead_time_modelled else "current_direction",
            prov,
            f"{_SWITCH_TEXT[s]} ({'high' if s in HIGH_SIDE else 'low'} side), from channels i_{s}, g_{s}, v_ds_{s}.",
        )

    # ---- magnetics
    i_l, i_s, i_m = channel("i_L"), channel("i_s"), channel("i_m")
    magnetic_classes = {
        "class.series-inductor": core.MagneticStress(
            "class.series-inductor",
            span,
            {"winding.series-inductor": waveform(i_l, "A")},
            "winding.series-inductor",
            flux_linkage(channel("v_L")),
            float(np.sum(0.5 * (i_l[1:] + i_l[:-1]) * np.diff(time)) / span),
            prov,
            description="Flux linkage from the voltage across the external series inductor (channel v_L).",
        ),
        "class.transformer": core.MagneticStress(
            "class.transformer",
            span,
            {
                "winding.primary": waveform(i_l, "A", "Into the dotted terminal."),
                "winding.secondary": waveform(i_s, "A", "Out of the dotted terminal."),
            },
            "winding.primary",
            flux_linkage(channel("v_tp")),
            float(np.sum(0.5 * (i_m[1:] + i_m[:-1]) * np.diff(time)) / span),
            prov,
            description="Flux linkage from the primary winding voltage (channel v_tp); bias from the mean of i_m.",
        ),
    }

    # ---- capacitors
    def mean(values: np.ndarray) -> float:
        return float(np.sum(0.5 * (values[1:] + values[:-1]) * np.diff(time)) / span)

    bridge1, bridge2 = channel("i_bridge1"), channel("i_bridge2")
    has_link1 = spec.dc_link1.capacitance > 0 or spec.dc_link1.local_decoupling_capacitance > 0
    has_port2 = spec.port2.type == "rc_load" or spec.dc_link2.capacitance > 0
    cap1 = (channel("i_dc1") if has_link1 else np.full_like(bridge1, mean(bridge1))) - bridge1
    load2 = channel("i_dc2") if spec.port2.type == "rc_load" else np.full_like(bridge2, mean(bridge2))
    cap2 = bridge2 - load2
    capacitance1 = spec.dc_link1.capacitance + spec.dc_link1.local_decoupling_capacitance
    capacitance2 = (
        spec.port2.capacitance + spec.port2.local_decoupling_capacitance
        if spec.port2.type == "rc_load"
        else spec.dc_link2.capacitance + spec.dc_link2.local_decoupling_capacitance
    )
    v1, v2 = channel("v_dc1"), channel("v_dc2")
    capacitor_classes = {
        "class.port1-capacitor": core.CapacitorStress(
            "class.port1-capacitor",
            span,
            mean(v1),
            waveform(cap1 - mean(cap1), "A", "Into the positive terminal."),
            (),
            float(np.max(v1) - np.min(v1)) if has_link1 else None,
            prov,
            description=(
                "Capacitor bank at the port-1 bridge (bulk and local decoupling together): source current minus "
                "bridge current."
                if has_link1
                else "Stiff voltage-source port: the alternating part of the bridge current."
            ),
        ),
        "class.port2-capacitor": core.CapacitorStress(
            "class.port2-capacitor",
            span,
            mean(v2),
            waveform(cap2 - mean(cap2), "A", "Into the positive terminal."),
            (),
            float(np.max(v2) - np.min(v2)) if has_port2 else None,
            prov,
            description=(
                "Capacitor bank at the port-2 bridge (bulk and local decoupling together): bridge current minus "
                "load current."
                if has_port2
                else "Stiff voltage-source port: the alternating part of the bridge current."
            ),
        ),
    }

    switch_slots, magnetic_slots, capacitor_slots = slots(T, n, spec.l_total_primary, spec.l_m, True)
    capacitor_slots = tuple(
        core.Slot(slot.id, "capacitor", slot.symmetry_class, description=slot.description, capacitance=c or None)
        for slot, c in zip(
            capacitor_slots, (capacitance1 if has_link1 else 0.0, capacitance2 if has_port2 else 0.0), strict=True
        )
    )
    ports = summary["ports"]
    p2 = ports["port2"]["power_avg"]["value"]
    name = identifier or f"stress.dab-simulated-level{spec.level}"
    return core.ComponentStress(
        id=name,
        topology=TOPOLOGY,
        operating_point=_operating_point(
            name.replace("stress.", "operating-point.", 1),
            ports["port1"]["voltage_avg"]["value"],
            ports["port2"]["voltage_avg"]["value"],
            p2,
            spec.f_sw,
            f"Operating point of the executed run {spec.name} (phase shift {spec.phi_deg:g} deg): voltages and "
            "output power are the simulated averages; not a measurement.",
        ),
        provenance=prov,
        period=span,
        switching_periods=count,
        periodic=True,
        switch_slots=switch_slots,
        magnetic_slots=magnetic_slots,
        capacitor_slots=capacitor_slots,
        switch_classes=switch_classes,
        magnetic_classes=magnetic_classes,
        capacitor_classes=capacitor_classes,
        description=f"Executed ngspice run of the DAB switching circuit, Level {spec.level}, reduced to Component "
        "Stress. A simulation result, not a measurement.",
    )


def _sha256(path: Path) -> str:
    import hashlib

    return hashlib.sha256(path.read_bytes()).hexdigest()
