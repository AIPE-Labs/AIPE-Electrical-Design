"""Executed ngspice runs of the three-phase inverter (pytest marker: solver; needs the sim and core extras).

The 100 kW reference point and the 10 kW point are run once each and compared with the switched
analytical model, as summary quantities and as Component Stress. Skipped when no ngspice executable
can be located; CI installs ngspice and fails if any of these tests is skipped.
"""

from __future__ import annotations

import json

import aipe_core
import numpy as np
import pytest

from aipe_electrical import stress as generic
from aipe_electrical.interfaces.cli import main
from aipe_electrical.ngspice.locate import locate_ngspice
from aipe_electrical.topologies.three_phase_inverter import stress as inverter_stress
from aipe_electrical.topologies.three_phase_inverter.crosscheck import (
    REFERENCE_POINTS,
    crosscheck_operating_point,
    format_crosscheck_table,
    reference_spec,
)
from aipe_electrical.topologies.three_phase_inverter.netlist import SWITCHES
from aipe_electrical.topologies.three_phase_inverter.run import load_run, run_inverter

pytestmark = pytest.mark.solver


@pytest.fixture(scope="module")
def ngspice():
    info = locate_ngspice()
    if info is None:
        pytest.skip("ngspice not found (set AIPE_NGSPICE or AIPE_TOOLS_DIR)")
    return info


@pytest.fixture(scope="module", params=sorted(REFERENCE_POINTS))
def checked(request, ngspice, tmp_path_factory):
    out = tmp_path_factory.mktemp(f"inverter_{request.param}")
    return (
        request.param,
        out,
        crosscheck_operating_point(reference_spec(REFERENCE_POINTS[request.param]), out, ngspice=ngspice),
    )


def test_run_is_a_valid_steady_state_and_every_quantity_is_within_tolerance(checked):
    name, _, report = checked
    assert report["simulation"]["succeeded"] and report["simulation"]["valid"], report["simulation"]["messages"]
    outside = [row for row in report["rows"] if not row["within_tolerance"]]
    assert outside == [] and report["all_within_tolerance"]
    assert len(report["rows"]) == 10
    assert report["operating_point"]["power_W"] == REFERENCE_POINTS[name]
    # measured 0.7 % at most (displacement angle); the power rows are the open-loop sensitive ones
    assert report["max_abs_relative_difference"] < 0.01


def test_power_and_currents_match_the_switched_model_closely(checked):
    _, _, report = checked
    rows = {row["quantity"]: row for row in report["rows"]}
    for quantity, limit in (
        ("power_dc", 0.005),
        ("power_ac", 0.005),
        ("phase_current_rms", 0.002),
        ("switch_current_rms", 0.002),
        ("dc_link_capacitor_current_rms", 0.003),
    ):
        assert abs(rows[quantity]["relative_difference"]) < limit, quantity
    # the closed forms ignore the ripple: reported next to the switched model, not used as the reference
    assert rows["switch_current_rms"]["closed_form"] == pytest.approx(
        rows["switch_current_rms"]["analytical"], rel=0.005
    )


def test_component_stress_agrees_on_what_a_consumer_reads(checked):
    _, out, report = checked
    stress = report["component_stress"]
    assert stress["available"] and stress["all_within_tolerance"]
    # measured: 0.19 % and 0.32 % with ngspice 42, 0.50 % and 0.05 % with 45.2 (a mean event current)
    assert stress["rows_compared"] == 95 and stress["max_abs_relative_difference"] < 0.01
    analytical = aipe_core.load_component_stress(out / "stress-analytical.json")
    simulated = aipe_core.load_component_stress(out / "stress-simulated.json")
    assert aipe_core.validate(simulated.to_dict()) == []
    assert (simulated.provenance.method, simulated.provenance.fidelity) == ("simulated", "ideal_switching")
    assert simulated.period == pytest.approx(analytical.period) and simulated.switching_periods == 201
    # nothing is assumed symmetric in the simulated document: one class per slot, no time shifts
    assert len(simulated.switch_classes) == 6 and len(simulated.magnetic_classes) == 3
    record = simulated.switch_classes[simulated.switch_slots[0].symmetry_class]
    assert record.commutation_basis == "current_direction"
    assert sum(event.kind == "turn_on" for event in record.events) == 201
    assert sum(event.kind == "turn_off" for event in record.events) == 201
    assert "| switch.a-high | current_rms | A |" in (out / "stress-comparison.md").read_text(encoding="utf-8")


