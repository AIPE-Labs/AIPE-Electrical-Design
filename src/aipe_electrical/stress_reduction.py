"""Reduction of sampled solver waveforms to Component Stress records: the part every topology shares.

A topology's ``simulated_stress`` chooses the window, names the dataset channels of its slots and
writes its provenance; this module turns the samples of that window into ``aipe_core`` records:

:class:`SampledWindow`
    A window ``[t0, t1]`` of a waveform dataset re-based to start at 0, with every solver sample a
    breakpoint and the boundary values interpolated. Gives channels, values at instants, Core
    waveforms, zero-mean flux linkages and gate edges.
:func:`switch_position_stress`
    Conduction intervals and switching events of one switch position from its current, gate and
    drain-source voltage, and the current of the complementary position of its leg.

Needs numpy and aipe-core (extras ``sim`` and ``core``).

Compression
-----------
A window that spans many switching periods holds far more samples than the waveform has corners.
With ``linear_tolerance > 0`` consecutive samples are merged while every one of them lies within
``linear_tolerance`` times the largest magnitude of the channel from the straight line through the
kept ends. This is a bound on the deviation of every dropped sample, stated in the provenance by
the caller; ``0`` keeps every sample. Switching events are never merged or dropped.
"""

from __future__ import annotations

import numpy as np

from aipe_electrical import stress as generic
from aipe_electrical.waveforms.metrics import threshold_crossings

__all__ = ["SampledWindow", "linear_breakpoints", "switch_position_stress"]


def linear_breakpoints(
    time: np.ndarray, values: np.ndarray, tolerance: float, keep: np.ndarray | None = None
) -> np.ndarray:
    """Indices of the samples to keep so that every dropped one is within ``tolerance`` of the line between
    its kept neighbours (greedy, one pass). ``keep`` marks samples that must stay. ``tolerance <= 0`` keeps all."""
    n = len(time)
    if tolerance <= 0 or n <= 2:
        return np.arange(n)
    forced = np.flatnonzero(keep) if keep is not None else np.array([], dtype=int)

    def fits(start: int, end: int) -> bool:
        span = time[end] - time[start]
        if span <= 0:
            return end == start + 1
        inner = slice(start + 1, end)
        line = values[start] + (values[end] - values[start]) * (time[inner] - time[start]) / span
        return bool(np.all(np.abs(values[inner] - line) <= tolerance))

    kept = [0]
    start = 0
    while start < n - 1:
        limit = n - 1
        later = forced[forced > start]
        if later.size:
            limit = int(later[0])
        # gallop to bracket the furthest sample that can end a straight piece from ``start``, then bisect
        good, step = start + 1, 1
        while good < limit:
            trial = min(good + step, limit)
            if fits(start, trial):
                good, step = trial, step * 2
            else:
                low, high = good, trial
                while high - low > 1:
                    middle = (low + high) // 2
                    if fits(start, middle):
                        low = middle
                    else:
                        high = middle
                good = low
                break
        kept.append(good)
        start = good
    return np.array(sorted(set(kept)))


class SampledWindow:
    """The samples of ``dataset`` between ``t0`` and ``t1``, on a time axis that starts at 0."""

    def __init__(self, dataset, t0: float, t1: float, linear_tolerance: float = 0.0, span: float | None = None):
        if t1 <= t0:
            raise ValueError("the window must have a positive length")
        self.dataset = dataset
        # ``span`` lets the caller give the exact length (a number of periods) instead of the rounded difference
        self.t0, self.t1, self.span = float(t0), float(t1), float(t1 - t0 if span is None else span)
        self.linear_tolerance = linear_tolerance
        self._t_all = dataset.time
        self._inside = (self._t_all > t0) & (self._t_all < t1)
        self.time = np.concatenate([[0.0], self._t_all[self._inside] - t0, [self.span]])

    def channel(self, name: str) -> np.ndarray:
        """Samples of a dataset channel in the window, with interpolated values at both ends."""
        x = self.dataset.get(name)
        return np.concatenate(
            [[np.interp(self.t0, self._t_all, x)], x[self._inside], [np.interp(self.t1, self._t_all, x)]]
        )

    def at(self, name: str, instants: np.ndarray) -> np.ndarray:
        """Channel values at absolute instants of the dataset's time axis (linear interpolation)."""
        return np.interp(instants, self._t_all, self.dataset.get(name))

    def mean(self, values: np.ndarray) -> float:
        return float(np.sum(0.5 * (values[1:] + values[:-1]) * np.diff(self.time)) / self.span)

    def waveform(self, values: np.ndarray, unit: str, description: str | None = None):
        """``aipe_core.Waveform`` of window samples (compressed when the window has a linear tolerance)."""
        core = generic.require_core()
        scale = float(np.max(np.abs(values))) if len(values) else 0.0
        index = linear_breakpoints(self.time, values, self.linear_tolerance * scale)
        return core.Waveform(
            tuple(float(t) for t in self.time[index]), tuple(float(v) for v in values[index]), unit, description
        )

    def flux_linkage(self, voltage: np.ndarray, description: str | None = None):
        """Zero-mean running integral of a winding voltage as a Core waveform (V*s).

        A residual mean voltage over the window would be a drift, not a flux swing: it is removed
        as a linear ramp before the mean of the integral is subtracted.
        """
        integral = np.concatenate([[0.0], np.cumsum(0.5 * (voltage[1:] + voltage[:-1]) * np.diff(self.time))])
        integral -= integral[-1] * self.time / self.span
        return self.waveform(integral - self.mean(integral), "V*s", description)

    def gate_edges(self, gate_channel: str, level: float, slack: float) -> dict[str, np.ndarray]:
        """Absolute instants of the rising and falling gate edges that belong to the window.

        An edge that sits on the window boundary may fall a rounding error to either side, so the
        window for edges opens ``slack`` early: an edge at the start is counted once, the same edge
        one window later not at all.
        """
        gate = self.dataset.get(gate_channel)
        edges = {}
        for kind in ("rising", "falling"):
            x = threshold_crossings(self._t_all, gate, level, kind)
            edges[kind] = x[(x >= self.t0 - slack) & (x < self.t1 - slack)]
        return edges


