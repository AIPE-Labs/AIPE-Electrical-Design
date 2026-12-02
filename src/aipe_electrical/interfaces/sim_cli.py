"""Simulation and control commands of ``aipe-electrical`` (moved from ``aipe-sim``).

    aipe-electrical ngspice doctor                    locate and numerically qualify ngspice
    aipe-electrical dab-sim default-spec              print the default Level 1 specification (YAML)
    aipe-electrical dab-sim netlist --spec FILE       print the generated ngspice netlist
    aipe-electrical dab-sim run --spec FILE --out D   execute the experiment and write the run directory
    aipe-electrical dab-sim analyse --run D           recompute summary.json from a stored run
    aipe-electrical dab-sim crosscheck --out D        analytical model against an executed ngspice run
    aipe-electrical dab-control design                design the SPS voltage/current loops (coefficients, margins)
    aipe-electrical dab-control simulate --out D      closed-loop host simulation (JSON, HDF5 traces, figures)
    aipe-electrical dab-control verify --out D        power law of the control plant against ngspice Level 1 runs
    aipe-electrical dab-sps stress --input F          Component Stress (AIPE-Core 0.2) from the analytical model
    aipe-electrical dab-sps stress-set --input F      the same at the design's operating points
    aipe-electrical dab-sim stress --run D            Component Stress reduced from an executed run

These commands need the ``sim`` extra (numpy, h5py, PyYAML) and, where a solver is executed, an
ngspice installation; the ``stress`` commands need the ``core`` extra (aipe-core), and ``dab-sps
stress`` nothing else. They keep the output and the exit codes they had as ``aipe-sim``: each
prints its own text (JSON, YAML or a netlist) and returns ``0`` for a valid result, ``1`` when the
solver is missing or failed, ``2`` when the solver completed but the result is not valid. Nothing
is imported from the optional dependencies until one of these commands runs, so the analytical
commands stay standard-library only.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SCENARIO_NAMES = ("fault", "input_sag", "nominal")  # keys of control_baseline.SCENARIOS (checked by the tests)


def _load_mapping(path: str) -> dict:
    text = Path(path).read_text(encoding="utf-8")
    if path.lower().endswith((".yaml", ".yml")):
        import yaml

        return yaml.safe_load(text)
    return json.loads(text)


def _load_spec(path: str | None):
    from aipe_electrical.topologies.dab.spec import DabCircuitSpec

    return DabCircuitSpec.from_dict(_load_mapping(path)) if path else DabCircuitSpec()


def _load_design(path: str | None):
    from aipe_electrical.topologies.dab.control_baseline import ControlDesign

    return ControlDesign.from_dict(_load_mapping(path)) if path else ControlDesign()


def cmd_doctor(args: argparse.Namespace) -> int:
    from aipe_electrical.ngspice.locate import locate_ngspice, qualify_ngspice

    info = locate_ngspice(args.ngspice)
    if info is None:
        print(
            json.dumps({"ngspice": None, "message": "ngspice not found; set AIPE_NGSPICE or install ngspice"}, indent=2)
        )
        return 1
    qualify_ngspice(info, Path(args.workdir) if args.workdir else None)
    print(json.dumps({"ngspice": info.to_dict()}, indent=2, default=str))
    return 0 if info.qualified else 2


def cmd_default_spec(args: argparse.Namespace) -> int:
    import yaml

    from aipe_electrical.topologies.dab.spec import DabCircuitSpec

    print(yaml.safe_dump(DabCircuitSpec().to_dict(), sort_keys=False))
    return 0


def cmd_netlist(args: argparse.Namespace) -> int:
    from aipe_electrical.topologies.dab.netlist import build_dab_netlist

    spec = _load_spec(args.spec)
    text = build_dab_netlist(spec)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8", newline="\n")
    else:
        sys.stdout.write(text)
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    from aipe_electrical.topologies.dab import sps
    from aipe_electrical.topologies.dab.crosscheck import operating_point_of
    from aipe_electrical.topologies.dab.run import run_dab

    spec = _load_spec(args.spec)
    if args.cycles:
        spec.sim.cycles = args.cycles
    if args.max_step_fraction:
        spec.sim.max_step_fraction = args.max_step_fraction
    if args.analytic_start:
        # Lossless SPS series current at the time origin, so the run starts on the periodic orbit instead of
        # spending tens of cycles decaying a start-up offset.
        spec.sim.use_initial_conditions = True
        spec.sim.initial_series_current = sps.current_at(operating_point_of(spec), 0.0, "centre")
    result = run_dab(spec, args.out, ngspice=args.ngspice)
    brief = {
        "run_dir": result.run_dir,
        "succeeded": result.succeeded,
        "valid": result.valid,
        "status": result.status,
        "messages": result.messages,
        "spec_sha256": result.spec_sha256,
    }
    if result.summary:
        ports = result.summary.get("ports", {})
        brief["p_in_W"] = ports.get("port1", {}).get("power_avg", {}).get("value")
        brief["p_out_W"] = ports.get("port2", {}).get("power_avg", {}).get("value")
        brief["i_L_rms_A"] = result.summary.get("series_path", {}).get("i_L_rms", {}).get("value")
    print(json.dumps(brief, indent=2, default=str))
    # 0: valid periodic steady state; 1: solver failed; 2: solver completed but the result is not valid.
    if not result.succeeded:
        return 1
    return 0 if result.valid else 2


def cmd_analyse(args: argparse.Namespace) -> int:
    from aipe_electrical.topologies.dab.run import reanalyse

    summary = reanalyse(args.run)
    print(
        json.dumps(
            {
                "valid": summary.get("valid"),
                "status": summary.get("status"),
                "steady_state": summary.get("steady_state", {}).get("reason"),
            },
            indent=2,
        )
    )
    return 0 if summary.get("valid") else 2


def cmd_control_design(args: argparse.Namespace) -> int:
    from aipe_electrical.topologies.dab.control_baseline import design_controllers

    design = _load_design(args.design)
    controllers = design_controllers(design)
    print(
        json.dumps(
            {"design_sha256": design.sha256(), "design": design.to_dict(), "controllers": controllers.report},
            indent=2,
            default=str,
        )
    )
    return 0 if all(loop["closed_loop_stable"] for loop in controllers.report["loops"].values()) else 2


def cmd_control_simulate(args: argparse.Namespace) -> int:
    from aipe_electrical.topologies.dab.control_baseline import SCENARIOS, run_baseline

    design = _load_design(args.design)
    scenarios = tuple(args.scenario) if args.scenario else tuple(SCENARIOS)
    summary = run_baseline(design, args.out, scenarios=scenarios, figures=not args.no_figure)
    brief = {
        "out_dir": args.out,
        "design_sha256": summary["design_sha256"],
        "summary": summary.get("summary_path"),
        "loops": {
            name: {
                k: loop[k] for k in ("gain_crossover_hz", "phase_margin_deg", "gain_margin_db", "closed_loop_stable")
            }
            for name, loop in summary["controllers"]["loops"].items()
        },
        "scenarios": {
            name: {
                "final_mode": entry["final_mode"],
                "trips": [t["cause"] for t in entry["trips"]],
                "figure": entry.get("figure"),
            }
            for name, entry in summary["scenarios"].items()
        },
    }
    print(json.dumps(brief, indent=2, default=str))
    return 0


def cmd_control_verify(args: argparse.Namespace) -> int:
    from aipe_electrical.topologies.dab.crosscheck import compare_power_with_ngspice, format_comparison_table

    phi = tuple(args.phi) if args.phi else (10.0, 22.5, 35.0)
    report = compare_power_with_ngspice(phi, args.out, ngspice=args.ngspice, cycles=args.cycles)
    sys.stdout.write(format_comparison_table(report))
    print(
        json.dumps(
            {
                "all_valid": report["all_valid"],
                "max_abs_rel_err_p2": report["max_abs_rel_err_p2"],
                "report": report["report_path"],
            },
            indent=2,
        )
    )
    return 0 if report["all_valid"] else 1


def cmd_crosscheck(args: argparse.Namespace) -> int:
    from aipe_electrical.topologies.dab.crosscheck import crosscheck_operating_point, format_crosscheck_table

    spec = _load_spec(args.spec)
    report = crosscheck_operating_point(
        spec, args.out, ngspice=args.ngspice, cycles=args.cycles, include_magnetising=not args.neglect_magnetising
    )
    sys.stdout.write(format_crosscheck_table(report))
    print(
        json.dumps(
            {
                "valid": report["simulation"]["valid"],
                "status": report["simulation"]["status"],
                "all_within_tolerance": report["all_within_tolerance"],
                "max_abs_relative_difference": report["max_abs_relative_difference"],
                "component_stress": {
                    key: value
                    for key, value in report["component_stress"].items()
                    if key in ("available", "all_within_tolerance", "max_abs_relative_difference", "reason")
                },
                "report": report["report_path"],
            },
            indent=2,
        )
    )
    # 0: valid run, every quantity inside its tolerance; 1: solver failed; 2: not valid or outside a tolerance.
    if not report["simulation"]["succeeded"]:
        return 1
    return 0 if report["all_within_tolerance"] else 2


def _emit(document, output: str | None) -> None:
    """Write a Core document (typed object) with Core's own serialiser, to a file or to stdout."""
    from aipe_electrical import stress as generic

    if output:
        generic.write_stress(document, output)
    else:
        core = generic.require_core()
        diagnostics = core.validate(document.to_dict())
        if diagnostics:
            raise ValueError("Component Stress does not conform to AIPE-Core: " + "; ".join(diagnostics[:10]))
        sys.stdout.write(core.dumps(document))


