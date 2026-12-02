"""SPICE netlist fragments shared by the topologies' ngspice generators (standard library only).

Every element here is an ideal SPICE primitive with parameters given by the caller; no device
model file is read or written.
"""

from __future__ import annotations

from collections.abc import Sequence

__all__ = ["device_models", "fmt", "ideal_switch_position", "pwl_source", "solver_lines"]


def fmt(value: float) -> str:
    """A number as the generators write it: twelve significant digits, no trailing noise."""
    return f"{value:.12g}"


def ideal_switch_position(name: str, drain: str, source: str, gate_node: str) -> list[str]:
    """One switch position: 0 V current-sense source, voltage-controlled switch and anti-parallel diode.

    The sense source ``Vs<name>`` sits at the drain, so ``i(Vs<name>)`` is the current of the whole
    position, positive from drain to source. Uses the models ``swmod`` and ``dmod`` of :func:`device_models`.
    """
    sense = f"{drain}_{name.lower()}"
    # SPICE takes the element type from the first letter: the switch must start with S, the diode with D.
    switch = name if name.startswith("S") else f"S{name}"
    diode = f"D{name[1:]}" if name.startswith("S") else f"D{name}"
    return [
        f"Vs{name} {drain} {sense} DC 0",
        f"{switch} {sense} {source} {gate_node} 0 swmod",
        f"{diode} {source} {sense} dmod",
    ]


def device_models(
    r_on: float,
    r_off: float,
    gate_voltage: float,
    d_is: float,
    d_n: float,
    d_rs: float,
    d_cjo: float = 0.0,
) -> list[str]:
    """Model cards of the ideal switch (threshold at half the gate voltage, hysteresis a tenth of it) and diode."""
    vt, vh = gate_voltage / 2, gate_voltage / 10
    return [
        f".model swmod SW(Ron={fmt(r_on)} Roff={fmt(r_off)} Vt={fmt(vt)} Vh={fmt(vh)})",
        f".model dmod D(Is={fmt(d_is)} N={fmt(d_n)} Rs={fmt(d_rs)} Cjo={fmt(d_cjo)} Vj=0.7 M=0.5 Tt=0)",
    ]


def solver_lines(
    *,
    reltol: float,
    abstol: float,
    vntol: float,
    chgtol: float,
    method: str,
    maxord: int,
    t_max: float,
    t_stop: float,
    t_output_start: float,
    saved_vectors: Sequence[str],
) -> list[str]:
    """Options, the transient statement and the saved vectors.

    The transient always starts from stated initial conditions (``uic``): the DC operating point of
    a switching converter with static gate states shorts the inductors through milliohm paths and
    is physically meaningless.
    """
    return [
        f".options reltol={fmt(reltol)} abstol={fmt(abstol)} vntol={fmt(vntol)} "
        f"chgtol={fmt(chgtol)} method={method} maxord={maxord}",
        ".options itl4=200 noinit",
        f".tran {fmt(t_max)} {fmt(t_stop)} {fmt(t_output_start)} {fmt(t_max)} uic",
        ".save " + " ".join(saved_vectors),
    ]


def pwl_source(name: str, node: str, points: Sequence[tuple[float, float]], per_line: int = 6) -> list[str]:
    """A piecewise-linear voltage source from ``node`` to ground, written over continuation lines."""
    lines = [f"{name} {node} 0 PWL("]
    for k in range(0, len(points), per_line):
        chunk = " ".join(f"{t:.12g} {v:g}" for t, v in points[k : k + per_line])
        lines.append(f"+ {chunk}")
    lines.append("+ )")
    return lines
