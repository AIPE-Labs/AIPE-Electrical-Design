"""Reduction of sampled waveforms to Component Stress records, on synthetic samples (needs the sim and core extras)."""

from __future__ import annotations

import aipe_core
import numpy as np
import pytest

from aipe_electrical import stress as generic
from aipe_electrical.stress_reduction import SampledWindow, linear_breakpoints, switch_position_stress


class Samples:
    """The two things the reduction needs of a waveform dataset: ``time`` and ``get``."""

    def __init__(self, time, **channels):
        self.time = np.asarray(time, dtype=float)
        self._channels = {name: np.asarray(values, dtype=float) for name, values in channels.items()}

    def get(self, name):
        return self._channels[name]


def test_breakpoints_keep_the_corners_of_a_piecewise_linear_signal():
    t = np.linspace(0.0, 4.0, 401)
    x = np.interp(t, [0, 1, 2, 4], [0, 2, -1, -1])
    kept = linear_breakpoints(t, x, 1e-9)
    assert list(np.round(t[kept], 6)) == [0.0, 1.0, 2.0, 4.0]
    assert len(linear_breakpoints(t, x, 0.0)) == len(t)


def test_every_dropped_sample_is_within_the_tolerance_and_forced_samples_stay():
    t = np.linspace(0.0, 1.0, 2001)
    x = np.sin(2 * np.pi * t)
    forced = np.zeros(len(t), dtype=bool)
    forced[777] = True
    kept = linear_breakpoints(t, x, 1e-3, forced)
    assert 777 in kept and 10 < len(kept) < 200
    assert np.max(np.abs(np.interp(t, t[kept], x[kept]) - x)) <= 1e-3 + 1e-12


def test_window_is_rebased_and_interpolates_its_ends():
    data = Samples([0.0, 1.0, 2.0, 3.0], x=[0.0, 10.0, 20.0, 30.0])
    window = SampledWindow(data, 0.5, 2.5)
    assert list(window.time) == [0.0, 0.5, 1.5, 2.0] and list(window.channel("x")) == [5.0, 10.0, 20.0, 25.0]
    assert window.mean(window.channel("x")) == pytest.approx(15.0)
    assert list(window.at("x", np.array([0.25, 2.75]))) == [2.5, 27.5]
    waveform = SampledWindow(data, 0.5, 2.5, 1e-6).waveform(window.channel("x"), "A")
    assert waveform.time == (0.0, 2.0) and waveform.values == (5.0, 25.0)
    with pytest.raises(ValueError):
        SampledWindow(data, 1.0, 1.0)


def test_flux_linkage_has_zero_mean_and_removes_a_residual_drift():
    t = np.linspace(0.0, 1.0, 1001)
    data = Samples(t, v=np.where(t < 0.5, 1.0, -1.0) + 0.01)
    window = SampledWindow(data, 0.0, 1.0)
    flux = window.flux_linkage(window.channel("v"))
    values = np.array(flux.values)
    assert flux.unit == "V*s" and values[0] == pytest.approx(values[-1], abs=1e-9)
    assert np.max(values) - np.min(values) == pytest.approx(0.5, rel=5e-3)
    assert flux.mean() == pytest.approx(0.0, abs=1e-9)


def _half_bridge(load_current: float):
    """One leg, two switching periods of 1 s: the high side is on for the first half of each period."""
    t = np.linspace(0.0, 2.0, 4001)
    high_on = (t % 1.0) < 0.5
    edge = 1e-3
    gate_high = np.clip(np.minimum((t % 1.0) / edge, (0.5 - (t % 1.0)) / edge + 1.0), 0.0, 1.0) * 15.0
    gate_low = np.clip(np.minimum(((t - 0.5) % 1.0) / edge, (0.5 - ((t - 0.5) % 1.0)) / edge + 1.0), 0.0, 1.0) * 15.0
    return Samples(
        t,
        i_high=np.where(high_on, load_current, 0.0),
        i_low=np.where(high_on, 0.0, -load_current),
        g_high=gate_high,
        g_low=gate_low,
        v_high=np.where(high_on, 0.0, 100.0),
        v_low=np.where(high_on, 100.0, 0.0),
    )


def _position(data, name, other):
    window = SampledWindow(data, 0.25, 1.25, 1e-6)
    return switch_position_stress(
        window,
        f"class.{name}",
        current=f"i_{name}",
        gate=f"g_{name}",
        v_ds=f"v_{name}",
        complement_current=f"i_{other}",
        complement_gate=f"g_{other}",
        gate_level=7.5,
        current_threshold=1e-3,
        edge_slack=1e-6,
        settle_time=5e-3,
        read_voltage_waveform=False,
        provenance=generic.provenance("simulated", "ideal_switching", "synthetic half bridge", [], []),
    )


def test_forward_conducting_position_switches_hard_and_its_complement_recovers():
    data = _half_bridge(10.0)
    high, low = _position(data, "high", "low"), _position(data, "low", "high")
    assert isinstance(high, aipe_core.SwitchStress) and high.blocking_voltage == 100.0
    assert [(e.kind, e.commutation) for e in high.events] == [("turn_off", "hard"), ("turn_on", "hard")]
    assert [e.current for e in high.events] == pytest.approx([10.0, 10.0], abs=0.05)
    assert sum(i.t_end - i.t_start for i in high.intervals) == pytest.approx(0.5, abs=2e-3)
    # the low side carries the load current in reverse (its diode): soft edges and one reverse recovery
    kinds = sorted((e.kind, e.commutation) for e in low.events)
    assert kinds == [("reverse_recovery", "hard"), ("turn_off", "soft"), ("turn_on", "soft")]
    assert all(i.i_start <= 0 and i.i_end <= 0 for i in low.intervals) and min(i.i_end for i in low.intervals) < -9
    assert high.commutation_basis == "current_direction"


def test_an_edge_on_the_window_boundary_is_counted_once():
    data = _half_bridge(10.0)
    for t0 in (0.0, 1e-9, 0.5, 1.0 - 1e-9):
        window = SampledWindow(data, t0, t0 + 1.0)
        edges = window.gate_edges("g_high", 7.5, 2e-3)
        assert (len(edges["rising"]), len(edges["falling"])) == (1, 1), t0