def _sps_operating_point(args: argparse.Namespace):
    from aipe_electrical.interfaces import json_io

    payload: dict = {}
    if args.input is not None:
        payload.update(_load_mapping(str(args.input)))
    phase_keys = ("phi_deg", "phi_rad", "power_W")
    if any(getattr(args, key, None) is not None for key in phase_keys):
        for key in phase_keys:
            payload.pop(key, None)
    for key in ("v1_V", "v2_V", "turns_ratio_np_ns", "f_sw_Hz", "l_series_total_H", "l_magnetising_H", *phase_keys):
        if getattr(args, key, None) is not None:
            payload[key] = getattr(args, key)
    return json_io.sps_operating_point_from_dict(payload)[0]


def cmd_sps_stress(args: argparse.Namespace) -> int:
    from aipe_electrical.topologies.dab import stress

    _emit(stress.analytical_stress(_sps_operating_point(args)), args.output)
    return 0


def cmd_sps_stress_set(args: argparse.Namespace) -> int:
    from aipe_electrical.topologies.dab import stress

    # With --output the members are separate files next to the set; on stdout they are embedded.
    _emit(stress.analytical_stress_set(_sps_operating_point(args), as_files=bool(args.output)), args.output)
    return 0


def cmd_sim_stress(args: argparse.Namespace) -> int:
    from aipe_electrical.topologies.dab import stress

    _emit(stress.simulated_stress(args.run, cycles=args.cycles, linear_tolerance=args.linear_tolerance), args.out)
    return 0


