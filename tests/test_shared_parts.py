"""Parts shared by all topology units that need only the standard library: netlist fragments and cross-check rows."""

from __future__ import annotations

from aipe_electrical import crosschecks, netlists


def test_ideal_switch_position_is_a_sense_source_a_switch_and_a_diode():
    lines = netlists.ideal_switch_position("AH", "p_pos", "a", "gah")
    kinds = sorted(line.split()[0][0] for line in lines if not line.startswith("*"))
    assert kinds == ["D", "S", "V"]
    assert any(line.startswith("SAH ") for line in lines) and any(line.startswith("DAH ") for line in lines)


def test_number_format_is_short_and_round_trips():
    assert netlists.fmt(250e-6) == "0.00025" and float(netlists.fmt(1 / 3)) == float(f"{1 / 3:.12g}")


def test_pwl_source_wraps_long_point_lists():
    points = [(k * 1e-6, float(k % 2)) for k in range(20)]
    lines = netlists.pwl_source("Vg", "g", points, per_line=6)
    assert lines[0].startswith("Vg g 0 PWL(") and all(line.startswith("+") for line in lines[1:])
    assert lines[-1].rstrip().endswith(")") and len(lines) >= 4


def test_rows_report_difference_tolerance_and_missing_values():
    inside = crosschecks.make_row("p", "W", 100.0, 100.4, 0.005, "note", closed_form=99.0)
    outside = crosschecks.make_row("i", "A", 10.0, 10.2, 0.01)
    missing = crosschecks.make_row("v", "V", 5.0, None, 0.01)
    assert inside["within_tolerance"] and inside["closed_form"] == 99.0
    assert abs(inside["relative_difference"] - 0.004) < 1e-12
    assert not outside["within_tolerance"] and not missing["within_tolerance"]
    summary = crosschecks.summarise_rows([inside, outside, missing])
    assert not summary["all_within_tolerance"] and abs(summary["max_abs_relative_difference"] - 0.02) < 1e-12
    assert crosschecks.summarise_rows([inside])["all_within_tolerance"]
    table = crosschecks.format_rows([inside, outside, missing])
    assert len(table) == 5 and table[2].endswith("| yes |") and table[3].endswith("| no |") and "n/a" in table[4]


def test_stress_note_states_why_a_comparison_was_not_made(tmp_path):
    assert crosschecks.format_stress_note(None) == []
    note = crosschecks.format_stress_note({"available": False, "reason": "no valid run"})
    assert "not made: no valid run" in note[-1]
    not_valid = crosschecks.component_stress_check(lambda: 1 / 0, lambda: 1 / 0, False, tmp_path)
    assert not not_valid["available"] and list(tmp_path.iterdir()) == []
