"""Component Stress of the DAB from the analytical SPS model (needs aipe-core, not numpy)."""

from __future__ import annotations

import hashlib
import json
import math
import subprocess
import sys
from pathlib import Path

import aipe_core
import pytest

from aipe_electrical import __version__
from aipe_electrical import stress as generic
from aipe_electrical.interfaces.cli import main
from aipe_electrical.topologies.dab import sps
from aipe_electrical.topologies.dab import stress as dab_stress

REPO = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).parent / "data" / "core-0.2.0"
CIRCUIT = {"v1": 800.0, "v2": 400.0, "turns_ratio_np_ns": 2.0, "f_sw": 100e3, "l_series_total": 35e-6}
T = 1e-5


def point(power: float = 10e3, l_magnetising: float | None = None, **changes) -> sps.SpsOperatingPoint:
    circuit = {**CIRCUIT, **changes}
    phi = sps.phase_shift_for_power(**circuit, p=power)
    return sps.SpsOperatingPoint(**circuit, phi_rad=phi, l_magnetising=l_magnetising)


@pytest.fixture(scope="module")
def rated():
    return dab_stress.analytical_stress(point())


# ---------------------------------------------------------------- against AIPE-Core's own fixture


def _differences(a, b, path="$", ignore=("description", "id", "provenance", "operating_point")):
    """Structural and numerical (nine significant digits) differences between two document dictionaries."""
    found = []
    if isinstance(a, dict) and isinstance(b, dict):
        for key in sorted(set(a) | set(b)):
            if key in ignore:
                continue
            if key not in a or key not in b:
                found.append(f"{path}.{key}: only in one document")
            else:
                found += _differences(a[key], b[key], f"{path}.{key}", ignore)
    elif isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            return [f"{path}: lengths {len(a)} and {len(b)}"]
        for index, (x, y) in enumerate(zip(a, b, strict=True)):
            found += _differences(x, y, f"{path}[{index}]", ignore)
    elif isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool):
        if abs(a - b) > 1e-8 * max(abs(a), abs(b)) and abs(a - b) > 1e-13:
            found.append(f"{path}: {a!r} and {b!r}")
    elif a != b:
        found.append(f"{path}: {a!r} and {b!r}")
    return found


@pytest.mark.parametrize(
    ("name", "power", "sha256"),
    [
        ("component-stress.json", 10e3, "2f8d95eeb2023ebe07a485378abf97c869f8aa3519de454c74133dbc7ef514fb"),
        ("component-stress-half-load.json", 5e3, "8d3bcafaaf27d5c4c16c6292f84a67a64d9844a8d481c9e67e69db75f108aa59"),
    ],
)
def test_equals_the_fixture_that_core_generates_independently(name, power, sha256):
    """Slots, classes, time shifts, every interval, event, waveform breakpoint and commutation label.

    Texts (descriptions, ids, provenance) and the operating-point record (its id and description) differ by
    design and are left out; the operating-point values are compared separately.
    """
    path = FIXTURES / name
    assert hashlib.sha256(path.read_bytes()).hexdigest() == sha256, "the vendored Core fixture was modified"
    fixture = aipe_core.load_component_stress(path)
    ours = dab_stress.analytical_stress(point(power))
    assert _differences(fixture.to_dict(), ours.to_dict()) == []
    assert ours.operating_point.output_power == pytest.approx(fixture.operating_point.output_power, rel=1e-9)
    assert (ours.operating_point.input_voltage, ours.operating_point.output_voltage) == (800.0, 400.0)
    comparison = generic.compare_stress(fixture, ours)
    assert comparison["all_within_tolerance"] and comparison["max_abs_relative_difference"] < 1e-8


# ---------------------------------------------------------------- the 10 kW benchmark