def test_report_files_and_timing(checked):
    _, out, report = checked
    stored = json.loads((out / "crosscheck.json").read_text(encoding="utf-8"))
    assert stored["schema"] == "aipe-inverter-spwm-crosscheck/0.1" and stored["rows"] == report["rows"]
    timing = report["timing"]
    assert timing["simulated_time_s"] == pytest.approx(0.04)
    assert 0 < timing["solver_s"] <= timing["simulation_and_summary_s"] < 120
    table = format_crosscheck_table(report)
    assert "| power_dc | W |" in table and "Component Stress (AIPE-Core 0.2)" in table and "Run time" in table
    assert "Open loop" in report["sensitivity_note"]


def test_dataset_closes_kirchhoff_and_keeps_the_gates_complementary(checked):
    _, out, _ = checked
    spec, summary, _, ds = load_run(out / "run")
    assert summary["schema"] == "aipe-inverter-waveform-summary/0.1" and summary["valid"]
    late = ds.time > spec.period
    scale = float(np.max(np.abs(ds.get("i_a"))))
    assert float(np.max(np.abs(ds.get("i_a") + ds.get("i_b") + ds.get("i_c"))[late])) < 1e-3 * scale
    bridge = sum(ds.get(f"i_{name}") for name in SWITCHES if name.endswith("H"))
    assert float(np.max(np.abs(bridge - ds.get("i_bridge"))[late])) < 1e-6 * scale
    level = spec.switch.gate_voltage / 2
    both_on = (ds.get("g_AH") > level) & (ds.get("g_AL") > level)
    assert not both_on.any()


def test_merging_straight_runs_shrinks_the_document_without_moving_the_scalars(checked):
    _, out, _ = checked
    merged = inverter_stress.simulated_stress(out / "run")
    full = inverter_stress.simulated_stress(out / "run", linear_tolerance=0.0)
    size = {key: len(aipe_core.dumps(doc)) for key, doc in (("merged", merged), ("full", full))}
    assert size["merged"] < size["full"] / 8
    comparison = generic.compare_stress(full, merged)
    assert comparison["all_within_tolerance"] and comparison["max_abs_relative_difference"] < 1e-3
    assert "straight line are merged" in " ".join(merged.provenance.to_dict()["assumptions"])
    assert "nothing is merged" in " ".join(full.provenance.to_dict()["assumptions"])


def test_a_run_that_is_not_a_steady_state_gives_no_document(ngspice, tmp_path):
    spec = reference_spec()
    spec.sim.analytic_start = False  # zero-current start: the offset decays with L / R, far longer than two periods
    result = run_inverter(spec, tmp_path / "run", ngspice=ngspice)
    assert result.succeeded and not result.valid
    with pytest.raises(ValueError, match="not a valid periodic steady state"):
        inverter_stress.simulated_stress(result.run_dir)
    assert main(["inverter-sim", "stress", "--run", str(tmp_path / "run")]) == 1
    report = crosscheck_operating_point(spec, tmp_path / "check", ngspice=ngspice)
    assert not report["all_within_tolerance"] and not report["component_stress"]["available"]
    assert "n/a" in format_crosscheck_table(report)


def test_cli_run_stress_and_crosscheck(ngspice, tmp_path, capsys):
    assert main(["inverter-sim", "run", "--point", "10kw", "--out", str(tmp_path / "run")]) == 0
    brief = json.loads(capsys.readouterr().out)
    assert brief["valid"] and brief["p_ac_W"] == pytest.approx(10e3, rel=0.01)
    out = tmp_path / "simulated.json"
    assert main(["inverter-sim", "stress", "--run", str(tmp_path / "run"), "--out", str(out)]) == 0
    assert capsys.readouterr().out == ""
    assert aipe_core.load_component_stress(out).provenance.method == "simulated"
    assert main(["inverter-sim", "crosscheck", "--point", "10kw", "--out", str(tmp_path / "check")]) == 0
    printed = capsys.readouterr().out
    assert "| phase_current_rms | A |" in printed and '"all_within_tolerance": true' in printed