def add_sps_stress_commands(sps_commands: argparse._SubParsersAction, add_inputs) -> None:
    """Register ``dab-sps stress`` and ``dab-sps stress-set``; ``add_inputs(parser)`` adds the operating-point flags."""
    p = sps_commands.add_parser(
        "stress", help="Component Stress (AIPE-Core 0.2) of one operating point from the analytical model"
    )
    add_inputs(p)
    p.set_defaults(sim_func=cmd_sps_stress)
    p = sps_commands.add_parser(
        "stress-set",
        help="Component Stress Set of the design points derived from the rated point (rated, partial loads, reverse)",
    )
    add_inputs(p)
    p.set_defaults(sim_func=cmd_sps_stress_set)


def _inverter_operating_point(args: argparse.Namespace):
    from aipe_electrical.interfaces import json_io

    payload: dict = {}
    if args.input is not None:
        payload.update(_load_mapping(str(args.input)))
    if any(getattr(args, key, None) is not None for key in json_io.INVERTER_ANGLE_KEYS):
        for key in json_io.INVERTER_ANGLE_KEYS:
            payload.pop(key, None)
    for key in (*json_io.INVERTER_KEYS, *json_io.INVERTER_ANGLE_KEYS):
        if getattr(args, key, None) is not None:
            payload[key] = getattr(args, key)
    return json_io.inverter_operating_point_from_dict(payload)


def cmd_inverter_stress(args: argparse.Namespace) -> int:
    from aipe_electrical.topologies.three_phase_inverter import stress

    _emit(stress.analytical_stress(_inverter_operating_point(args)), args.output)
    return 0


