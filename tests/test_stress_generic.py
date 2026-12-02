"""Topology-independent Component Stress helpers (aipe_electrical.stress); needs aipe-core, not numpy."""

from __future__ import annotations

import aipe_core
import pytest

from aipe_electrical import __version__
from aipe_electrical import stress as g

T = 10e-6
PROV = g.provenance("analytical", "ideal_switching", "test model", ["an assumption"])


def test_provenance_names_this_package():
    assert (PROV.producer_id, PROV.producer_version) == ("aipe.electrical-design", __version__)
    assert PROV.to_dict()["producer"]["name"] == "AIPE Electrical Design"


def test_pieces_of_makes_a_step_where_the_factor_changes_sign():
    pieces = g.pieces_of(lambda t: 2.0 + t, [0.0, 1.0, 1.0, 3.0], lambda t: 1.0 if t < 1 else -1.0)
    assert pieces == [(0.0, 2.0, 1.0, 3.0), (1.0, -3.0, 3.0, -5.0)]  # the zero-length piece is dropped


def test_distinct_knots_removes_rounding_twins_only():
    assert g.distinct_knots([0.0, 5e-6, 5e-6 + 1e-21, 1e-5, 2e-6], 1e-5) == [0.0, 2e-6, 5e-6, 1e-5]


def test_wrap_pieces_moves_an_extended_window_into_one_period():
    wrapped = g.wrap_pieces(
        [(-2e-6, 1.0, 0.0, 2.0), (0.0, 2.0, 3e-6, 5.0), (9e-6, 7.0, 10e-6, 8.0), (10e-6, 8.0, 11e-6, 9.0)], T
    )
    assert [(round(a * 1e6, 6), b, round(c * 1e6, 6), d) for a, b, c, d in wrapped] == [
        (0.0, 2.0, 3.0, 5.0),
        (0.0, 8.0, 1.0, 9.0),
        (8.0, 1.0, 10.0, 2.0),
        (9.0, 7.0, 10.0, 8.0),
    ]


def test_to_waveform_joins_continuous_pieces_and_keeps_steps():
    wave = g.to_waveform([(0.0, -1.0, 4e-6, 1.0), (4e-6, 1.0, 5e-6, 1.0), (5e-6, -2.0, T, -1.0)], "A", T)
    assert wave.time == (0.0, 4e-6, 5e-6, 5e-6, T)
    assert wave.values == (-1.0, 1.0, 1.0, -2.0, -1.0)
    assert g.to_waveform([], "A", T).values == (0.0, 0.0)


@pytest.mark.parametrize(
    ("i_on", "i_off", "expected"),
    [
        (-5.0, 8.0, [("turn_on", "soft"), ("turn_off", "hard")]),
        (3.0, 8.0, [("turn_on", "hard"), ("turn_off", "hard")]),
        (0.0, 0.0, [("turn_on", "soft"), ("turn_off", "soft")]),
        (4.0, -6.0, [("turn_on", "hard"), ("turn_off", "soft"), ("reverse_recovery", "hard")]),
    ],
)
def test_ideal_switch_commutation_follows_the_current_direction(i_on, i_off, expected):
    switch = g.ideal_switch_stress("class.x", T, 400.0, [[(1e-6, i_on, 6e-6, i_off)]], PROV)
    assert [(e.kind, e.commutation) for e in switch.events] == expected
    assert switch.commutation_basis == "current_direction"
    assert [e.time for e in switch.events][:2] == [1e-6, 6e-6]
    assert all(e.voltage == 400.0 for e in switch.events)


def test_ideal_switch_window_past_the_period_is_wrapped_and_ordered():
    switch = g.ideal_switch_stress("class.x", T, 400.0, [[(7e-6, -2.0, T, 1.0), (T, 1.0, 12e-6, 3.0)]], PROV)
    assert [(x.t_start, x.t_end, x.i_start, x.i_end) for x in switch.intervals] == [
        (0.0, pytest.approx(2e-6), 1.0, 3.0),
        (7e-6, T, -2.0, 1.0),
    ]
    assert [(e.kind, e.time) for e in switch.events] == [("turn_off", pytest.approx(2e-6)), ("turn_on", 7e-6)]


