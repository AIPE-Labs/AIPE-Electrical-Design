"""Circuit specification, netlist generator and control baseline of the three-phase inverter (needs the sim extra)."""

from __future__ import annotations

import json
import math

import pytest

from aipe_electrical.interfaces.cli import main
from aipe_electrical.topologies.three_phase_inverter import control, spwm
from aipe_electrical.topologies.three_phase_inverter.crosscheck import reference_spec
from aipe_electrical.topologies.three_phase_inverter.netlist import (
    SWITCHES,
    build_inverter_netlist,
    gate_points,
    initial_phase_currents,
    switch_table,
)
from aipe_electrical.topologies.three_phase_inverter.spec import InverterCircuitSpec


def test_default_specification_is_the_100_kw_reference_point():
    spec = InverterCircuitSpec()
    op = spec.operating_point()
    assert spec.validate() == []
    assert (op.v_dc, op.v_ll_rms, op.f_out, op.pulses, op.power, op.l_phase) == (800.0, 400.0, 50.0, 201, 100e3, 250e-6)
    assert op.power_factor == pytest.approx(0.9)
    assert spec.t_stop == pytest.approx(0.04) and spec.t_max == pytest.approx(1 / 10050 / 100)


def test_ten_kilowatt_point_keeps_the_per_unit_reactance():
    small, large = reference_spec(10e3), reference_spec(100e3)
    assert small.l_phase == pytest.approx(2.5e-3) and small.name == "inverter-10kw-nominal"
    assert small.operating_point().modulation_index == pytest.approx(large.operating_point().modulation_index)


def test_specification_round_trip_and_validation():
    spec = reference_spec(10e3)
    again = InverterCircuitSpec.from_dict(json.loads(json.dumps(spec.to_dict())))
    assert again == spec and again.sha256() == spec.sha256()
    assert reference_spec(100e3).sha256() != spec.sha256()
    with pytest.raises(ValueError, match="unknown InverterCircuitSpec fields"):
        InverterCircuitSpec.from_dict({"v_bus": 1.0})
    with pytest.raises(ValueError, match="unknown sim fields"):
        InverterCircuitSpec.from_dict({"sim": {"cycles": 3}})
    bad = InverterCircuitSpec(pulses=2, r_phase=-1.0)
    bad.sim.periods = 1
    assert len(bad.validate()) >= 3


def test_netlist_uses_ideal_elements_only_and_is_deterministic():
    spec = InverterCircuitSpec()
    text = build_inverter_netlist(spec)
    assert text == build_inverter_netlist(InverterCircuitSpec())
    lines = [line for line in text.splitlines() if line and not line.startswith(("*", "+", "."))]
    # element type is the first letter: switches S, diodes D, sources V, inductors L, resistors R
    assert {line[0].upper() for line in lines} <= {"S", "D", "V", "L", "R"}
    for name in SWITCHES:
        assert any(line.startswith(f"S{name} ") for line in lines) and any(
            line.startswith(f"D{name} ") for line in lines
        )
    models = [line for line in text.splitlines() if line.lower().startswith(".model")]
    assert len(models) == 2 and ".include" not in text.lower() and ".lib" not in text.lower()
    assert ".tran" in text and "uic" in text.lower()


def test_gate_signals_are_the_modulators_switching_instants():
    spec = InverterCircuitSpec()
    op = spec.operating_point()
    high, low = gate_points(spec, 0, True), gate_points(spec, 0, False)
    times = [t for t, _ in high]
    assert times == sorted(times) and times[0] == 0.0
    assert {value for _, value in high} == {0.0, spec.switch.gate_voltage}
    # mid-points of the rising edges within the first period are the on-instants of the analytical gate windows
    rising = [0.5 * (t0 + t1) for (t0, a), (t1, b) in zip(high[:-1], high[1:], strict=True) if a == 0.0 and b > 0.0]
    expected = [t_on for t_on, _ in spwm.gate_windows(op, 0) if t_on > 0]
    for instant, reference in zip(rising[:50], expected[:50], strict=True):
        assert instant == pytest.approx(reference, abs=1e-12)
    assert len(low) == pytest.approx(len(high), abs=4)


