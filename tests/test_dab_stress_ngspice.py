"""Component Stress reduced from executed ngspice runs of the DAB (pytest marker: solver; needs sim and core extras).

Level 1 (ideal switching) is compared with the analytical document of the same point on the quantities a
consumer reads; Level 2 (behavioural, dead time and output capacitance) is checked for what only it can show.
Skipped when no ngspice executable can be located; CI installs ngspice and fails if any of these tests is skipped.
"""

from __future__ import annotations

import json
from pathlib import Path

import aipe_core
import numpy as np
import pytest

from aipe_electrical import stress as generic
from aipe_electrical.interfaces.cli import main
from aipe_electrical.ngspice.locate import locate_ngspice
from aipe_electrical.topologies.dab import sps
from aipe_electrical.topologies.dab import stress as dab_stress
from aipe_electrical.topologies.dab.crosscheck import crosscheck_operating_point, operating_point_of
from aipe_electrical.topologies.dab.run import run_dab
from aipe_electrical.topologies.dab.spec import DabCircuitSpec
from aipe_electrical.waveforms.dataset import WaveformDataset

pytestmark = pytest.mark.solver

LEVEL2_SPEC = Path(__file__).parent / "data" / "dab-10kw-level2-spec.json"
T = 1e-5


@pytest.fixture(scope="module")
def ngspice():
    info = locate_ngspice()
    if info is None:
        pytest.skip("ngspice not found (set AIPE_NGSPICE or AIPE_TOOLS_DIR)")
    return info


@pytest.fixture(scope="module")
def level1_run(ngspice, tmp_path_factory):
    spec = DabCircuitSpec()
    spec.sim.cycles = 12
    spec.sim.use_initial_conditions = True
    spec.sim.initial_series_current = sps.current_at(operating_point_of(spec), 0.0, "centre")
    result = run_dab(spec, tmp_path_factory.mktemp("stress_level1"), ngspice=ngspice)
    assert result.valid, result.messages
    return result


@pytest.fixture(scope="module")
def level2_run(ngspice, tmp_path_factory):
    spec = DabCircuitSpec.from_dict(json.loads(LEVEL2_SPEC.read_text(encoding="utf-8")))
    result = run_dab(spec, tmp_path_factory.mktemp("stress_level2"), ngspice=ngspice)
    assert result.valid, result.messages
    return result


@pytest.fixture(scope="module")
def level1(level1_run):
    return dab_stress.simulated_stress(level1_run.run_dir)


@pytest.fixture(scope="module")
def level2(level2_run):
    return dab_stress.simulated_stress(level2_run.run_dir)


def test_level1_document_conforms_and_names_its_source(level1, level1_run):
    assert aipe_core.validate(level1.to_dict()) == []
    assert (level1.period, level1.switching_periods, level1.periodic) == (pytest.approx(T), 1, True)
    assert (level1.provenance.method, level1.provenance.fidelity) == ("simulated", "ideal_switching")
    artifact = level1.provenance.artifacts[0]
    assert artifact["uri"] == "waveforms.h5" and len(artifact["sha256"]) == 64
    assert level1_run.dataset_sha256 in artifact["description"]
    assert len({slot.symmetry_class for slot in level1.switch_slots}) == 8  # one class per position
    assert all(slot.time_shift == 0.0 for slot in level1.switch_slots)
    assert level1.operating_point.output_power == pytest.approx(10_000.0, rel=1e-2)