def test_document_conforms_and_carries_the_benchmark(rated):
    assert aipe_core.validate(rated.to_dict()) == []
    assert (rated.topology, rated.period, rated.switching_periods, rated.periodic) == ("dual-active-bridge", T, 1, True)
    assert rated.provenance.to_dict()["producer"] == {
        "id": "aipe.electrical-design",
        "name": "AIPE Electrical Design",
        "version": __version__,
    }
    assert (rated.provenance.method, rated.provenance.fidelity, rated.provenance.model) == (
        "analytical",
        "ideal_switching",
        sps.MODEL_ID,
    )
    scalars = generic.stress_scalars(rated)
    s1, s5 = scalars["switches"]["switch.s1"], scalars["switches"]["switch.s5"]
    assert s1["current_rms"] == pytest.approx(9.6715, abs=5e-5)  # 13.6775 A / sqrt(2)
    assert s1["current_avg"] == pytest.approx(6.25)  # half of the 12.5 A port-1 current
    assert (s1["current_peak_forward"], s1["current_peak_reverse"]) == (pytest.approx(100 / 7), pytest.approx(-100 / 7))
    assert s5["current_avg"] == pytest.approx(-12.5)  # rectifying: half of the 25 A port-2 current, reverse
    assert s5["current_rms"] == pytest.approx(2 * 13.677530110804833 / math.sqrt(2))
    assert (s1["blocking_voltage"], s5["blocking_voltage"]) == (800.0, 400.0)
    transformer = scalars["magnetics"]["magnetic.transformer"]
    assert transformer["winding_current_rms"] == {
        "winding.primary": pytest.approx(13.6775, abs=5e-5),
        "winding.secondary": pytest.approx(27.3551, abs=5e-5),
    }
    assert transformer["flux_linkage_peak_to_peak"] == pytest.approx(800 * T / 2)  # V2' for half a period
    inductor = scalars["magnetics"]["magnetic.series-inductor"]
    assert inductor["flux_linkage_peak_to_peak"] == pytest.approx(35e-6 * 2 * 100 / 7)
    assert scalars["capacitors"]["capacitor.port1"]["current_rms"] == pytest.approx(
        math.sqrt(13.677530110804833**2 - 12.5**2)
    )
    assert scalars["capacitors"]["capacitor.port2"]["current_rms"] == pytest.approx(
        math.sqrt((2 * 13.677530110804833) ** 2 - 25.0**2)
    )


def test_every_event_is_marked_as_decided_from_the_current_direction(rated):
    for record in rated.switch_classes.values():
        assert record.commutation_basis == "current_direction"
    primary, secondary = (
        rated.switch_classes[dab_stress.PRIMARY_CLASS],
        rated.switch_classes[dab_stress.SECONDARY_CLASS],
    )
    assert [(e.kind, e.time, e.current, e.commutation) for e in primary.events] == [
        ("turn_on", 0.0, pytest.approx(-100 / 7), "soft"),
        ("turn_off", T / 2, pytest.approx(100 / 7), "hard"),
    ]
    assert [(e.kind, e.time, e.current, e.commutation) for e in secondary.events] == [
        ("turn_on", pytest.approx(T / 16), pytest.approx(-200 / 7), "soft"),
        ("turn_off", pytest.approx(T / 16 + T / 2), pytest.approx(200 / 7), "hard"),
    ]
    assert any("necessary condition" in text for text in rated.provenance.assumptions)


def test_slots_two_classes_and_half_period_shifts(rated):
    by_id = {slot.id: slot for slot in rated.switch_slots}
    assert list(by_id) == [f"switch.s{k}" for k in range(1, 9)]
    assert {k: by_id[f"switch.s{k}"].time_shift for k in range(1, 9)} == {
        1: 0.0, 2: T / 2, 3: T / 2, 4: 0.0, 5: 0.0, 6: T / 2, 7: T / 2, 8: 0.0,
    }  # fmt: skip
    assert {slot.symmetry_class for slot in rated.switch_slots[:4]} == {dab_stress.PRIMARY_CLASS}
    assert {slot.group for slot in rated.switch_slots[4:]} == {"secondary-bridge"}
    seen = [slot.id for slot, _ in rated.switches()]
    s2 = next(stress for slot, stress in rated.switches() if slot.id == "switch.s2")
    assert [e.time for e in s2.events_of("turn_on")] == [T / 2]  # the low side turns on half a period later
    assert len(seen) == 8
    transformer = rated.magnetic_slots[1]
    assert [(w.id, w.relative_turns) for w in transformer.windings] == [
        ("winding.primary", 1.0),
        ("winding.secondary", 0.5),
    ]
    assert rated.magnetic_slots[0].inductance == 35e-6 and transformer.inductance is None


