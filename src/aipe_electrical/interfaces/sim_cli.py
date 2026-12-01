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

These commands need the ``sim`` extra (numpy, h5py, PyYAML) and, where a solver is executed, an
ngspice installation. They keep the output and the exit codes they had as ``aipe-sim``: each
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
                "report": report["report_path"],
            },
            indent=2,
        )
    )
    # 0: valid run, every quantity inside its tolerance; 1: solver failed; 2: not valid or outside a tolerance.
    if not report["simulation"]["succeeded"]:
        return 1
    return 0 if report["all_within_tolerance"] else 2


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


def run(args: argparse.Namespace) -> int:
    """Execute a simulation or control command; a missing optional dependency is reported, not raised."""
    try:
        return args.sim_func(args)
    except ModuleNotFoundError as exc:
        if exc.name not in ("numpy", "h5py", "yaml", "matplotlib"):
            raise
        extra = "plot" if exc.name == "matplotlib" else "sim"
        print(
            f'error: this command needs {exc.name}; install it with: pip install "aipe-electrical[{extra}]"',
            file=sys.stderr,
        )
        return 1
    except (ValueError, OSError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