def test_level1_agrees_with_the_analytical_document_on_what_a_consumer_reads(level1):
    """Same point from both models, compared per slot at the tolerances of the cross-check."""
    analytical = dab_stress.analytical_stress(operating_point_of(DabCircuitSpec(), include_magnetising=True))
    comparison = generic.compare_stress(analytical, level1)
    print("\n" + generic.format_comparison(comparison))
    outside = [
        (r["slot"], r["quantity"], r["relative_difference"]) for r in comparison["rows"] if not r["within_tolerance"]
    ]
    assert not comparison["mismatches"], comparison["mismatches"]  # same events, same soft/hard labels
    assert not outside, outside
    assert comparison["max_abs_relative_difference"] < 0.005
    assert len(comparison["rows"]) == 99
    rows = {(r["slot"], r["quantity"]): r for r in comparison["rows"]}
    assert abs(rows["switch.s1", "current_rms"]["relative_difference"]) < 1e-3
    assert abs(rows["capacitor.port2", "current_rms"]["relative_difference"]) < 5e-3
    assert abs(rows["magnetic.transformer", "flux_linkage_peak_to_peak"]["relative_difference"]) < 1e-3
    # without the magnetising inductance the analytical secondary events are 4 A (14 %) short: the comparison says so
    neglecting = generic.compare_stress(dab_stress.analytical_stress(operating_point_of(DabCircuitSpec())), level1)
    failing = {(r["slot"], r["quantity"]) for r in neglecting["rows"] if not r["within_tolerance"]}
    assert ("switch.s5", "turn_off current") in failing and ("switch.s1", "turn_off current") not in failing


def test_level1_soft_and_hard_are_decided_from_the_current_direction(level1):
    for record in level1.switch_classes.values():
        assert all(0.0 <= e.time < level1.period for e in record.events)
        assert record.commutation_basis == "current_direction"
        assert [(e.kind, e.commutation) for e in record.events_of("turn_on")] == [("turn_on", "soft")]
        assert [(e.kind, e.commutation) for e in record.events_of("turn_off")] == [("turn_off", "hard")]
        assert record.events_of("reverse_recovery") == ()
    assert any("no dead time" in text for text in level1.provenance.assumptions)


def test_whole_window_document_has_the_same_scalars_as_one_period(level1, level1_run):
    window = dab_stress.simulated_stress(level1_run.run_dir, cycles=None)
    assert window.switching_periods == 4 and window.period == pytest.approx(4 * T)
    assert aipe_core.validate(window.to_dict()) == []
    comparison = generic.compare_stress(level1, window, {name: 2e-3 for name in generic.DEFAULT_COMPARISON_TOLERANCES})
    assert not comparison["mismatches"], comparison["mismatches"]
    assert comparison["all_within_tolerance"], [r for r in comparison["rows"] if not r["within_tolerance"]][:3]
    for record in window.switch_classes.values():  # every period contributes each gate edge exactly once
        assert (len(record.events_of("turn_on")), len(record.events_of("turn_off"))) == (4, 4)
    with pytest.raises(ValueError, match="cycles must be between 1 and 4"):
        dab_stress.simulated_stress(level1_run.run_dir, cycles=5)


def test_merging_straight_runs_is_optional_and_stated(level1, level1_run):
    merged = dab_stress.simulated_stress(level1_run.run_dir, linear_tolerance=1e-4)
    assert len(aipe_core.dumps(merged)) < len(aipe_core.dumps(level1)) / 3
    comparison = generic.compare_stress(level1, merged)
    assert comparison["all_within_tolerance"] and comparison["max_abs_relative_difference"] < 1e-3
    assert "nothing is averaged" in " ".join(level1.provenance.to_dict()["assumptions"])
    assert "straight line are merged" in " ".join(merged.provenance.to_dict()["assumptions"])


def test_bridge_current_channels_close_kirchhoff_at_the_dc_nodes(level1_run, level2_run):
    ideal = WaveformDataset.load_hdf5(level1_run.dataset_path)
    # stiff voltage-source ports without capacitors: the source carries exactly the bridge current
    assert np.max(np.abs(ideal.get("i_bridge1") - ideal.get("i_dc1"))) < 1e-6
    assert np.max(np.abs(ideal.get("i_bridge2") - ideal.get("i_dc2"))) < 1e-6
    assert ideal.channels["i_bridge1"].unit == "A" and "bridge" in ideal.channels["i_bridge2"].description
    behavioural = WaveformDataset.load_hdf5(level2_run.dataset_path)
    assert np.max(np.abs(behavioural.get("i_bridge2") - behavioural.get("i_dc2"))) > 1.0  # the capacitor bank