def test_port_capacitors_carry_the_alternating_part_of_the_bridge_currents(rated):
    for capacitor in rated.capacitor_classes.values():
        assert capacitor.current.mean() == pytest.approx(0.0, abs=1e-9)
    port1 = rated.capacitor_classes["class.port1-capacitor"].current
    # just after t = 0 the bridge draws i_L(0) = -14.29 A, so the capacitor takes 12.5 A + 14.29 A
    assert port1.values[0] == pytest.approx(12.5 + 100 / 7)
    assert port1.time.count(T / 2) == 2  # the bridge current steps when the primary bridge switches


# ---------------------------------------------------------------- magnetising inductance


def test_magnetising_inductance_changes_the_secondary_side_only():
    plain, with_lm = dab_stress.analytical_stress(point()), dab_stress.analytical_stress(point(l_magnetising=1e-3))
    assert aipe_core.validate(with_lm.to_dict()) == []
    a, b = generic.stress_scalars(plain), generic.stress_scalars(with_lm)
    assert a["switches"]["switch.s1"] == b["switches"]["switch.s1"]
    assert a["magnetics"]["magnetic.series-inductor"] == b["magnetics"]["magnetic.series-inductor"]
    assert a["capacitors"]["capacitor.port1"] == b["capacitors"]["capacitor.port1"]
    s5 = b["switches"]["switch.s5"]
    assert s5["events"]["turn_off"]["current_mean"] == pytest.approx(2 * (100 / 7 + 2))  # 4 A more than without
    assert s5["events"]["turn_on"]["current_mean"] == pytest.approx(-2 * (100 / 7 + 2))
    assert s5["current_avg"] == pytest.approx(-12.5)  # the magnetising current carries no power
    assert b["magnetics"]["magnetic.transformer"]["winding_current_rms"]["winding.secondary"] == pytest.approx(
        sps.secondary_current_rms(point(l_magnetising=1e-3))
    )
    assert b["magnetics"]["magnetic.transformer"]["winding_current_rms"]["winding.primary"] == pytest.approx(
        13.677530110804833
    )
    assert with_lm.magnetic_slots[1].inductance == 1e-3
    assert any("Magnetising inductance 0.001 H" in text for text in with_lm.provenance.assumptions)


# ---------------------------------------------------------------- other operating points