def switch_position_stress(
    window: SampledWindow,
    symmetry_class: str,
    *,
    current: str,
    gate: str,
    v_ds: str,
    complement_current: str,
    complement_gate: str,
    gate_level: float,
    current_threshold: float,
    edge_slack: float,
    settle_time: float,
    read_voltage_waveform: bool,
    provenance,
    description: str | None = None,
):
    """``aipe_core.SwitchStress`` of one switch position from the samples of a window.

    ``current``, ``gate`` and ``v_ds`` name the position's dataset channels, ``complement_*`` those of the
    other position of its leg. ``current_threshold`` (A) separates conduction from leakage;
    ``settle_time`` is the time after an edge at which the off-state voltage is read (a few solver steps).

    * Conduction: one interval per pair of consecutive samples in which the current exceeds the
      threshold, with the gate state of that interval; with a linear tolerance on the window, runs of
      samples on one straight line and in one gate state become one interval.
    * Events at the gate edges with the current the position takes over (turn-on) or gives up
      (turn-off): the leg current at the edge, ``i_this - i_complement``, which is continuous through
      the commutation, so no sampling offset has to be chosen.
    * A reverse-recovery event where the leg current is still reverse for the position when the
      complementary switch turns on.
    * ``read_voltage_waveform``: a model with dead time is read from the drain-source voltage just
      before the gate edge (soft below 5 % of the blocking voltage, ``commutation_basis =
      "voltage_waveform"``); without dead time there is no commutation interval to look at, so the
      current direction decides (``"current_direction"``), a necessary condition only.
    """
    core = generic.require_core()
    time, t0 = window.time, window.t0
    i, g, v = window.channel(current), window.channel(gate), window.channel(v_ds)
    blocking = float(np.max(v))

    conducting = np.maximum(np.abs(i[:-1]), np.abs(i[1:])) > current_threshold
    conducting &= np.diff(time) > 0
    gate_on = 0.5 * (g[:-1] + g[1:]) > gate_level
    intervals = []
    tolerance = window.linear_tolerance * float(np.max(np.abs(i))) if len(i) else 0.0
    k, n = 0, len(time) - 1
    while k < n:
        if not conducting[k]:
            k += 1
            continue
        end = k + 1  # the run of consecutive conducting segments in the same gate state
        while end < n and conducting[end] and gate_on[end] == gate_on[k]:
            end += 1
        index = k + linear_breakpoints(time[k : end + 1], i[k : end + 1], tolerance)
        state = "on" if gate_on[k] else "off"
        for a, b in zip(index[:-1], index[1:], strict=True):
            intervals.append(core.ConductionInterval(float(time[a]), float(time[b]), float(i[a]), float(i[b]), state))
        k = end

    def position_current(instants: np.ndarray) -> np.ndarray:
        return window.at(current, instants) - window.at(complement_current, instants)

    def clamp(value: float) -> float:
        return min(max(float(value), 0.0), blocking)

    edges = window.gate_edges(gate, gate_level, edge_slack)
    other_on = window.gate_edges(complement_gate, gate_level, edge_slack)["rising"]
    on, off = edges["rising"], edges["falling"]
    i_on, i_off, i_before = position_current(on), position_current(off), position_current(other_on)
    v_before_on = window.at(v_ds, on - settle_time / 2)
    v_after_off = window.at(v_ds, off + settle_time)
    v_after_other = window.at(v_ds, other_on + settle_time)
    events = []
    for j, t in enumerate(on):
        soft = v_before_on[j] < 0.05 * blocking if read_voltage_waveform else i_on[j] <= current_threshold
        voltage = clamp(v_before_on[j]) if read_voltage_waveform else blocking
        events.append(
            core.SwitchingEvent(max(float(t - t0), 0.0), "turn_on", voltage, float(i_on[j]), "soft" if soft else "hard")
        )
    for j, t in enumerate(off):
        hard = i_off[j] > current_threshold
        events.append(
            core.SwitchingEvent(
                max(float(t - t0), 0.0), "turn_off", clamp(v_after_off[j]), float(i_off[j]), "hard" if hard else "soft"
            )
        )
    for j, t in enumerate(other_on):
        if i_before[j] < -current_threshold:
            events.append(
                core.SwitchingEvent(
                    max(float(t - t0), 0.0), "reverse_recovery", clamp(v_after_other[j]), float(i_before[j]), "hard"
                )
            )
    order = {"turn_on": 0, "turn_off": 1, "reverse_recovery": 2}
    return core.SwitchStress(
        symmetry_class,
        window.span,
        blocking,
        tuple(intervals),
        tuple(sorted(events, key=lambda e: (e.time, order[e.kind]))),
        "voltage_waveform" if read_voltage_waveform else "current_direction",
        provenance,
        description,
    )
