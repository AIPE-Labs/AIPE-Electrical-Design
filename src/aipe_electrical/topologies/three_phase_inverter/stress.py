"""Component Stress of the three-phase two-level inverter: from the switched model and from an executed run.

Slots (the same in every document, so that a consumer reads them alike and they can be compared):

=================================================  ==========================================================
``switch.a-high`` .. ``switch.c-low``               the six switch positions, currents positive forward
``magnetic.phase-inductor-a`` .. ``-c``             one inductor per phase, winding ``winding.phase-inductor``,
                                                    current positive out of the bridge
``capacitor.dc-link``                               the DC-link capacitor bank
=================================================  ==========================================================

The timeline is one fundamental period holding ``pulses`` switching periods; ``t = 0`` is the start of
a carrier period and the instant at which the phase-a reference has the angle of the operating point
(see :mod:`aipe_electrical.topologies.three_phase_inverter.spwm`).

:func:`analytical_stress`
    From the switched ideal model. For a pulse number that is an odd multiple of three all six
    positions are one symmetry class with time shifts of thirds and halves of the fundamental period,
    and the three inductors one class; otherwise every position and inductor is its own class.
:func:`analytical_stress_set`
    Rated and partial-load points with roles.
:func:`simulated_stress`
    Reduction of the waveform dataset of an executed ngspice run (needs the ``sim`` extra).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from aipe_electrical import stress as generic
from aipe_electrical.topologies.three_phase_inverter import spwm

__all__ = [
    "INDUCTOR_CLASS",
    "SWITCH_CLASS",
    "TOPOLOGY",
    "analytical_stress",
    "analytical_stress_set",
    "default_design_points",
    "simulated_stress",
    "slots",
]

TOPOLOGY = "three-phase-two-level-inverter"
SWITCH_CLASS = "class.bridge-switch"
INDUCTOR_CLASS = "class.phase-inductor"
CAPACITOR_CLASS = "class.dc-link-capacitor"
SIDES = ("high", "low")


def switch_slot_id(phase: int, side: str) -> str:
    return f"switch.{spwm.PHASES[phase]}-{side}"


def slots(period: float, l_phase: float | None, symmetric: bool, capacitance: float | None = None):
    """The inverter's slots as ``(switch_slots, magnetic_slots, capacitor_slots)`` of ``aipe_core.Slot``.

    ``symmetric`` (pulse number an odd multiple of three, ideal model): one switch class and one inductor
    class, phase b and c shifted by one and two thirds of the period, a low side by half a period more.
    Otherwise one class per position and per inductor, without shifts.
    """
    core = generic.require_core()
    third = period / 3
    switch_slots = []
    for side in SIDES:
        for phase, name in enumerate(spwm.PHASES):
            if symmetric:
                shift = (phase * third + (period / 2 if side == "low" else 0.0)) % period
                symmetry_class = SWITCH_CLASS
            else:
                shift, symmetry_class = 0.0, f"class.switch-{name}-{side}"
            switch_slots.append(
                core.Slot(
                    switch_slot_id(phase, side),
                    "switch",
                    symmetry_class,
                    shift,
                    "bridge",
                    f"Phase {name.upper()}, {side} side",
                )
            )
    magnetic_slots = tuple(
        core.Slot(
            f"magnetic.phase-inductor-{name}",
            "magnetic",
            INDUCTOR_CLASS if symmetric else f"class.phase-inductor-{name}",
            phase * third if symmetric else 0.0,
            description=f"Phase {name.upper()} filter inductor",
            kind="inductor",
            windings=(core.Winding("winding.phase-inductor"),),
            inductance=l_phase,
        )
        for phase, name in enumerate(spwm.PHASES)
    )
    capacitor_slots = (
        core.Slot(
            "capacitor.dc-link",
            "capacitor",
            CAPACITOR_CLASS,
            description="DC-link capacitor bank",
            capacitance=capacitance,
        ),
    )
    return tuple(switch_slots), magnetic_slots, capacitor_slots


def _operating_point(identifier: str, op: spwm.SpwmOperatingPoint, power: float, v_dc: float, description: str):
    """Core operating point of an inverter: AC output described by frequency, phase count and displacement."""
    core = generic.require_core()
    if power < 0:
        description += " Power flows from the AC side to the DC link (rectifier operation); the magnitude is given."
    return core.OperatingPoint(
        identifier,
        input_voltage=v_dc,
        output_voltage=op.v_ll_rms,
        output_power=abs(power),
        switching_frequency=op.f_sw,
        output_frequency=op.f_out,
        output_phase_count=3,
        displacement_angle=op.displacement_angle,
        description=description,
    )


def _tag(op: spwm.SpwmOperatingPoint) -> str:
    p = round(op.power)
    return f"{'rectifier-' if p < 0 else ''}{abs(p)}w"


def analytical_stress(
    op: spwm.SpwmOperatingPoint,
    identifier: str | None = None,
    description: str | None = None,
    solution: spwm.SwitchedSolution | None = None,
):
    """``aipe_core.ComponentStress`` of one operating point from the switched ideal model.

    Conduction intervals are the linear pieces of the phase current inside each gate-on window; the
    events are the gate edges with the phase current at that instant, soft or hard decided from the
    current direction (``commutation_basis = "current_direction"``; with an ideal switch there is
    nothing else to decide it from). A turn-off while the position conducts in reverse is followed by
    a reverse-recovery event, because the complementary switch then turns on into that current. The
    DC link is stiff: the capacitor carries the alternating part of the bridge input current.
    """
    core = generic.require_core()
    solution = solution or spwm.solve(op)
    T = op.period
    name = identifier or f"stress.inverter-spwm-{_tag(op)}"
    report = spwm.analyse(op, solution)
    prov = generic.provenance(
        "analytical",
        "ideal_switching",
        spwm.MODEL_ID,
        [
            *report["assumptions"],
            f"Modulation index {op.modulation_index:.4f} (phase amplitude over half the DC-link voltage); "
            f"{op.l_phase:g} H per phase.",
            "Soft commutation is decided from the current direction only; it is a necessary condition, "
            "not a verification. Dead time and output capacitance are not modelled.",
        ],
    )

    def switch_record(symmetry_class: str, phase: int, side: str):
        windows = (
            spwm.high_side_current_windows(solution, phase)
            if side == "high"
            else spwm.low_side_current_windows(solution, phase)
        )
        sign = "the phase current (positive out of the bridge)" if side == "high" else "minus the phase current"
        return generic.ideal_switch_stress(
            symmetry_class,
            T,
            op.v_dc,
            windows,
            prov,
            f"Phase {spwm.PHASES[phase].upper()} {side} side: carries {sign} while its gate is on.",
        )

    def inductor_record(symmetry_class: str, phase: int):
        points = solution.phase_current(phase)
        pieces = [(t0, i0, t1, i1) for (t0, i0), (t1, i1) in zip(points[:-1], points[1:], strict=True)]
        return core.MagneticStress(
            symmetry_class,
            T,
            {"winding.phase-inductor": generic.to_waveform(pieces, "A", T, "Out of the bridge.")},
            "winding.phase-inductor",
            generic.to_waveform(
                [(t0, op.l_phase * a, t1, op.l_phase * b) for t0, a, t1, b in pieces],
                "V*s",
                T,
                "Linear inductor: L times the current.",
            ),
            0.0,
            prov,
        )

    switch_slots, magnetic_slots, capacitor_slots = slots(T, op.l_phase, op.symmetric)
    if op.symmetric:
        switch_classes = {SWITCH_CLASS: switch_record(SWITCH_CLASS, 0, "high")}
        magnetic_classes = {INDUCTOR_CLASS: inductor_record(INDUCTOR_CLASS, 0)}
    else:
        switch_classes = {
            slot.symmetry_class: switch_record(slot.symmetry_class, phase, side)
            for slot, (side, phase) in zip(switch_slots, [(s, p) for s in SIDES for p in range(3)], strict=True)
        }
        magnetic_classes = {
            slot.symmetry_class: inductor_record(slot.symmetry_class, phase)
            for phase, slot in enumerate(magnetic_slots)
        }
    link = spwm.dc_link_current(solution)
    link_mean = sum(0.5 * (a + b) * (t1 - t0) for t0, a, t1, b in link) / T
    capacitor = [(t0, link_mean - a, t1, link_mean - b) for t0, a, t1, b in link]
    return core.ComponentStress(
        id=name,
        topology=TOPOLOGY,
        operating_point=_operating_point(
            name.replace("stress.", "operating-point.", 1),
            op,
            op.power,
            op.v_dc,
            f"{abs(op.power) / 1e3:g} kW into a {op.v_ll_rms:g} V, {op.f_out:g} Hz three-phase source at power factor "
            f"{op.power_factor:.3g} {'lagging' if op.displacement_angle >= 0 else 'leading'}; not a measurement.",
        ),
        provenance=prov,
        period=T,
        switching_periods=op.pulses,
        periodic=True,
        switch_slots=switch_slots,
        magnetic_slots=magnetic_slots,
        capacitor_slots=capacitor_slots,
        switch_classes=switch_classes,
        magnetic_classes=magnetic_classes,
        capacitor_classes={
            CAPACITOR_CLASS: core.CapacitorStress(
                CAPACITOR_CLASS,
                T,
                op.v_dc,
                generic.to_waveform(capacitor, "A", T, "Into the positive terminal."),
                (),
                None,
                prov,
            )
        },
        description=description
        or "Ideal-switch model of a three-phase two-level inverter with sine-triangle PWM (analytical). "
        "Not a simulation or measurement result.",
    )


def default_design_points(rated: spwm.SpwmOperatingPoint) -> list[dict[str, Any]]:
    """Rated power and half and one-fifth load at the rated power factor, derived from the rated point.

    No voltage corner and no weights: neither a DC-link or grid voltage range nor a mission profile is
    part of the specification held here. Pass your own points to add them.
    """

    def at(fraction: float) -> spwm.SpwmOperatingPoint:
        return spwm.SpwmOperatingPoint(
            rated.v_dc,
            rated.v_ll_rms,
            rated.f_out,
            rated.pulses,
            fraction * rated.power,
            rated.displacement_angle,
            rated.l_phase,
        )

    return [
        {"id": "member.rated", "role": "rated", "op": rated, "description": "Rated power"},
        {"id": "member.half-load", "role": "partial_load", "op": at(0.5), "description": "Half load"},
        {"id": "member.fifth-load", "role": "partial_load", "op": at(0.2), "description": "One-fifth load"},
    ]


def analytical_stress_set(
    rated: spwm.SpwmOperatingPoint,
    points: Sequence[dict[str, Any]] | None = None,
    identifier: str = "stress-set.inverter-spwm",
    weight_basis: str | None = None,
    as_files: bool = False,
):
    """``aipe_core.StressSet`` of analytical documents; see :func:`default_design_points` for the default."""
    return generic.stress_set(
        identifier,
        points if points is not None else default_design_points(rated),
        lambda point, name: analytical_stress(point["op"], name),
        "stress.inverter-spwm",
        "Three-phase two-level inverter, sine-triangle PWM: analytical Component Stress at the design's operating points.",
        weight_basis,
        as_files,
    )


# ------------------------------------------------------------------ simulated


def simulated_stress(
    run_dir,
    identifier: str | None = None,
    current_threshold: float = 1e-4,
    linear_tolerance: float = 1e-4,
):
    """``aipe_core.ComponentStress`` reduced from the waveform dataset of an executed inverter run.

    ``run_dir`` is a directory written by
    :func:`aipe_electrical.topologies.three_phase_inverter.run.run_inverter`. The document covers the
    last simulated fundamental period, which the run's summary has checked against the period before.
    Raises ``ValueError`` when the run is not a valid periodic steady state.

    One class per switch position and per inductor, without time shifts: nothing is assumed symmetric.
    The reduction is the shared one (:mod:`aipe_electrical.stress_reduction`): conduction intervals
    from the samples, events at the gate edges with the leg current at the edge, a reverse-recovery
    event where the leg current is still reverse for a position when its complement turns on, soft or
    hard from the current direction because the netlist has no dead time.

    A fundamental period holds some 45 000 solver samples, a hundred times more than the waveform has
    corners. Runs of samples that lie within ``linear_tolerance`` (relative to the channel's largest
    magnitude) of a straight line are merged; ``0`` keeps every sample. The switching events are not
    touched. The DC-link capacitor carries the alternating part of the bridge input current (dataset
    channel ``i_bridge``): the DC link of the netlist is a stiff source.
    """
    import numpy as np

    from aipe_electrical.stress_reduction import SampledWindow, switch_position_stress
    from aipe_electrical.topologies.three_phase_inverter.netlist import COMPLEMENT, HIGH_SIDE, PHASES, SWITCHES
    from aipe_electrical.topologies.three_phase_inverter.run import load_run

    core = generic.require_core()
    spec, summary, run, ds = load_run(run_dir)
    if not summary.get("valid"):
        reason = summary.get("steady_state", {}).get("reason", summary.get("status"))
        raise ValueError(f"the run in {run_dir} is not a valid periodic steady state ({reason}); no stress is derived")
    op = spec.operating_point()
    T = spec.period
    window = SampledWindow(ds, summary["window"]["t0"], summary["window"]["t1"], linear_tolerance)
    solver = summary.get("run", {}).get("solver")
    prov = generic.provenance(
        "simulated",
        "ideal_switching",
        f"ngspice transient of the generated three-phase inverter netlist with ideal elements (specification {spec.name})",
        [
            f"ngspice {solver}; netlist SHA-256 {summary.get('run', {}).get('netlist_sha256')}; maximum step "
            f"T_sw/{spec.sim.max_step_fraction}.",
            f"Reduced from the last of {spec.sim.periods} simulated fundamental periods; t = 0 is the start of a "
            "carrier period.",
            (
                f"Runs of solver samples within {linear_tolerance:g} of the channel's largest magnitude of a straight "
                "line are merged into one piece; switching events are untouched."
                if linear_tolerance > 0
                else "Every solver sample is a breakpoint; nothing is merged."
            ),
            f"Stiff DC link; phase resistance {spec.r_phase:g} Ohm, switch on-resistance {spec.switch.r_on:g} Ohm; "
            f"{spec.l_phase:g} H per phase into a sinusoidal source in star (star point referenced through "
            f"{spec.neutral_resistance:g} Ohm).",
            "Gate edges at the switching instants of the sine-triangle modulator, no dead time: soft or hard is "
            "decided from the current direction at the gate edge, a necessary condition only.",
            "DC-link capacitor current: the alternating part of the bridge input current.",
            "Ideal SPICE primitives only; no device model.",
        ],
        [
            {
                "uri": "waveforms.h5",
                "media_type": "application/x-hdf5",
                "sha256": run.get("run", {}).get("dataset_file_sha256"),
                "role": "waveform-dataset",
                "description": f"aipe-waveform-dataset/0.1, content hash {ds.sha256()}",
            }
        ],
    )
    i_scale = max(float(np.max(np.abs(window.channel(f"i_{s}")))) for s in SWITCHES)
    names = {s: switch_slot_id(PHASES.index(s[0].lower()), "high" if s in HIGH_SIDE else "low") for s in SWITCHES}
    switch_classes = {}
    for s in SWITCHES:
        symmetry_class = f"class.switch-{names[s].split('.', 1)[1]}"
        switch_classes[symmetry_class] = switch_position_stress(
            window,
            symmetry_class,
            current=f"i_{s}",
            gate=f"g_{s}",
            v_ds=f"v_ds_{s}",
            complement_current=f"i_{COMPLEMENT[s]}",
            complement_gate=f"g_{COMPLEMENT[s]}",
            gate_level=spec.switch.gate_voltage / 2,
            current_threshold=current_threshold * i_scale,
            edge_slack=0.25 * spec.switch.gate_rise_fall,
            settle_time=4 * spec.t_max,
            read_voltage_waveform=False,
            provenance=prov,
            description=f"From channels i_{s}, g_{s}, v_ds_{s}.",
        )
    magnetic_classes = {}
    for name in PHASES:
        current = window.channel(f"i_{name}")
        symmetry_class = f"class.phase-inductor-{name}"
        magnetic_classes[symmetry_class] = core.MagneticStress(
            symmetry_class,
            window.span,
            {"winding.phase-inductor": window.waveform(current, "A", "Out of the bridge.")},
            "winding.phase-inductor",
            window.flux_linkage(
                window.channel(f"v_L{name}"), "Running integral of the inductor voltage (channel v_L)."
            ),
            window.mean(current),
            prov,
        )
    bridge = window.channel("i_bridge")
    capacitor = window.mean(bridge) - bridge
    switch_slots, magnetic_slots, capacitor_slots = slots(T, spec.l_phase, False)
    switch_slots = tuple(
        core.Slot(slot.id, "switch", f"class.switch-{slot.id.split('.', 1)[1]}", 0.0, slot.group, slot.description)
        for slot in switch_slots
    )
    name = identifier or "stress.inverter-simulated"
    return core.ComponentStress(
        id=name,
        topology=TOPOLOGY,
        operating_point=_operating_point(
            name.replace("stress.", "operating-point.", 1),
            op,
            summary["ac_side"]["power_avg"]["value"],
            summary["dc_link"]["voltage_avg"]["value"],
            f"Operating point of the executed run {spec.name}: output power is the simulated average delivered to "
            "the source; not a measurement.",
        ),
        provenance=prov,
        period=window.span,
        switching_periods=spec.pulses,
        periodic=True,
        switch_slots=switch_slots,
        magnetic_slots=magnetic_slots,
        capacitor_slots=capacitor_slots,
        switch_classes=switch_classes,
        magnetic_classes=magnetic_classes,
        capacitor_classes={
            CAPACITOR_CLASS: core.CapacitorStress(
                CAPACITOR_CLASS,
                window.span,
                summary["dc_link"]["voltage_avg"]["value"],
                window.waveform(capacitor - window.mean(capacitor), "A", "Into the positive terminal."),
                (),
                None,
                prov,
                description="Stiff DC link: the alternating part of the bridge input current.",
            )
        },
        description="Executed ngspice run of the three-phase two-level inverter with ideal elements, reduced to "
        "Component Stress. A simulation result, not a measurement.",
    )
