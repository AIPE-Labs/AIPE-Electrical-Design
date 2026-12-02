"""Switched ideal model of the three-phase two-level inverter with sine-triangle PWM (standard library only)."""

from __future__ import annotations

import json
import math

import pytest

from aipe_electrical.interfaces import json_io
from aipe_electrical.interfaces.cli import main
from aipe_electrical.topologies.three_phase_inverter import spwm

REFERENCE = {"v_dc": 800.0, "v_ll_rms": 400.0, "f_out": 50.0, "pulses": 201, "power": 100e3, "l_phase": 250e-6}
FLAGS = [
    "--v-dc",
    "800",
    "--v-ll-rms",
    "400",
    "--f-out",
    "50",
    "--pulses",
    "201",
    "--power",
    "100e3",
    "--l-phase",
    "250e-6",
]


def point(power_factor: float = 0.9, **changes) -> spwm.SpwmOperatingPoint:
    return spwm.SpwmOperatingPoint.from_power_factor(**{**REFERENCE, **changes}, power_factor=power_factor)


@pytest.fixture(scope="module")
def reference():
    op = point()
    return op, spwm.solve(op)


def _rms(pieces, period):
    return math.sqrt(sum((t1 - t0) * (a * a + a * b + b * b) / 3 for t0, a, t1, b in pieces) / period)


def test_fundamental_of_the_reference_point():
    op = point()
    assert op.f_sw == pytest.approx(10050.0) and op.symmetric
    assert op.phase_current_peak == pytest.approx(100e3 / (1.5 * 400 * math.sqrt(2 / 3) * 0.9))
    assert op.phase_current_peak / math.sqrt(2) == pytest.approx(160.375, abs=1e-3)
    assert op.modulation_index == pytest.approx(0.836868, abs=1e-6)
    # the bridge leads the source by the angle the inductor's voltage drop needs
    assert 0 < op.bridge_voltage_angle < 0.1


def test_gates_follow_the_comparison_of_reference_and_carrier(reference):
    op, _ = reference
    for phase in range(3):
        windows = spwm.gate_windows(op, phase)
        assert len(windows) in (op.pulses, op.pulses + 1)  # one on-window per carrier period (one may wrap)
        for t_on, t_off in windows[:20]:
            middle = 0.5 * (t_on + t_off)
            assert spwm.reference(op, middle, phase) > spwm.carrier(op, middle)
            assert spwm.reference(op, t_on, phase) == pytest.approx(spwm.carrier(op, t_on), abs=1e-9)


def test_switched_solution_is_periodic_balanced_and_carries_the_power(reference):
    op, solution = reference
    report = spwm.analyse(op, solution)
    model = report["switched_model"]
    assert abs(model["phase_current_mean"]["value"]) < 1e-9
    assert model["power_from_dc_link"]["value"] == pytest.approx(op.power, rel=1e-4)
    assert model["phase_current_rms"]["value"] == pytest.approx(160.5501, abs=1e-3)
    assert model["phase_current_rms"]["value"] > report["fundamental"]["phase_current_rms"]["value"]
    # the three phase currents sum to zero at every breakpoint (star point not connected)
    currents = [dict(solution.phase_current(k)) for k in range(3)]
    for t in list(currents[0])[:200]:
        assert sum(c[t] for c in currents) == pytest.approx(0.0, abs=1e-8)


def test_high_and_low_side_share_the_phase_current(reference):
    op, solution = reference
    high = spwm.switch_position_metrics(solution, 0, True)
    low = spwm.switch_position_metrics(solution, 0, False)
    assert high["current_rms"] == pytest.approx(low["current_rms"], rel=1e-9)  # 201 pulses: half-wave symmetry
    phase_rms = spwm.analyse(op, solution)["switched_model"]["phase_current_rms"]["value"]
    assert math.hypot(high["current_rms"], low["current_rms"]) == pytest.approx(phase_rms, rel=1e-9)
    assert high["current_avg"] == pytest.approx(op.power / op.v_dc / 3, rel=1e-4)  # a third of the DC-link current


def test_dc_link_current_is_the_sum_of_the_high_side_currents(reference):
    op, solution = reference
    dc = spwm.dc_link_current(solution)
    mean = sum((t1 - t0) * (a + b) / 2 for t0, a, t1, b in dc) / op.period
    assert mean == pytest.approx(op.power / op.v_dc, rel=1e-4)
    capacitor_rms = math.sqrt(_rms(dc, op.period) ** 2 - mean**2)
    assert capacitor_rms == pytest.approx(92.9695, abs=1e-3)


