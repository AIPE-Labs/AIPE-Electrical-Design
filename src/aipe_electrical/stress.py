"""Component Stress (AIPE-Core 0.2 contract): topology-independent helpers.

A topology unit builds an ``aipe_core.ComponentStress`` for one operating point, from its
analytical model and from an executed simulation; this module holds what every topology
shares: linear pieces to Core waveforms, the stress of an ideal switch position from its
gate-on windows, validation and writing, the scalars a consumer reads from a document and
the comparison of two documents on those scalars.

Needs ``aipe-core`` (extra ``core``); nothing here needs numpy. ``aipe_core`` is imported when
a function is called, so importing this module does not require it.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import Any

__all__ = [
    "CORE_REQUIREMENT",
    "PRODUCER_ID",
    "Piece",
    "compare_stress",
    "distinct_knots",
    "format_comparison",
    "ideal_switch_stress",
    "pieces_of",
    "require_core",
    "stress_scalars",
    "stress_set",
    "to_waveform",
    "wrap_pieces",
    "write_stress",
]

CORE_REQUIREMENT = "aipe-core[validation] @ git+https://github.com/AIPE-Labs/AIPE-Core@v0.2.0"
PRODUCER_ID = "aipe.electrical-design"
PRODUCER_NAME = "AIPE Electrical Design"

# One linear piece of a waveform: (t0, v0, t1, v1), the value moving linearly from v0 at t0 to v1 at t1.
Piece = tuple[float, float, float, float]


def require_core():
    """Import and return ``aipe_core``; a missing installation is reported with the fix."""
    try:
        import aipe_core
    except ModuleNotFoundError as exc:  # pragma: no cover - exercised through the CLI test
        raise ModuleNotFoundError(
            f'Component Stress needs aipe-core: pip install "aipe-electrical[core]" (that is: {CORE_REQUIREMENT})',
            name="aipe_core",
        ) from exc
    return aipe_core


def provenance(method: str, fidelity: str, model: str, assumptions: Iterable[str], artifacts: Iterable[dict] = ()):
    """``aipe_core.Provenance`` with this package as producer."""
    from aipe_electrical import __version__

    core = require_core()
    return core.Provenance(
        method, fidelity, PRODUCER_ID, __version__, model, tuple(assumptions), PRODUCER_NAME, tuple(artifacts)
    )


# ------------------------------------------------------------------ linear pieces


def distinct_knots(values: Iterable[float], period: float) -> list[float]:
    """Sorted knots with those closer than ``1e-12 * period`` to their predecessor removed (rounding twins)."""
    knots: list[float] = []
    for t in sorted(values):
        if not knots or t - knots[-1] > 1e-12 * period:
            knots.append(t)
    return knots


def pieces_of(
    value: Callable[[float], float], knots: Sequence[float], factor: Callable[[float], float] | None = None
) -> list[Piece]:
    """Linear pieces of ``factor(t) * value(t)`` between consecutive ``knots``.

    ``value`` must be continuous and linear between the knots; ``factor`` (default 1) must be
    constant between them and is evaluated at the middle of each piece, so that a sign change at
    a knot becomes a step. Zero-length pieces are dropped.
    """
    pieces: list[Piece] = []
    for t0, t1 in zip(knots[:-1], knots[1:], strict=True):
        if t1 <= t0:
            continue
        k = 1.0 if factor is None else factor((t0 + t1) / 2)
        pieces.append((t0, k * value(t0), t1, k * value(t1)))
    return pieces


def wrap_pieces(pieces: Iterable[Piece], period: float) -> list[Piece]:
    """Move pieces given on an extended time axis into ``[0, period]`` and sort them by time.

    A piece must not straddle a multiple of the period (make every multiple a knot).
    """
    wrapped = []
    for t0, v0, t1, v1 in pieces:
        shift = -period * ((t0 + t1) / 2 // period)
        wrapped.append((max(t0 + shift, 0.0), v0, min(t1 + shift, period), v1))
    return sorted(wrapped, key=lambda piece: piece[0])


def to_waveform(pieces: Sequence[Piece], unit: str, period: float, description: str | None = None):
    """``aipe_core.Waveform`` over ``[0, period]`` from linear pieces in time order; a jump becomes a step."""
    core = require_core()
    time: list[float] = []
    values: list[float] = []
    scale = max((max(abs(v0), abs(v1)) for _, v0, _, v1 in pieces), default=0.0)
    for t0, v0, t1, v1 in pieces:
        if t1 <= t0:
            continue
        if not time or abs(values[-1] - v0) > 1e-12 * scale:
            time.append(t0)
            values.append(v0)
        time.append(t1)
        values.append(v1)
    if not time:
        time, values = [0.0, period], [0.0, 0.0]
    time[0], time[-1] = 0.0, period
    return core.Waveform(tuple(time), tuple(values), unit, description)


# ------------------------------------------------------------------ ideal switch position


def ideal_switch_stress(
    symmetry_class: str,
    period: float,
    blocking_voltage: float,
    on_windows: Sequence[Sequence[Piece]],
    record_provenance,
    description: str | None = None,
):
    """Stress of an ideal switch position from its gate-on windows (``aipe_core.SwitchStress``).

    Each window is the list of linear current pieces (A, positive forward) of one gate-on time, in
    on-time order; a window may run past the period and is wrapped. Commutation is decided from the
    current direction, the only basis an ideal-switch model has: turning on into reverse or zero
    current is soft; turning off forward current is hard; turning off while reverse conducting costs
    nothing at the gate event, but the complementary switch then turns on hard and this position
    sees a reverse-recovery event. The record says so with ``commutation_basis = "current_direction"``:
    a necessary condition, not a ZVS guarantee.
    """
    core = require_core()
    intervals = []
    events = []
    for window in on_windows:
        window = [piece for piece in window if piece[2] > piece[0]]
        if not window:
            continue
        for t0, i0, t1, i1 in wrap_pieces(window, period):
            intervals.append(core.ConductionInterval(t0, t1, i0, i1))
        t_on, i_on, t_off, i_off = window[0][0], window[0][1], window[-1][2], window[-1][3]
        t_on, t_off = t_on % period, t_off % period
        events.append(core.SwitchingEvent(t_on, "turn_on", blocking_voltage, i_on, "hard" if i_on > 0 else "soft"))
        if i_off > 0:
            events.append(core.SwitchingEvent(t_off, "turn_off", blocking_voltage, i_off, "hard"))
        else:
            events.append(core.SwitchingEvent(t_off, "turn_off", blocking_voltage, i_off, "soft"))
            if i_off < 0:
                events.append(core.SwitchingEvent(t_off, "reverse_recovery", blocking_voltage, i_off, "hard"))
    return core.SwitchStress(
        symmetry_class,
        period,
        blocking_voltage,
        tuple(sorted(intervals, key=lambda x: x.t_start)),
        tuple(sorted(events, key=lambda e: e.time)),  # stable: turn_off stays before its reverse_recovery
        "current_direction",
        record_provenance,
        description,
    )


# ------------------------------------------------------------------ writing


def write_stress(stress, path: str | Path, validate: bool = True) -> Path:
    """Validate a ``ComponentStress`` or ``StressSet`` with Core's checker and write it with Core's ``dump``.

    Members of a set that carry a ``document`` reference are written next to the set file.
    Raises ``ValueError`` with Core's diagnostics when the document does not conform.
    """
    core = require_core()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    members = stress.members if isinstance(stress, core.StressSet) else ()
    for member in members:
        if member.document:
            write_stress(member.stress, path.parent / member.document["uri"], validate)
    if validate:
        document = stress.to_dict()
        if members:  # the set checker reads referenced members from disk; check the set itself embedded
            document = {
                **document,
                "members": [
                    {**{k: v for k, v in item.items() if k != "document"}, "stress": member.stress.to_dict()}
                    for item, member in zip(document["members"], members, strict=True)
                ],
            }
        diagnostics = core.validate(document)
        if diagnostics:
            raise ValueError("Component Stress does not conform to AIPE-Core: " + "; ".join(diagnostics[:10]))
    core.dump(stress, path)
    return path


def stress_set(
    identifier: str,
    points: Sequence[dict[str, Any]],
    build: Callable[[dict[str, Any], str], Any],
    document_id_prefix: str,
    description: str,
    weight_basis: str | None = None,
    as_files: bool = False,
):
    """``aipe_core.StressSet`` from design points, shared by the topologies.

    Each point has ``id`` (``member.<name>``), ``role`` and whatever ``build(point, document_id)`` needs to
    return its ``ComponentStress``; optional ``weight`` and ``description``. With ``as_files`` the members
    are references (``<name>.json`` next to the set file, written by :func:`write_stress`); otherwise they
    are embedded. A weight needs a ``weight_basis`` (``"time"`` or ``"energy"``).
    """
    core = require_core()
    members = []
    for point in points:
        suffix = point["id"].split(".", 1)[1]
        document = build(point, f"{document_id_prefix}-{suffix}")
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
    return core.StressSet(identifier, tuple(members), weight_basis, description)


# ------------------------------------------------------------------ what a consumer reads


def _event_groups(switch, switching_periods: int) -> dict[str, dict[str, Any]]:
    """Events of one switch position grouped by kind: count per switching period and mean values."""
    groups: dict[str, dict[str, Any]] = {}
    for kind in ("turn_on", "turn_off", "reverse_recovery"):
        events = switch.events_of(kind)
        if not events:
            continue
        groups[kind] = {
            "per_switching_period": len(events) / switching_periods,
            "current_mean": sum(e.current for e in events) / len(events),
            "voltage_mean": sum(e.voltage for e in events) / len(events),
            # What a switching-loss model that is linear in current sums up: the hard-switched current,
            # averaged over all events of the kind (a soft event counts as zero).
            "hard_current_abs_mean": sum(abs(e.current) for e in events if e.commutation == "hard") / len(events),
            "commutation": sorted({e.commutation for e in events}),
        }
    return groups


def stress_scalars(stress) -> dict[str, Any]:
    """The quantities a component-level consumer takes from a document, per slot.

    Switch positions (each with its class stress shifted to the slot): RMS, average and peak
    currents, blocking voltage, and per kind of event its rate, mean current, mean voltage, the mean
    hard-switched current (what a loss model linear in current sums up) and the commutation labels. Magnetics: RMS current per winding, flux-linkage swing, DC bias. Capacitors:
    RMS current and DC voltage. Everything is computed by Core's own methods.
    """
    switches = {}
    for slot, switch in stress.switches():
        switches[slot.id] = {
            "current_rms": switch.current_rms(),
            "current_avg": switch.current_avg(),
            "current_peak_forward": switch.current_peak_forward(),
            "current_peak_reverse": switch.current_peak_reverse(),
            "blocking_voltage": switch.blocking_voltage,
            "commutation_basis": switch.commutation_basis,
            "events": _event_groups(switch, stress.switching_periods),
        }
    magnetics = {}
    for slot, magnetic in stress.magnetics():
        magnetics[slot.id] = {
            "winding_current_rms": {name: wave.rms() for name, wave in magnetic.winding_currents.items()},
            "flux_linkage_peak_to_peak": magnetic.volt_seconds_peak_to_peak(),
            "dc_bias_current": magnetic.dc_bias_current,
        }
    capacitors = {}
    for slot, capacitor in stress.capacitors():
        capacitors[slot.id] = {"current_rms": capacitor.current_rms(), "voltage_dc": capacitor.voltage_dc}
    return {"switches": switches, "magnetics": magnetics, "capacitors": capacitors}


DEFAULT_COMPARISON_TOLERANCES = {
    "current_rms": 0.01,
    "current_avg": 0.01,
    "current_peak": 0.02,
    "blocking_voltage": 0.01,
    "event_current": 0.03,
    "event_voltage": 0.01,
    "winding_current_rms": 0.01,
    "flux_linkage_peak_to_peak": 0.01,
    "capacitor_current_rms": 0.01,
    "voltage_dc": 0.01,
}


def compare_stress(reference, other, tolerances: dict[str, float] | None = None) -> dict[str, Any]:
    """Compare two documents of the same design on the scalars of :func:`stress_scalars`.

    Slots are matched by id. Each row has the ``reference`` and ``other`` value, their difference,
    the difference relative to ``scale`` and the tolerance of its kind. ``scale`` is the reference
    value; for quantities that can be zero or small by design (averages, peaks in one direction,
    event currents, DC bias) it is at least the RMS current of the same slot, so that a small
    absolute deviation is not divided by nearly zero. Counts and commutation labels must be equal. The result has
    ``rows``, ``mismatches`` (structural differences) and ``all_within_tolerance``.
    """
    tol = {**DEFAULT_COMPARISON_TOLERANCES, **(tolerances or {})}
    a, b = stress_scalars(reference), stress_scalars(other)
    rows: list[dict[str, Any]] = []
    mismatches: list[str] = []

    def row(slot: str, quantity: str, unit: str, kind: str, x: float, y: float, scale: float | None = None) -> None:
        scale = abs(x) if scale is None else max(abs(x), abs(scale))
        relative = (y - x) / scale if scale > 0 else (0.0 if y == x else float("inf"))
        rows.append(
            {
                "slot": slot,
                "quantity": quantity,
                "unit": unit,
                "reference": x,
                "other": y,
                "difference": y - x,
                "relative_difference": relative,
                "tolerance_relative": tol[kind],
                "within_tolerance": abs(relative) <= tol[kind],
            }
        )

    for category in ("switches", "magnetics", "capacitors"):
        if set(a[category]) != set(b[category]):
            mismatches.append(f"{category}: slots differ: {sorted(set(a[category]) ^ set(b[category]))}")
    for slot in sorted(set(a["switches"]) & set(b["switches"])):
        x, y = a["switches"][slot], b["switches"][slot]
        rms = x["current_rms"]
        row(slot, "current_rms", "A", "current_rms", rms, y["current_rms"])
        row(slot, "current_avg", "A", "current_avg", x["current_avg"], y["current_avg"], rms)
        row(
            slot, "current_peak_forward", "A", "current_peak", x["current_peak_forward"], y["current_peak_forward"], rms
        )
        row(
            slot, "current_peak_reverse", "A", "current_peak", x["current_peak_reverse"], y["current_peak_reverse"], rms
        )
        row(slot, "blocking_voltage", "V", "blocking_voltage", x["blocking_voltage"], y["blocking_voltage"])
        if set(x["events"]) != set(y["events"]):
            mismatches.append(f"{slot}: event kinds differ: {sorted(x['events'])} / {sorted(y['events'])}")
        for kind in sorted(set(x["events"]) & set(y["events"])):
            ex, ey = x["events"][kind], y["events"][kind]
            if abs(ex["per_switching_period"] - ey["per_switching_period"]) > 1e-9:
                mismatches.append(f"{slot}: {kind} events per switching period differ")
            if ex["commutation"] != ey["commutation"]:
                mismatches.append(f"{slot}: {kind} commutation differs: {ex['commutation']} / {ey['commutation']}")
            row(slot, f"{kind} current", "A", "event_current", ex["current_mean"], ey["current_mean"], max(rms, 1e-12))
            row(slot, f"{kind} voltage", "V", "event_voltage", ex["voltage_mean"], ey["voltage_mean"])
            row(
                slot,
                f"{kind} hard-switched current",
                "A",
                "event_current",
                ex["hard_current_abs_mean"],
                ey["hard_current_abs_mean"],
                max(rms, 1e-12),
            )
    for slot in sorted(set(a["magnetics"]) & set(b["magnetics"])):
        x, y = a["magnetics"][slot], b["magnetics"][slot]
        if set(x["winding_current_rms"]) != set(y["winding_current_rms"]):
            mismatches.append(f"{slot}: windings differ")
        largest = max(x["winding_current_rms"].values(), default=0.0)
        for winding in sorted(set(x["winding_current_rms"]) & set(y["winding_current_rms"])):
            row(
                slot,
                f"{winding} current_rms",
                "A",
                "winding_current_rms",
                x["winding_current_rms"][winding],
                y["winding_current_rms"][winding],
            )
        row(
            slot,
            "flux_linkage_peak_to_peak",
            "V*s",
            "flux_linkage_peak_to_peak",
            x["flux_linkage_peak_to_peak"],
            y["flux_linkage_peak_to_peak"],
        )
        row(slot, "dc_bias_current", "A", "current_avg", x["dc_bias_current"], y["dc_bias_current"], largest)
    for slot in sorted(set(a["capacitors"]) & set(b["capacitors"])):
        x, y = a["capacitors"][slot], b["capacitors"][slot]
        row(slot, "current_rms", "A", "capacitor_current_rms", x["current_rms"], y["current_rms"])
        row(slot, "voltage_dc", "V", "voltage_dc", x["voltage_dc"], y["voltage_dc"])
    return {
        "reference": {"id": reference.id, "method": reference.provenance.method},
        "other": {"id": other.id, "method": other.provenance.method},
        "rows": rows,
        "mismatches": mismatches,
        "max_abs_relative_difference": max((abs(r["relative_difference"]) for r in rows), default=0.0),
        "all_within_tolerance": not mismatches and all(r["within_tolerance"] for r in rows),
    }


def format_comparison(comparison: dict[str, Any]) -> str:
    """Markdown table of a :func:`compare_stress` result."""
    ref, other = comparison["reference"]["method"], comparison["other"]["method"]
    lines = [
        f"| slot | quantity | unit | {ref} | {other} | difference | difference (%) | tolerance (%) | within |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for r in comparison["rows"]:
        lines.append(
            f"| {r['slot']} | {r['quantity']} | {r['unit']} | {r['reference']:.6g} | {r['other']:.6g} | "
            f"{r['difference']:+.4g} | {r['relative_difference'] * 100:+.3f} | {r['tolerance_relative'] * 100:g} | "
            f"{'yes' if r['within_tolerance'] else 'no'} |"
        )
    for text in comparison["mismatches"]:
        lines.append(f"\nMISMATCH: {text}")
    return "\n".join(lines) + "\n"
