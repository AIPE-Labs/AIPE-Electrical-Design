"""Analytical SPS model against the executed ngspice Level 1 run of the 10 kW DAB (pytest marker: solver).

The point is 800 V -> 400 V, N_p/N_s = 2, 100 kHz, 35 uH, phase shift 22.5 deg (10 kW). Every row of the
cross-check must be inside its stated tolerance (``crosscheck.DEFAULT_TOLERANCES``), and the differences that
the two circuits are known to have must show with the expected sign. The measured values are printed (run
pytest with ``-s``; CI prints them in a separate step) and recorded in docs/validation.md.

Skipped when no ngspice executable can be located; CI installs ngspice and fails if any of these tests is skipped.
"""

from __future__ import annotations

import json
import math

import pytest

from aipe_electrical.ngspice.locate import locate_ngspice
from aipe_electrical.topologies.dab import sps
from aipe_electrical.topologies.dab.crosscheck import (
    CROSSCHECK_SCHEMA,
    DEFAULT_TOLERANCES,
    MAGNETISING_AFFECTED,
    crosscheck_operating_point,
    format_crosscheck_table,
    operating_point_of,
)
from aipe_electrical.topologies.dab.spec import DabCircuitSpec

pytestmark = pytest.mark.solver


@pytest.fixture(scope="module")
def report(tmp_path_factory) -> dict:
    info = locate_ngspice()
    if info is None:
        pytest.skip("ngspice not found (set AIPE_NGSPICE or AIPE_TOOLS_DIR)")
    result = crosscheck_operating_point(out_dir=tmp_path_factory.mktemp("dab_crosscheck"), ngspice=info)
    print("\n" + format_crosscheck_table(result))
    return result


@pytest.fixture(scope="module")
def report_without_magnetising_current(tmp_path_factory) -> dict:
    """Same point with L_m = 1 H (i_m = 2 mA peak): the netlist then has the analytical model's transformer."""
    info = locate_ngspice()
    if info is None:
        pytest.skip("ngspice not found (set AIPE_NGSPICE or AIPE_TOOLS_DIR)")
    result = crosscheck_operating_point(
        DabCircuitSpec(name="dab-10kw-level1-large-lm", l_m=1.0),
        tmp_path_factory.mktemp("dab_crosscheck_large_lm"),
        ngspice=info,
    )
    print("\n" + format_crosscheck_table(result))
    return result


@pytest.fixture(scope="module")
def report_neglecting_magnetising(tmp_path_factory) -> dict:
    """Same run, compared with the analytical model that has no magnetising current."""
    info = locate_ngspice()
    if info is None:
        pytest.skip("ngspice not found (set AIPE_NGSPICE or AIPE_TOOLS_DIR)")
    return crosscheck_operating_point(
        out_dir=tmp_path_factory.mktemp("dab_crosscheck_neglect"), ngspice=info, include_magnetising=False
    )


def _row(report: dict, name: str) -> dict:
    return next(r for r in report["rows"] if r["quantity"] == name)


def test_the_default_specification_is_the_10_kw_benchmark_of_the_analytical_model():
    op = operating_point_of(DabCircuitSpec())
    assert (op.v1, op.v2, op.turns_ratio_np_ns, op.f_sw, op.l_series_total) == (800.0, 400.0, 2.0, 100e3, 35e-6)
    assert op.phi_deg == pytest.approx(22.5)
    assert sps.power(op) == pytest.approx(10_000.0, rel=1e-12)


def test_run_is_a_valid_steady_state_and_every_quantity_is_within_tolerance(report):
    assert report["schema"] == CROSSCHECK_SCHEMA
    assert report["simulation"]["valid"] is True and report["simulation"]["status"] == "steady_state"
    assert {r["quantity"] for r in report["rows"]} == set(DEFAULT_TOLERANCES)
    outside = [
        (r["quantity"], r["relative_difference"], r["tolerance_relative"])
        for r in report["rows"]
        if not r["within_tolerance"]
    ]
    assert not outside, outside
    assert report["all_within_tolerance"] is True
    assert report["max_abs_relative_difference"] < 0.005


def test_analytical_column_is_the_published_benchmark(report):
    assert _row(report, "power_port2")["analytical"] == pytest.approx(10_000.0, rel=1e-12)
    assert _row(report, "series_current_rms_primary")["analytical"] == pytest.approx(13.6775, abs=5e-5)
    assert _row(report, "secondary_current_peak")["analytical"] == pytest.approx(28.5714 + 4.0, abs=5e-5)
    assert _row(report, "series_current_peak_primary")["analytical"] == pytest.approx(14.2857, abs=5e-5)
    assert _row(report, "dc_current_port2")["analytical"] == pytest.approx(25.0, rel=1e-12)


