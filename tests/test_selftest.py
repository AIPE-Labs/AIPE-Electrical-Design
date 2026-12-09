"""The self-test of an installed package (standard library only; more is checked when the extras are present)."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys

import pytest

from aipe_electrical import __version__, selftest
from aipe_electrical.interfaces.cli import main

HAVE_CORE = all(importlib.util.find_spec(name) is not None for name in ("aipe_core", "jsonschema"))


def test_report_passes_and_says_what_a_pass_means():
    report = selftest.run_self_test()
    assert report["passed"] and report["version"] == __version__
    assert [check["check"] for check in report["checks"]] == ["dab-sps-10kw", "inverter-spwm-100kw", "component-stress"]
    assert all(q["passed"] for check in report["checks"][:2] for q in check["quantities"])
    assert report["checks"][2].get("skipped") is (not HAVE_CORE)
    assert "ngspice" in report["a_pass_does_not_show"] and "crosscheck" in report["a_pass_does_not_show"]
    assert set(report["environment"]["extras"]) == {"sim", "plot", "core"}
    assert json.loads(json.dumps(report)) == report


def test_stored_values_are_the_published_benchmarks():
    dab, inverter = selftest.DAB_10KW_EXPECTED, selftest.INVERTER_100KW_EXPECTED
    assert dab["series_current_rms_A"] == pytest.approx(13.6775, abs=5e-5)
    assert dab["series_current_peak_A"] == pytest.approx(14.2857, abs=5e-5)
    assert dab["max_power_W"] == pytest.approx(22857.1, abs=0.05)
    assert inverter["switch_current_rms_A"] == pytest.approx(113.526, abs=5e-4)
    assert inverter["dc_link_capacitor_current_rms_A"] == pytest.approx(92.969, abs=5e-4)


def test_a_wrong_result_fails_the_test_and_the_command(monkeypatch, capsys):
    monkeypatch.setitem(selftest.INVERTER_100KW_EXPECTED, "switch_current_rms_A", 113.6)
    report = selftest.run_self_test()
    assert not report["passed"] and not report["checks"][1]["passed"] and report["checks"][0]["passed"]
    assert main(["self-test"]) == 1
    assert json.loads(capsys.readouterr().out)["passed"] is False


def test_a_crash_inside_a_check_is_a_failed_check(monkeypatch):
    monkeypatch.setitem(selftest.DAB_10KW, "l_series_total", 0.0)
    report = selftest.run_self_test()
    assert not report["passed"] and "error" in report["checks"][0]


def test_ngspice_is_reported_but_never_required(monkeypatch):
    monkeypatch.setenv("PATH", "")
    monkeypatch.setenv("AIPE_NGSPICE", "/nonexistent/ngspice")
    monkeypatch.delenv("AIPE_TOOLS_DIR", raising=False)
    report = selftest.run_self_test()
    assert report["passed"]
    if not report["environment"]["ngspice"]["found"]:
        assert "needed only for" in report["environment"]["ngspice"]["note"]


def test_command_runs_from_an_empty_directory(tmp_path):
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(p for p in sys.path if p)}
    done = subprocess.run(
        [sys.executable, "-m", "aipe_electrical.interfaces.cli", "self-test", "--output", "report.json"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stderr
    assert json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))["passed"] is True