def test_inductors_start_on_the_periodic_currents_of_the_switched_model():
    spec = InverterCircuitSpec()
    currents = initial_phase_currents(spec)
    solution = spwm.solve(spec.operating_point())
    assert currents == pytest.approx([solution.phase_current(k)[0][1] for k in range(3)])
    assert sum(currents) == pytest.approx(0.0, abs=1e-9)
    spec.sim.analytic_start = False
    assert initial_phase_currents(spec) == (0.0, 0.0, 0.0)


def test_switch_table_names_the_channels_of_each_position():
    table = switch_table()
    assert [row["id"] for row in table] == list(SWITCHES)
    assert table[0] == {
        "id": "AH",
        "phase": "a",
        "side": "high",
        "drain_node": "p_pos",
        "source_node": "a",
        "current_vector": "i(VsAH)",
        "gate_vector": "v(gah)",
    }


# ---------------------------------------------------------------- dq current-loop baseline


def test_dq_current_loop_design_meets_its_margins():
    design = control.design_dq_current_loop(l_phase=250e-6, r_phase=2e-3, f_sw=10050.0, v_dc=800.0)
    gains, margins = design, design["margins"]
    assert gains["kp_V_per_A"] == pytest.approx(2 * math.pi * 502.5 * 250e-6, rel=1e-3)  # w_c L
    assert gains["ki_V_per_As"] == pytest.approx(
        gains["kp_V_per_A"] * 2e-3 / 250e-6, rel=1e-3
    )  # zero on the plant pole
    assert margins["closed_loop_stable"]
    assert margins["phase_margin_deg"] == pytest.approx(62.9, abs=0.5)
    assert margins["gain_margin_db"] == pytest.approx(10.05, abs=0.1)
    assert design["step_response"]["overshoot"] < 0.1
    # 3 mOhm more in the plant than in the design: open loop that moves the 100 kW power by 1.9 %, closed loop not
    sensitivity = design["resistance_sensitivity"]
    assert sensitivity["closed_loop_dc_gain"] == pytest.approx(1.0, abs=1e-9)
    assert sensitivity["closed_loop_dc_gain_with_extra_resistance"] == pytest.approx(1.0, abs=1e-9)
    assert sensitivity["stable_with_extra_resistance"]


def test_dq_design_is_refused_or_flagged_beyond_what_the_delay_allows():
    fast = control.design_dq_current_loop(l_phase=250e-6, r_phase=2e-3, f_sw=10050.0, v_dc=800.0, crossover_hz=3000.0)
    assert not fast["margins"]["closed_loop_stable"]  # 3 kHz is past what one sample of delay allows
    with pytest.raises(ValueError):
        control.design_dq_current_loop(l_phase=0.0, r_phase=2e-3, f_sw=10050.0, v_dc=800.0)


def test_plant_is_the_zero_order_hold_of_the_rl_branch():
    ts = 1 / 10050
    plant = control.rl_plant(250e-6, 2e-3, ts)
    assert plant.dc_gain() == pytest.approx(1 / 2e-3, rel=1e-9)
    assert plant.poles()[0].real == pytest.approx(math.exp(-2e-3 / 250e-6 * ts))


def test_cli_default_spec_netlist_and_control_design(capsys, tmp_path):
    assert main(["inverter-sim", "default-spec", "--point", "10kw"]) == 0
    assert "l_phase: 0.0025" in capsys.readouterr().out
    out = tmp_path / "inverter.cir"
    assert main(["inverter-sim", "netlist", "--out", str(out)]) == 0
    assert out.read_text(encoding="utf-8") == build_inverter_netlist(InverterCircuitSpec())
    assert main(["inverter-control", "design", "--r-phase", "2e-3"]) == 0
    design = json.loads(capsys.readouterr().out)
    assert design["margins"]["closed_loop_stable"] and design["kp_V_per_A"] == pytest.approx(0.789, abs=1e-3)