def cmd_inverter_stress_set(args: argparse.Namespace) -> int:
    from aipe_electrical.topologies.three_phase_inverter import stress

    _emit(stress.analytical_stress_set(_inverter_operating_point(args), as_files=bool(args.output)), args.output)
    return 0


def add_inverter_stress_commands(inverter_commands: argparse._SubParsersAction, add_inputs) -> None:
    """Register ``inverter-spwm stress`` and ``inverter-spwm stress-set``."""
    p = inverter_commands.add_parser(
        "stress", help="Component Stress (AIPE-Core 0.2) of one operating point from the switched model"
    )
    add_inputs(p)
    p.set_defaults(sim_func=cmd_inverter_stress)
    p = inverter_commands.add_parser(
        "stress-set", help="Component Stress Set: the rated point with half and one-fifth load"
    )
    add_inputs(p)
    p.set_defaults(sim_func=cmd_inverter_stress_set)


def _load_inverter_spec(args: argparse.Namespace):
    from aipe_electrical.topologies.three_phase_inverter.crosscheck import REFERENCE_POINTS, reference_spec
    from aipe_electrical.topologies.three_phase_inverter.spec import InverterCircuitSpec

    if getattr(args, "spec", None):
        return InverterCircuitSpec.from_dict(_load_mapping(args.spec))
    return reference_spec(REFERENCE_POINTS[getattr(args, "point", None) or "100kw"])


def cmd_inverter_default_spec(args: argparse.Namespace) -> int:
    import yaml

    print(yaml.safe_dump(_load_inverter_spec(args).to_dict(), sort_keys=False))
    return 0


def cmd_inverter_netlist(args: argparse.Namespace) -> int:
    from aipe_electrical.topologies.three_phase_inverter.netlist import build_inverter_netlist

    text = build_inverter_netlist(_load_inverter_spec(args))
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8", newline="\n")
    else:
        sys.stdout.write(text)
    return 0


def cmd_inverter_run(args: argparse.Namespace) -> int:
    from aipe_electrical.topologies.three_phase_inverter.run import run_inverter

    result = run_inverter(_load_inverter_spec(args), args.out, ngspice=args.ngspice)
    brief = {
        "run_dir": result.run_dir,
        "succeeded": result.succeeded,
        "valid": result.valid,
        "status": result.status,
        "messages": result.messages,
        "spec_sha256": result.spec_sha256,
        "solver_s": result.run.get("duration_s"),
    }
    if result.summary.get("dc_link"):
        brief["p_dc_W"] = result.summary["dc_link"]["power_avg"]["value"]
        brief["p_ac_W"] = result.summary["ac_side"]["power_avg"]["value"]
        brief["i_phase_rms_A"] = result.summary["phases"]["a"]["current_rms"]["value"]
    print(json.dumps(brief, indent=2, default=str))
    if not result.succeeded:
        return 1
    return 0 if result.valid else 2


def cmd_inverter_sim_stress(args: argparse.Namespace) -> int:
    from aipe_electrical.topologies.three_phase_inverter import stress

    _emit(stress.simulated_stress(args.run, linear_tolerance=args.linear_tolerance), args.out)
    return 0


def cmd_inverter_crosscheck(args: argparse.Namespace) -> int:
    from aipe_electrical.topologies.three_phase_inverter.crosscheck import (
        crosscheck_operating_point,
        format_crosscheck_table,
    )

    report = crosscheck_operating_point(_load_inverter_spec(args), args.out, ngspice=args.ngspice)
    sys.stdout.write(format_crosscheck_table(report))
    print(
        json.dumps(
            {
                "valid": report["simulation"]["valid"],
                "status": report["simulation"]["status"],
                "all_within_tolerance": report["all_within_tolerance"],
                "max_abs_relative_difference": report["max_abs_relative_difference"],
                "component_stress": {
                    key: value
                    for key, value in report["component_stress"].items()
                    if key in ("available", "all_within_tolerance", "max_abs_relative_difference", "reason")
                },
                "timing": report["timing"],
                "report": report["report_path"],
            },
            indent=2,
        )
    )
    if not report["simulation"]["succeeded"]:
        return 1
    return 0 if report["all_within_tolerance"] else 2