@pytest.mark.parametrize("phi_deg", [-90.0, -45.0, -22.5, 0.0, 5.0, 33.3, 90.0])
@pytest.mark.parametrize("v2", [300.0, 400.0, 480.0])
@pytest.mark.parametrize("l_magnetising", [None, 1e-3])
def test_any_operating_point_conforms_and_balances(phi_deg, v2, l_magnetising):
    op = sps.SpsOperatingPoint.from_degrees(**{**CIRCUIT, "v2": v2}, phi_deg=phi_deg, l_magnetising=l_magnetising)
    stress = dab_stress.analytical_stress(op)
    assert aipe_core.validate(stress.to_dict()) == []
    p, scalars = sps.power(op), generic.stress_scalars(stress)
    switches = scalars["switches"]
    # each high-side position carries half of its port's DC current
    assert switches["switch.s1"]["current_avg"] == pytest.approx(p / (2 * op.v1), abs=1e-9)
    assert switches["switch.s5"]["current_avg"] == pytest.approx(-p / (2 * op.v2), abs=1e-9)
    # the four positions of a bridge see the same stress, shifted
    for k in (2, 3, 4):
        assert switches[f"switch.s{k}"]["current_rms"] == pytest.approx(switches["switch.s1"]["current_rms"], abs=1e-12)
    assert switches["switch.s1"]["current_rms"] == pytest.approx(sps.current_rms(op) / math.sqrt(2), abs=1e-9)
    assert switches["switch.s6"]["current_rms"] == pytest.approx(sps.secondary_current_rms(op) / math.sqrt(2), abs=1e-9)
    assert scalars["capacitors"]["capacitor.port2"]["current_rms"] ** 2 == pytest.approx(
        sps.secondary_current_rms(op) ** 2 - (p / op.v2) ** 2, abs=1e-6
    )
    # the soft/hard labels are the model's current-direction flags
    flags = sps.switching_currents(op)
    turn_on = {
        k: stress.switch_classes[c].events_of("turn_on")[0]
        for k, c in (("p", dab_stress.PRIMARY_CLASS), ("s", dab_stress.SECONDARY_CLASS))
    }
    assert (turn_on["p"].commutation == "soft") == (flags.primary_switching_current <= 0)
    assert (turn_on["s"].commutation == "soft") == (flags.secondary_switching_current >= 0)
    assert turn_on["s"].current == pytest.approx(-flags.secondary_switching_current, abs=1e-9)


def test_reverse_power_makes_port_2_the_input_and_wraps_the_secondary_window():
    stress = dab_stress.analytical_stress(point(-10e3))
    op = stress.operating_point
    assert (op.input_voltage, op.output_voltage, op.output_power) == (400.0, 800.0, pytest.approx(10e3))
    assert "port 2 to port 1" in op.description
    secondary = stress.switch_classes[dab_stress.SECONDARY_CLASS]
    assert [e.kind for e in secondary.events] == ["turn_off", "turn_on"]  # S5 is on across t = 0
    assert secondary.events_of("turn_on")[0].time == pytest.approx(T - T / 16)
    assert secondary.current_avg() == pytest.approx(12.5)  # now inverting: forward conduction


def test_a_hard_turn_on_and_a_reverse_recovery_appear_when_the_current_direction_is_wrong():
    """V2' = 1200 V against V1 = 800 V at light load: the primary bridge loses its current-direction condition."""
    op = sps.SpsOperatingPoint.from_degrees(**{**CIRCUIT, "v2": 600.0}, phi_deg=5.0)
    assert sps.switching_currents(op).primary_zvs_current_direction_ok is False
    primary = dab_stress.analytical_stress(op).switch_classes[dab_stress.PRIMARY_CLASS]
    assert [(e.kind, e.commutation) for e in primary.events] == [
        ("turn_on", "hard"),
        ("turn_off", "soft"),
        ("reverse_recovery", "hard"),
    ]
    assert primary.events_of("reverse_recovery")[0].current < 0


# ---------------------------------------------------------------- the set of design points


def test_design_set_has_rated_partial_load_and_reverse_members_with_roles(tmp_path):
    stress_set = dab_stress.analytical_stress_set(point(l_magnetising=1e-3))
    assert aipe_core.validate(stress_set.to_dict()) == []
    assert [(m.id, m.role, round(m.stress.operating_point.output_power)) for m in stress_set.members] == [
        ("member.rated", "rated", 10000),
        ("member.half-load", "partial_load", 5000),
        ("member.fifth-load", "partial_load", 2000),
        ("member.reverse-rated", "other", 10000),
    ]
    assert all(m.weight is None for m in stress_set.members) and stress_set.weight_basis is None
    assert all(m.stress.magnetic_slots[1].inductance == 1e-3 for m in stress_set.members)
    member, worst = stress_set.worst(lambda s: s.switch_classes[dab_stress.PRIMARY_CLASS].current_rms())
    assert member.role in ("rated", "other") and worst == pytest.approx(9.6715, abs=5e-5)
    # as files: the set refers to one file per member, and Core reads it back
    as_files = dab_stress.analytical_stress_set(point(l_magnetising=1e-3), as_files=True)
    path = generic.write_stress(as_files, tmp_path / "set" / "stress-set.json")
    assert sorted(p.name for p in path.parent.iterdir()) == [
        "fifth-load.json", "half-load.json", "rated.json", "reverse-rated.json", "stress-set.json",
    ]  # fmt: skip
    loaded = aipe_core.load_stress_set(path)
    assert [m.stress for m in loaded.members] == [m.stress for m in as_files.members]


