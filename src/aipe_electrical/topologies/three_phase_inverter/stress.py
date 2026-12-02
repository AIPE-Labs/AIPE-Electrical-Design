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