@pytest.mark.parametrize("power_factor", [1.0, 0.9, 0.6])
def test_closed_forms_agree_with_the_switched_model_within_the_ripple(power_factor):
    op = point(power_factor)
    report = spwm.analyse(op)
    model, closed = report["switched_model"], report["closed_forms"]
    for ours, theirs in (
        (model["high_side_switch"]["current_rms"], closed["position_current_rms"]),
        (model["high_side_switch"]["forward_current_avg"], closed["forward_current_avg"]),
        (model["high_side_switch"]["reverse_current_rms"], closed["reverse_current_rms"]),
        (model["dc_link_capacitor_current_rms"], closed["dc_link_capacitor_current_rms"]),
    ):
        assert ours["value"] == pytest.approx(theirs["value"], rel=0.01)


def test_rectifier_operation_reverses_the_switch_average():
    op = point(power=-100e3)
    metrics = spwm.switch_position_metrics(spwm.solve(op))
    assert metrics["current_avg"] == pytest.approx(-100e3 / 800 / 3, rel=1e-3)
    assert metrics["reverse_current_avg"] > metrics["forward_current_avg"]


def test_pulse_numbers_that_break_the_symmetry_are_solved_and_flagged():
    for pulses, symmetric in ((201, True), (21, True), (200, False), (20, False)):
        op = point(pulses=pulses)
        assert op.symmetric is symmetric
        model = spwm.analyse(op)["switched_model"]
        assert model["six_positions_one_symmetry_class"] is symmetric
        assert model["power_from_dc_link"]["value"] == pytest.approx(op.power, rel=0.02)


def test_inputs_outside_the_model_are_refused():
    with pytest.raises(ValueError, match="linear range"):
        point(v_dc=600.0)
    with pytest.raises(ValueError):
        point(pulses=2)
    with pytest.raises(ValueError):
        point(l_phase=0.0)
    with pytest.raises(ValueError):
        point(power_factor=1.2)


def test_leading_power_factor_lowers_the_modulation_index():
    lagging = point(0.9)
    leading = spwm.SpwmOperatingPoint.from_power_factor(**REFERENCE, power_factor=0.9, leading=True)
    assert leading.displacement_angle == pytest.approx(-lagging.displacement_angle)
    assert leading.modulation_index < lagging.modulation_index


def test_module_states_what_space_vector_modulation_would_change():
    text = " ".join(spwm.__doc__.split())
    assert "space-vector" in text.lower() and "zero-sequence" in text.lower()


# ---------------------------------------------------------------- JSON and command line


def test_json_payload_with_power_factor_or_angle():
    base = {"v_dc_V": 800, "v_ll_rms_V": 400, "f_out_Hz": 50, "pulses": 201, "power_W": 100e3, "l_phase_H": 250e-6}
    a = json_io.inverter_operating_point_from_dict({**base, "power_factor": 0.9})
    b = json_io.inverter_operating_point_from_dict({**base, "displacement_angle_deg": math.degrees(math.acos(0.9))})
    assert a.displacement_angle == pytest.approx(b.displacement_angle)
    assert (
        json_io.inverter_operating_point_from_dict({**base, "power_factor": 0.9, "leading": True}).displacement_angle
        < 0
    )
    with pytest.raises(ValueError, match="exactly one"):
        json_io.inverter_operating_point_from_dict(base)
    with pytest.raises(ValueError, match="exactly one"):
        json_io.inverter_operating_point_from_dict({**base, "power_factor": 0.9, "displacement_angle_deg": 20})
    with pytest.raises(ValueError, match="integer"):
        json_io.inverter_operating_point_from_dict({**base, "pulses": 200.5, "power_factor": 0.9})
    report = json_io.analyse_inverter_spwm({**base, "power_factor": 0.9})
    assert report["model"] == spwm.MODEL_ID and json.loads(json.dumps(report)) == report


def test_cli_analyse_from_flags_and_from_a_file(tmp_path, capsys):
    assert main(["inverter-spwm", "analyse", *FLAGS, "--power-factor", "0.9"]) == 0
    from_flags = json.loads(capsys.readouterr().out)
    assert from_flags["switched_model"]["high_side_switch"]["current_rms"]["value"] == pytest.approx(113.526, abs=1e-3)
    payload = tmp_path / "point.json"
    payload.write_text(
        json.dumps(
            {
                "v_dc_V": 800,
                "v_ll_rms_V": 400,
                "f_out_Hz": 50,
                "pulses": 201,
                "power_W": 1e5,
                "l_phase_H": 250e-6,
                "power_factor": 0.9,
            }
        )
    )
    assert main(["inverter-spwm", "analyse", "--input", str(payload)]) == 0
    assert json.loads(capsys.readouterr().out) == from_flags
    assert main(["inverter-spwm", "analyse", "--input", str(payload), "--power", "50e3"]) == 0
    assert json.loads(capsys.readouterr().out)["inputs"]["power"]["value"] == 50e3


def test_cli_reports_an_operating_point_outside_the_linear_range(capsys):
    assert main(["inverter-spwm", "analyse", *FLAGS[:1], "600", *FLAGS[2:], "--power-factor", "0.9"]) == 1
    assert "linear range" in capsys.readouterr().err