def test_design_set_with_weights_needs_a_weight_basis():
    points = [
        {"id": "member.rated", "role": "rated", "op": point(), "weight": 0.3},
        {"id": "member.half-load", "role": "partial_load", "op": point(5e3), "weight": 0.7},
    ]
    with pytest.raises(ValueError, match="weight_basis"):
        dab_stress.analytical_stress_set(point(), points)
    weighted = dab_stress.analytical_stress_set(point(), points, weight_basis="time")
    assert aipe_core.validate(weighted.to_dict()) == []
    mean = weighted.weighted_mean(lambda s: s.switch_classes[dab_stress.PRIMARY_CLASS].current_rms() ** 2)
    rms = [m.stress.switch_classes[dab_stress.PRIMARY_CLASS].current_rms() ** 2 for m in weighted.members]
    assert mean == pytest.approx(0.3 * rms[0] + 0.7 * rms[1])


# ---------------------------------------------------------------- command line


def test_cli_stress_writes_a_document_that_core_accepts(tmp_path, capsys):
    out = tmp_path / "stress.json"
    assert (
        main(["dab-sps", "stress", "--input", str(REPO / "examples" / "dab-10kw-sps.json"), "--output", str(out)]) == 0
    )
    assert capsys.readouterr().out == ""
    loaded = aipe_core.load_component_stress(out)  # validates
    assert loaded == dab_stress.analytical_stress(point())
    assert (
        main(["dab-sps", "stress", "--input", str(REPO / "examples" / "dab-10kw-sps.json"), "--l-magnetising", "1e-3"])
        == 0
    )
    printed = aipe_core.loads(capsys.readouterr().out)
    assert aipe_core.validate(printed) == [] and printed["slots"]["magnetics"][1]["inductance"]["value"] == 1e-3


def test_cli_stress_set_embeds_on_stdout_and_rejects_bad_input(capsys):
    assert main(["dab-sps", "stress-set", "--v1", "800", "--v2", "400", "--turns-ratio-np-ns", "2", "--f-sw", "100e3",
                 "--l-series-total", "35e-6", "--power", "10000"]) == 0  # fmt: skip
    printed = aipe_core.loads(capsys.readouterr().out)
    assert printed["kind"] == "component-stress-set" and aipe_core.validate(printed) == []
    assert all("stress" in member for member in printed["members"])
    assert main(["dab-sps", "stress", "--v1", "800"]) == 1
    captured = capsys.readouterr()
    assert captured.out == "" and captured.err.startswith("error: ")


def test_cli_names_the_missing_extra_when_aipe_core_is_absent():
    code = (
        "import sys\n"
        "class _Block:\n"
        "    def find_spec(self, name, path=None, target=None):\n"
        "        if name.split('.')[0] == 'aipe_core':\n"
        "            raise ModuleNotFoundError(f'No module named {name!r}', name='aipe_core')\n"
        "sys.meta_path.insert(0, _Block())\n"
        "from aipe_electrical.interfaces.cli import main\n"
        "code = main(['dab-sps', 'analyse', '--input', 'examples/dab-10kw-sps.json'])\n"
        "assert code == 0\n"
        "raise SystemExit(main(['dab-sps', 'stress', '--input', 'examples/dab-10kw-sps.json']))\n"
    )
    cp = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=str(REPO), timeout=60)
    assert cp.returncode == 1, cp.stderr
    assert 'pip install "aipe-electrical[core]"' in cp.stderr
    assert json.loads(cp.stdout)["derived"]["power"]["value"] == pytest.approx(10e3)  # only the analyse output