def test_level2_shows_what_the_ideal_models_cannot(level2, level2_run):
    assert aipe_core.validate(level2.to_dict()) == []
    assert level2.provenance.fidelity == "detailed_switching"
    scalars = generic.stress_scalars(level2)
    for slot, record in level2.switches():
        assert record.commutation_basis == "voltage_waveform"
        turn_on = record.events_of("turn_on")
        assert len(turn_on) == 1 and turn_on[0].commutation == "soft", (
            slot.id
        )  # v_ds has collapsed before the gate edge
        assert turn_on[0].voltage < 0.05 * record.blocking_voltage
        assert any(x.gate == "off" and x.i_start < 0 for x in record.intervals), slot.id  # dead-time diode conduction
    assert scalars["switches"]["switch.s1"]["blocking_voltage"] == pytest.approx(
        810.5, abs=2.0
    )  # overshoot is modelled
    assert scalars["switches"]["switch.s5"]["blocking_voltage"] == pytest.approx(412.3, abs=2.0)
    # the summary of the same run agrees on the switch RMS currents (other window, trapezoidal there, exact here)
    summary = {s["id"]: s["current_rms"]["value"] for s in level2_run.summary["switches"]}
    for name, value in summary.items():
        assert scalars["switches"][f"switch.{name.lower()}"]["current_rms"] == pytest.approx(value, rel=1e-3)
    # capacitor banks exist in this netlist: capacitance and ripple are stated, the current has no mean
    port2 = level2.capacitor_classes["class.port2-capacitor"]
    slot = next(s for s in level2.capacitor_slots if s.id == "capacitor.port2")
    assert slot.capacitance and port2.voltage_ripple_peak_to_peak > 0
    assert port2.current.mean() == pytest.approx(0.0, abs=1e-6)
    assert port2.voltage_dc == pytest.approx(392.08, abs=0.1)
    assert level2.operating_point.output_voltage == pytest.approx(392.08, abs=0.1)
    assert abs(level2.magnetic_classes["class.transformer"].flux_linkage.mean()) < 1e-9


def test_a_run_that_is_not_a_steady_state_gives_no_document(ngspice, tmp_path):
    spec = DabCircuitSpec()
    spec.sim.cycles = 6  # zero-state start: far from settled
    result = run_dab(spec, tmp_path / "run", ngspice=ngspice)
    assert result.succeeded and not result.valid
    with pytest.raises(ValueError, match="not a valid periodic steady state"):
        dab_stress.simulated_stress(result.run_dir)
    assert main(["dab-sim", "stress", "--run", str(tmp_path / "run")]) == 1


def test_cli_writes_the_simulated_document(level1_run, tmp_path, capsys):
    out = tmp_path / "simulated.json"
    assert main(["dab-sim", "stress", "--run", level1_run.run_dir, "--out", str(out)]) == 0
    assert capsys.readouterr().out == ""
    assert aipe_core.load_component_stress(out).provenance.method == "simulated"


def test_crosscheck_includes_the_component_stress_comparison(ngspice, tmp_path):
    report = crosscheck_operating_point(out_dir=tmp_path, ngspice=ngspice)
    stress = report["component_stress"]
    assert stress["available"] and stress["all_within_tolerance"] and report["all_within_tolerance"]
    assert stress["rows_compared"] == 99 and stress["max_abs_relative_difference"] < 0.005
    for name in ("stress-analytical.json", "stress-simulated.json"):
        assert aipe_core.validate(aipe_core.load(tmp_path / name)) == []
    assert "| switch.s1 | current_rms | A |" in (tmp_path / "stress-comparison.md").read_text(encoding="utf-8")
    assert "Component Stress (AIPE-Core 0.2)" in (tmp_path / "crosscheck.md").read_text(encoding="utf-8")
