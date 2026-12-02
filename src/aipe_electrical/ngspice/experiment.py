"""One executed ngspice experiment, shared by the topologies: netlist -> solver -> dataset -> summary.

A topology supplies its specification, netlist, dataset builder and summary function; this module
runs the solver and keeps the record every run directory has::

    spec.json          the specification actually used
    metadata.json      what the topology wants recorded with the netlist (timing, switch table, ...)
    circuit.cir        netlist handed to ngspice (hash recorded in run.json)
    circuit.log        solver log
    circuit.raw        solver raw output (binary)
    waveforms.h5       WaveformDataset (HDF5) with units and provenance
    summary.json       the topology's engineering summary, with ``valid`` and ``status``
    run.json           execution record: command, versions, status, hashes, timing

A run that failed is recorded as ``solver_failed``; a run whose summary is not ``valid`` (not a
periodic steady state) says so in ``status`` and ``messages``. Nothing is filled in for a solver
that did not produce it.
"""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from aipe_electrical import __version__ as PACKAGE_VERSION
from aipe_electrical.ngspice.locate import NgspiceInfo
from aipe_electrical.ngspice.runner import run_netlist, sha256_file

__all__ = ["RunResult", "execute", "now", "write_json"]


@dataclass
class RunResult:
    run_dir: str
    spec_sha256: str
    succeeded: bool
    valid: bool
    status: str
    run: dict
    netlist_path: str
    dataset_path: str | None = None
    dataset_sha256: str | None = None
    summary_path: str | None = None
    summary: dict = field(default_factory=dict)
    messages: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def write_json(path: Path, document: Any) -> None:
    path.write_text(json.dumps(document, indent=2, sort_keys=True, default=str), encoding="utf-8")


def execute(
    *,
    spec_dict: dict,
    spec_sha256: str,
    netlist: str,
    metadata: dict,
    out_dir: str | Path,
    producer_id: str,
    build_dataset: Callable[[Any, dict, dict], Any],
    summarise: Callable[[Any], dict] | None,
    ngspice: str | NgspiceInfo | None = None,
    timeout_s: float = 1800.0,
) -> RunResult:
    """Run ``netlist`` and write the run directory.

    ``build_dataset(plot, run_record, metadata)`` turns the solver's transient plot into a
    ``WaveformDataset``; ``summarise(dataset)`` returns the summary dictionary with ``valid``,
    ``status`` and ``steady_state.reason`` (``None`` skips the summary).
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "spec.json").write_text(json.dumps(spec_dict, indent=2, sort_keys=True), encoding="utf-8")
    write_json(out_dir / "metadata.json", metadata)
    started = now()
    run, plot = run_netlist(netlist, out_dir, name="circuit", ngspice=ngspice, timeout_s=timeout_s)
    run_record = {
        **run.to_dict(),
        "started_at": started,
        "finished_at": now(),
        "producer": {"id": producer_id, "version": PACKAGE_VERSION},
    }
    result = RunResult(
        run_dir=str(out_dir),
        spec_sha256=spec_sha256,
        succeeded=run.succeeded,
        valid=False,
        status="solver_failed" if not run.succeeded else "solver_completed",
        run=run_record,
        netlist_path=run.netlist_path,
    )
    if not run.succeeded or plot is None:
        result.messages.append("ngspice did not complete the transient analysis; see circuit.log")
        result.messages.extend(run.errors[:10])
        write_json(out_dir / "run.json", result.to_dict())
        return result
    dataset = build_dataset(plot, run_record, metadata)
    dataset_path = out_dir / "waveforms.h5"
    dataset.save_hdf5(dataset_path)
    result.dataset_path = str(dataset_path)
    result.dataset_sha256 = dataset.sha256()
    run_record["raw_sha256"] = sha256_file(run.raw_path)
    run_record["dataset_sha256"] = result.dataset_sha256
    run_record["dataset_file_sha256"] = sha256_file(dataset_path)
    if summarise is not None:
        summary = summarise(dataset)
        summary["run"] = {
            "run_dir": str(out_dir),
            "netlist_sha256": run.netlist_sha256,
            "solver": run_record["ngspice_version"],
            "dataset": str(dataset_path),
            "dataset_sha256": result.dataset_sha256,
            "warnings": run.warnings[:20],
            "n_warnings": len(run.warnings),
        }
        summary_path = out_dir / "summary.json"
        write_json(summary_path, summary)
        result.summary = summary
        result.summary_path = str(summary_path)
        result.valid = bool(summary.get("valid", False))
        result.status = summary.get("status", result.status)
        if not result.valid:
            result.messages.append(summary["steady_state"]["reason"])
    write_json(out_dir / "run.json", result.to_dict())
    return result