def cmd_inverter_control_design(args: argparse.Namespace) -> int:
    from aipe_electrical.topologies.three_phase_inverter.control import design_dq_current_loop

    spec = _load_inverter_spec(args)
    design = design_dq_current_loop(
        l_phase=spec.l_phase,
        r_phase=args.r_phase if args.r_phase is not None else spec.r_phase,
        f_sw=spec.pulses * spec.f_out,
        v_dc=spec.v_dc,
        crossover_hz=args.crossover_hz,
    )
    print(json.dumps(design, indent=2, default=str))
    return 0 if design["margins"]["closed_loop_stable"] else 2


def _add_inverter_commands(commands: argparse._SubParsersAction) -> None:
    sim = commands.add_parser(
        "inverter-sim", help="executed ngspice simulation of the three-phase inverter (needs the sim extra)"
    )
    sub = sim.add_subparsers(dest="inverter_sim_command", required=True)

    def circuit(parser: argparse.ArgumentParser) -> None:
        parser.add_argument("--spec", help="InverterCircuitSpec JSON/YAML file")
        parser.add_argument(
            "--point", choices=["100kw", "10kw"], help="reference point when no --spec is given (default 100kw)"
        )

    p = sub.add_parser("default-spec", help="print the specification of a reference point (YAML)")
    circuit(p)
    p.set_defaults(sim_func=cmd_inverter_default_spec)
    p = sub.add_parser("netlist", help="print or write the generated ngspice netlist")
    circuit(p)
    p.add_argument("--out")
    p.set_defaults(sim_func=cmd_inverter_netlist)
    p = sub.add_parser("run", help="execute the experiment and write the run directory")
    circuit(p)
    p.add_argument("--out", required=True)
    p.add_argument("--ngspice")
    p.set_defaults(sim_func=cmd_inverter_run)
    p = sub.add_parser("stress", help="Component Stress (AIPE-Core 0.2) reduced from a stored, valid run")
    p.add_argument("--run", required=True, help="run directory written by inverter-sim run")
    p.add_argument("--out", help="write the document to this file instead of stdout")
    p.add_argument(
        "--linear-tolerance",
        type=float,
        default=1e-4,
        help="merge solver samples within this fraction of a channel's largest magnitude of a straight line "
        "(default 1e-4; 0 keeps every sample, about 25 MB)",
    )
    p.set_defaults(sim_func=cmd_inverter_sim_stress)
    p = sub.add_parser("crosscheck", help="compare the switched analytical model with an executed run")
    circuit(p)
    p.add_argument("--out", required=True)
    p.add_argument("--ngspice")
    p.set_defaults(sim_func=cmd_inverter_crosscheck)

    control = commands.add_parser(
        "inverter-control", help="dq current-loop baseline of the three-phase inverter (needs the sim extra)"
    )
    control_sub = control.add_subparsers(dest="inverter_control_command", required=True)
    p = control_sub.add_parser("design", help="PI gains of the dq current loop and its z-plane margins")
    circuit(p)
    p.add_argument("--r-phase", type=float, help="phase resistance for the design, Ohm (default: the specification's)")
    p.add_argument(
        "--crossover-hz", type=float, help="loop crossover (default: a twentieth of the switching frequency)"
    )
    p.set_defaults(sim_func=cmd_inverter_control_design)


