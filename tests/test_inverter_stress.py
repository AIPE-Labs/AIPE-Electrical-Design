"""Component Stress of the three-phase inverter from the switched analytical model (needs aipe-core, not numpy)."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

import aipe_core
import pytest

from aipe_electrical import __version__
from aipe_electrical import stress as generic
from aipe_electrical.interfaces.cli import main
from aipe_electrical.topologies.three_phase_inverter import spwm
from aipe_electrical.topologies.three_phase_inverter import stress as inverter_stress
from tests._compare import differences

FIXTURE = Path(__file__).parent / "data" / "core-0.2.0" / "inverter-100kw-component-stress.json"
FIXTURE_SHA256 = "d6b38bfd4b09d054585099c09e066644cdea56cd2e55fb0076a8331fe8745898"
FLAGS = ["--v-dc", "800", "--v-ll-rms", "400", "--f-out", "50", "--pulses", "201", "--l-phase", "250e-6"]
SWITCH_SLOTS = [f"switch.{phase}-{side}" for phase in "abc" for side in ("high", "low")]


def point(power: float = 100e3, l_phase: float = 250e-6, pulses: int = 201) -> spwm.SpwmOperatingPoint:
    return spwm.SpwmOperatingPoint.from_power_factor(
        v_dc=800.0, v_ll_rms=400.0, f_out=50.0, pulses=pulses, power=power, power_factor=0.9, l_phase=l_phase
    )


@pytest.fixture(scope="module")
def rated():
    return inverter_stress.analytical_stress(point())


def test_equals_the_fixture_that_core_generates_independently(rated):
    """Slots, classes, time shifts, every interval, event and waveform breakpoint of Core's 100 kW example."""
    assert hashlib.sha256(FIXTURE.read_bytes()).hexdigest() == FIXTURE_SHA256, "the vendored Core fixture was modified"
    fixture = aipe_core.load_component_stress(FIXTURE)
    assert differences(fixture.to_dict(), rated.to_dict()) == []
    assert rated.operating_point.output_power == pytest.approx(fixture.operating_point.output_power, rel=1e-9)
    comparison = generic.compare_stress(fixture, rated)
    assert comparison["all_within_tolerance"] and comparison["max_abs_relative_difference"] < 1e-7
    assert len(comparison["rows"]) == 95


def test_document_conforms_and_names_its_source(rated):
    assert aipe_core.validate(rated.to_dict()) == []
    assert (rated.topology, rated.switching_periods, rated.periodic) == (inverter_stress.TOPOLOGY, 201, True)
    assert rated.period == pytest.approx(0.02)
    producer = rated.provenance.to_dict()["producer"]
    assert (producer["id"], producer["version"]) == ("aipe.electrical-design", __version__)
    assert (rated.provenance.method, rated.provenance.fidelity, rated.provenance.model) == (
        "analytical",
        "ideal_switching",
        spwm.MODEL_ID,
    )
    assert sorted(slot.id for slot in rated.switch_slots) == sorted(SWITCH_SLOTS)
    assert [slot.id for slot in rated.capacitor_slots] == ["capacitor.dc-link"]


def test_six_positions_are_one_class_shifted_by_sixths_of_the_period(rated):
    switches = list(rated.switch_slots)
    assert {slot.symmetry_class for slot in switches} == {inverter_stress.SWITCH_CLASS}
    shifts = sorted(round((slot.time_shift or 0.0) / rated.period * 6) % 6 for slot in switches)
    assert shifts == [0, 1, 2, 3, 4, 5]
    inductors = list(rated.magnetic_slots)
    assert len(inductors) == 3 and {slot.symmetry_class for slot in inductors} == {inverter_stress.INDUCTOR_CLASS}