def test_differences_have_the_sign_the_netlist_non_idealities_predict(report):
    p1, p2 = _row(report, "power_port1"), _row(report, "power_port2")
    # The netlist dissipates in r_series_p and R_on: less power arrives at port 2 than leaves port 1.
    loss = p1["simulated"] - p2["simulated"]
    assert 0.0 < loss < 0.005 * p1["simulated"]
    i_rms = _row(report, "series_current_rms_primary")["simulated"]
    conduction = i_rms**2 * report["simulation"]["non_idealities"]["r_series_p_Ohm"]
    assert loss == pytest.approx(conduction, rel=0.5)  # the series resistance is the dominant loss
    # The measured phase shift is the commanded one (10 ns edges, mid-points on the ideal instants).
    assert abs(_row(report, "phase_shift_deg")["difference"]) < 0.05


def test_magnetising_current_is_in_the_analytical_model_and_its_neglect_is_reported(report):
    """Default L_m = 1 mH: i_m peaks at n V2 T / (4 L_m) = 2 A (primary), 4 A (secondary)."""
    assert report["analytical_magnetising_inductance_H"] == pytest.approx(1e-3)
    i_m_secondary = report["simulation"]["non_idealities"]["magnetising_current_peak_primary_A"] * 2.0
    assert i_m_secondary == pytest.approx(4.0, rel=1e-12)
    for name in MAGNETISING_AFFECTED:
        row = _row(report, name)
        # With L_m in the analytical model these rows need no allowance and agree like the others.
        assert row["magnetising_current_allowance_relative"] == 0.0 and row["within_tolerance"], name
        assert abs(row["relative_difference"]) < 0.005, name
    # What a model without magnetising current would have said: 4 A less where the secondary bridge switches.
    switching = _row(report, "secondary_switching_current")
    assert switching["analytical"] - switching["analytical_without_magnetising_current"] == pytest.approx(4.0, rel=1e-9)
    assert switching["simulated"] / switching["analytical_without_magnetising_current"] - 1 == pytest.approx(
        0.138, abs=0.01
    )
    peak = _row(report, "secondary_current_peak")
    assert peak["simulated"] / peak["analytical_without_magnetising_current"] - 1 == pytest.approx(0.142, abs=0.01)
    # The series inductor current is on the other side of the magnetising branch and is not affected.
    assert abs(_row(report, "series_current_rms_primary")["relative_difference"]) < 1e-3
    assert "Without magnetising current it gives" in format_crosscheck_table(report)


def test_against_the_model_without_magnetising_current_the_tolerance_is_the_stated_bound(report_neglecting_magnetising):
    r = report_neglecting_magnetising
    assert r["analytical_magnetising_inductance_H"] is None and r["all_within_tolerance"] is True
    for name in MAGNETISING_AFFECTED:
        row = _row(r, name)
        assert row["tolerance_relative"] == pytest.approx(
            row["tolerance_base_relative"] + row["magnetising_current_allowance_relative"]
        )
        assert row["magnetising_current_allowance_relative"] > 0.1, name
    assert _row(r, "secondary_switching_current")["difference"] == pytest.approx(4.0, rel=0.05)
    assert _row(r, "secondary_current_rms")["relative_difference"] == pytest.approx(0.021, abs=0.003)


def test_with_a_negligible_magnetising_current_every_row_meets_its_base_tolerance(report_without_magnetising_current):
    r = report_without_magnetising_current
    assert r["simulation"]["valid"] is True
    outside = [
        (row["quantity"], row["relative_difference"])
        for row in r["rows"]
        if abs(row["relative_difference"]) > row["tolerance_base_relative"]
    ]
    assert not outside, outside
    assert r["max_abs_relative_difference"] < 0.005


def test_report_files_are_written_and_json_serialisable(report):
    path = report["report_path"]
    stored = json.loads(open(path, encoding="utf-8").read())
    assert stored["rows"] == json.loads(json.dumps(report["rows"]))
    assert all(math.isfinite(r["relative_difference"]) for r in stored["rows"])
    table = format_crosscheck_table(report)
    assert table.count("\n| ") == len(report["rows"]) + 1 and "| power_port2 | W | 10000 |" in table


def test_format_table_reports_a_failed_run_without_numbers():
    rows = [
        {
            "quantity": "power_port2",
            "unit": "W",
            "analytical": 10_000.0,
            "simulated": None,
            "difference": None,
            "relative_difference": None,
            "tolerance_relative": 0.01,
            "within_tolerance": False,
            "note": "",
        }
    ]  # no solver needed
    text = format_crosscheck_table(
        {"rows": rows, "simulation": {"level": 1, "status": "solver_failed", "cycles": 12, "max_step_fraction": 400}}
    )
    assert "| power_port2 | W | 10000 | n/a | n/a | n/a | 1 | no |" in text and "solver_failed" in text