def add_commands(commands: argparse._SubParsersAction) -> None:
    """Register the simulation and control commands on the ``aipe-electrical`` command parser."""
    ngspice = commands.add_parser("ngspice", help="ngspice installation (needs the sim extra)")
    ngspice_sub = ngspice.add_subparsers(dest="ngspice_command", required=True)
    doctor = ngspice_sub.add_parser("doctor", help="locate and numerically qualify ngspice")
    doctor.add_argument("--ngspice", help="explicit path to ngspice_con/ngspice")
    doctor.add_argument("--workdir", help="directory for the qualification run")
    doctor.set_defaults(sim_func=cmd_doctor)

    dab = commands.add_parser(
        "dab-sim", help="executed ngspice simulation of the DAB switching circuit (needs the sim extra)"
    )
    dab_sub = dab.add_subparsers(dest="dab_sim_command", required=True)
    p = dab_sub.add_parser("default-spec", help="print the default Level 1 specification (YAML)")
    p.set_defaults(sim_func=cmd_default_spec)
    p = dab_sub.add_parser("netlist", help="print or write the generated ngspice netlist")
    p.add_argument("--spec", help="DabCircuitSpec JSON/YAML file (default: the 10 kW Level 1 benchmark)")
    p.add_argument("--out")
    p.set_defaults(sim_func=cmd_netlist)
    p = dab_sub.add_parser("run", help="execute a DAB experiment and write the run directory")
    p.add_argument("--spec")
    p.add_argument("--out", required=True)
    p.add_argument("--ngspice")
    p.add_argument("--cycles", type=int)
    p.add_argument("--max-step-fraction", type=int)
    p.add_argument(
        "--analytic-start",
        action="store_true",
        help="start from the analytical lossless SPS series current (reaches steady state within a few cycles)",
    )
    p.set_defaults(sim_func=cmd_run)
    p = dab_sub.add_parser("analyse", help="recompute the summary of a stored run")
    p.add_argument("--run", required=True)
    p.set_defaults(sim_func=cmd_analyse)
    p = dab_sub.add_parser("stress", help="Component Stress (AIPE-Core 0.2) reduced from a stored, valid run")
    p.add_argument("--run", required=True, help="run directory written by dab-sim run")
    p.add_argument("--out", help="write the document to this file instead of stdout")
    p.add_argument(
        "--cycles", type=int, default=1, help="switching periods taken from the end of the steady-state window"
    )
    p.add_argument(
        "--linear-tolerance",
        type=float,
        default=0.0,
        help="merge solver samples within this fraction of a channel's largest magnitude of a straight line "
        "(default 0: every sample is kept)",
    )
    p.set_defaults(sim_func=cmd_sim_stress)
    p = dab_sub.add_parser(
        "crosscheck", help="compare the analytical SPS model with an executed run, quantity by quantity"
    )
    p.add_argument("--spec")
    p.add_argument("--out", required=True)
    p.add_argument("--ngspice")
    p.add_argument("--cycles", type=int, default=12)
    p.add_argument(
        "--neglect-magnetising",
        action="store_true",
        help="compare against the analytical model without magnetising current (wider tolerance on secondary rows)",
    )
    p.set_defaults(sim_func=cmd_crosscheck)

    control = commands.add_parser(
        "dab-control", help="digital SPS control baseline of the DAB, host-side models (needs the sim extra)"
    )
    control_sub = control.add_subparsers(dest="dab_control_command", required=True)
    p = control_sub.add_parser("design", help="design both loops and print coefficients and z-plane margins")
    p.add_argument("--design", help="ControlDesign JSON/YAML file (defaults to the 10 kW baseline)")
    p.set_defaults(sim_func=cmd_control_design)
    p = control_sub.add_parser("simulate", help="closed-loop host simulation of the canonical scenarios")
    p.add_argument("--design")
    p.add_argument("--out", required=True)
    p.add_argument("--scenario", action="append", choices=sorted(SCENARIO_NAMES), help="repeatable; default: all")
    p.add_argument("--no-figure", action="store_true")
    p.set_defaults(sim_func=cmd_control_simulate)
    p = control_sub.add_parser("verify", help="compare the power law of the control plant with ngspice Level 1 runs")
    p.add_argument("--out", required=True)
    p.add_argument(
        "--phi", type=float, action="append", help="phase shift in degrees; repeatable (default 10, 22.5, 35)"
    )
    p.add_argument("--ngspice")
    p.add_argument("--cycles", type=int, default=12)
    p.set_defaults(sim_func=cmd_control_verify)

    _add_inverter_commands(commands)


def run(args: argparse.Namespace) -> int:
    """Execute a simulation or control command; a missing optional dependency is reported, not raised."""
    try:
        return args.sim_func(args)
    except ModuleNotFoundError as exc:
        if exc.name not in ("numpy", "h5py", "yaml", "matplotlib", "aipe_core", "jsonschema"):
            raise
        extra = {"matplotlib": "plot", "aipe_core": "core", "jsonschema": "core"}.get(exc.name, "sim")
        print(
            f'error: this command needs {exc.name}; install it with: pip install "aipe-electrical[{extra}]"',
            file=sys.stderr,
        )
        return 1
    except (ValueError, OSError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