def _document(i_peak: float = 10.0, events_hard: bool = True):
    window = [(0.0, -i_peak if not events_hard else 1.0, 5e-6, i_peak)]
    switch = g.ideal_switch_stress("class.switch", T, 400.0, [window], PROV)
    wave = g.to_waveform([(0.0, -i_peak, 5e-6, i_peak), (5e-6, i_peak, T, -i_peak)], "A", T)
    flux = g.to_waveform([(0.0, -1e-3, 5e-6, 1e-3), (5e-6, 1e-3, T, -1e-3)], "V*s", T)
    return aipe_core.ComponentStress(
        id="stress.generic-test",
        topology="test",
        operating_point=aipe_core.OperatingPoint("operating-point.generic-test", 400.0, 200.0, 1000.0, 1 / T),
        provenance=PROV,
        period=T,
        switching_periods=1,
        periodic=True,
        switch_slots=(
            aipe_core.Slot("switch.a", "switch", "class.switch"),
            aipe_core.Slot("switch.b", "switch", "class.switch", T / 2),
        ),
        magnetic_slots=(
            aipe_core.Slot(
                "magnetic.l", "magnetic", "class.l", kind="inductor", windings=(aipe_core.Winding("winding.l"),)
            ),
        ),
        capacitor_slots=(aipe_core.Slot("capacitor.c", "capacitor", "class.c"),),
        switch_classes={"class.switch": switch},
        magnetic_classes={
            "class.l": aipe_core.MagneticStress("class.l", T, {"winding.l": wave}, "winding.l", flux, 0.0, PROV)
        },
        capacitor_classes={"class.c": aipe_core.CapacitorStress("class.c", T, 400.0, wave, (), None, PROV)},
    )


def test_scalars_are_per_slot_with_the_class_stress_shifted():
    scalars = g.stress_scalars(_document())
    assert set(scalars["switches"]) == {"switch.a", "switch.b"}
    assert scalars["switches"]["switch.a"]["current_rms"] == pytest.approx(
        scalars["switches"]["switch.b"]["current_rms"]
    )
    assert scalars["switches"]["switch.a"]["events"]["turn_off"] == {
        "per_switching_period": 1.0,
        "current_mean": 10.0,
        "voltage_mean": 400.0,
        "hard_current_abs_mean": 10.0,
        "commutation": ["hard"],
    }
    assert scalars["magnetics"]["magnetic.l"]["flux_linkage_peak_to_peak"] == pytest.approx(2e-3)
    assert scalars["capacitors"]["capacitor.c"] == {"current_rms": pytest.approx(10 / 3**0.5), "voltage_dc": 400.0}


def test_compare_passes_on_equal_documents_and_reports_what_differs():
    same = g.compare_stress(_document(), _document())
    assert same["all_within_tolerance"] and same["max_abs_relative_difference"] == 0.0 and not same["mismatches"]
    other = g.compare_stress(_document(), _document(i_peak=10.5))
    assert not other["all_within_tolerance"]
    failing = {(r["slot"], r["quantity"]) for r in other["rows"] if not r["within_tolerance"]}
    assert ("capacitor.c", "current_rms") in failing and ("switch.a", "turn_off current") in failing
    assert ("switch.a", "blocking_voltage") not in failing
    assert g.compare_stress(
        _document(),
        _document(i_peak=10.5),
        {
            "current_rms": 0.1,
            "current_avg": 0.1,
            "current_peak": 0.1,
            "event_current": 0.1,
            "winding_current_rms": 0.1,
            "capacitor_current_rms": 0.1,
        },
    )["all_within_tolerance"]
    table = g.format_comparison(other)
    assert "| switch.a | current_rms | A |" in table and "| no |" in table


def test_compare_reports_a_changed_commutation_as_a_mismatch_not_as_a_number():
    result = g.compare_stress(_document(), _document(events_hard=False))
    assert any("turn_on commutation differs" in text for text in result["mismatches"])
    assert not result["all_within_tolerance"]
    assert "MISMATCH" in g.format_comparison(result)


def test_write_stress_validates_and_refuses_a_document_that_does_not_conform(tmp_path):
    path = g.write_stress(_document(), tmp_path / "sub" / "stress.json")
    assert aipe_core.load_component_stress(path) == _document()
    broken = _document()
    object.__setattr__(broken, "id", "Not An Id")
    with pytest.raises(ValueError, match="does not conform"):
        g.write_stress(broken, tmp_path / "broken.json")
    assert not (tmp_path / "broken.json").exists()