def test_scalars_of_the_reference_point(rated):
    scalars = generic.stress_scalars(rated)
    switch = scalars["switches"]["switch.a-high"]
    assert switch["current_rms"] == pytest.approx(113.526, abs=1e-3)
    assert switch["current_avg"] == pytest.approx(125.0 / 3, rel=1e-4)
    assert switch["blocking_voltage"] == 800.0
    assert switch["events"]["turn_on"]["per_switching_period"] == 1.0
    assert switch["events"]["turn_off"]["per_switching_period"] == 1.0
    assert 0.4 < switch["events"]["reverse_recovery"]["per_switching_period"] < 0.6  # the forward half-wave
    inductor = scalars["magnetics"]["magnetic.phase-inductor-a"]
    assert inductor["winding_current_rms"]["winding.phase-inductor"] == pytest.approx(160.550, abs=1e-3)
    assert inductor["dc_bias_current"] == pytest.approx(0.0, abs=1e-9)
    assert scalars["capacitors"]["capacitor.dc-link"]["current_rms"] == pytest.approx(92.969, abs=1e-3)


def test_commutation_is_decided_from_the_current_direction(rated):
    record = rated.switch_classes[inverter_stress.SWITCH_CLASS]
    assert record.commutation_basis == "current_direction"
    hard_on = [e for e in record.events if e.kind == "turn_on" and e.commutation == "hard"]
    soft_on = [e for e in record.events if e.kind == "turn_on" and e.commutation == "soft"]
    assert hard_on and soft_on  # forward half-wave hard, reverse half-wave soft
    assert all(e.current > 0 for e in hard_on) and all(e.current <= 0 for e in soft_on)


def test_a_pulse_number_without_symmetry_gets_one_class_per_slot():
    document = inverter_stress.analytical_stress(point(pulses=200))
    assert aipe_core.validate(document.to_dict()) == []
    assert len({slot.symmetry_class for slot in document.switch_slots}) == 6
    assert all(not slot.time_shift for slot in (*document.switch_slots, *document.magnetic_slots))


def test_ten_kilowatt_point_scales_the_currents_by_ten(rated):
    small = generic.stress_scalars(inverter_stress.analytical_stress(point(10e3, 2.5e-3)))
    large = generic.stress_scalars(rated)
    for name in SWITCH_SLOTS[:1]:
        assert small["switches"][name]["current_rms"] == pytest.approx(large["switches"][name]["current_rms"] / 10)
    assert small["capacitors"]["capacitor.dc-link"]["current_rms"] == pytest.approx(9.2969, abs=1e-3)


def test_stress_set_holds_rated_half_and_fifth_load(tmp_path):
    stress_set = inverter_stress.analytical_stress_set(point())
    assert aipe_core.validate(stress_set.to_dict()) == []
    assert [m.id for m in stress_set.members] == ["member.rated", "member.half-load", "member.fifth-load"]
    powers = [m.stress.operating_point.output_power for m in stress_set.members]
    assert powers == pytest.approx([100e3, 50e3, 20e3], rel=1e-3)
    out = tmp_path / "set.json"
    assert (
        main(["inverter-spwm", "stress-set", *FLAGS, "--power", "100e3", "--power-factor", "0.9", "--output", str(out)])
        == 0
    )
    loaded = aipe_core.load_stress_set(out)
    assert len(loaded.members) == 3 and len(list(tmp_path.glob("*.json"))) == 4


def test_cli_stress_writes_a_conforming_document(tmp_path, capsys):
    out = tmp_path / "stress.json"
    assert (
        main(["inverter-spwm", "stress", *FLAGS, "--power", "100e3", "--power-factor", "0.9", "--output", str(out)])
        == 0
    )
    document = aipe_core.load_component_stress(out)
    assert differences(aipe_core.load_component_stress(FIXTURE).to_dict(), document.to_dict()) == []
    assert main(["inverter-spwm", "stress", *FLAGS, "--power", "10e3", "--power-factor", "0.9"]) == 0
    printed = json.loads(capsys.readouterr().out)
    assert aipe_core.validate(printed) == [] and math.isclose(printed["timeline"]["period"]["value"], 0.02)
