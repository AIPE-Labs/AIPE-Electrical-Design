"""Analytical against simulated: the parts of a cross-check every topology shares (standard library only).

A topology's ``crosscheck`` module runs its circuit, picks the quantities and their tolerances and
writes its report; rows, the table and the Component Stress comparison are made here.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

__all__ = ["component_stress_check", "format_rows", "format_stress_note", "make_row", "summarise_rows"]


def make_row(
    quantity: str, unit: str, analytical: float, simulated: float | None, tolerance: float, note: str = "", **extra: Any
) -> dict[str, Any]:
    """One row: analytical and simulated value, difference, difference relative to the analytical value,
    the stated tolerance and whether the row is inside it. ``simulated=None`` (no valid run) is outside."""
    difference = None if simulated is None else simulated - analytical
    relative = None if simulated is None or analytical == 0 else difference / abs(analytical)
    return {
        "quantity": quantity,
        "unit": unit,
        "analytical": analytical,
        "simulated": simulated,
        "difference": difference,
        "relative_difference": relative,
        "tolerance_relative": tolerance,
        "within_tolerance": relative is not None and abs(relative) <= tolerance,
        "note": note,
        **extra,
    }


def summarise_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """``all_within_tolerance`` and ``max_abs_relative_difference`` of a list of rows."""
    values = [abs(r["relative_difference"]) for r in rows if r["relative_difference"] is not None]
    return {
        "all_within_tolerance": all(r["within_tolerance"] for r in rows),
        "max_abs_relative_difference": max(values, default=None),
    }


def format_rows(rows: list[dict[str, Any]]) -> list[str]:
    """Markdown table lines of cross-check rows."""
    lines = [
        "| quantity | unit | analytical | simulated | difference | difference (%) | tolerance (%) | within |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for r in rows:
        head = f"| {r['quantity']} | {r['unit']} | {r['analytical']:.6g} |"
        tolerance = f"{r['tolerance_relative'] * 100:.3g}"
        if r["simulated"] is None or r["relative_difference"] is None:
            simulated = "n/a" if r["simulated"] is None else f"{r['simulated']:.6g}"
            lines.append(f"{head} {simulated} | n/a | n/a | {tolerance} | no |")
        else:
            lines.append(
                f"{head} {r['simulated']:.6g} | {r['difference']:+.4g} | {r['relative_difference'] * 100:+.3f} | "
                f"{tolerance} | {'yes' if r['within_tolerance'] else 'no'} |"
            )
    return lines


def component_stress_check(build_analytical, build_simulated, valid: bool, out: Path) -> dict[str, Any]:
    """Component Stress (AIPE-Core 0.2) of the same point from both models, compared as a consumer reads it.

    ``build_analytical()`` and ``build_simulated()`` return the two ``aipe_core.ComponentStress``
    documents. Writes ``stress-analytical.json``, ``stress-simulated.json`` and ``stress-comparison.md``
    into ``out``. Without aipe-core (extra ``core``), or without a valid run, the check is reported as
    not available and the cross-check stands on its rows.
    """
    try:
        from aipe_electrical import stress as generic

        generic.require_core()
    except ModuleNotFoundError as exc:
        return {"available": False, "reason": str(exc)}
    if not valid:
        return {"available": False, "reason": "the run is not a valid periodic steady state"}
    analytical, simulated = build_analytical(), build_simulated()
    generic.write_stress(analytical, out / "stress-analytical.json")
    generic.write_stress(simulated, out / "stress-simulated.json")
    comparison = generic.compare_stress(analytical, simulated)
    (out / "stress-comparison.md").write_text(generic.format_comparison(comparison), encoding="utf-8", newline="\n")
    worst = max(comparison["rows"], key=lambda r: abs(r["relative_difference"]))
    return {
        "available": True,
        "all_within_tolerance": comparison["all_within_tolerance"],
        "max_abs_relative_difference": comparison["max_abs_relative_difference"],
        "largest_difference": {k: worst[k] for k in ("slot", "quantity", "reference", "other", "relative_difference")},
        "rows_compared": len(comparison["rows"]),
        "mismatches": comparison["mismatches"],
        "rows": comparison["rows"],
        "documents": {
            "analytical": str(out / "stress-analytical.json"),
            "simulated": str(out / "stress-simulated.json"),
            "comparison": str(out / "stress-comparison.md"),
        },
    }


def format_stress_note(stress: dict[str, Any] | None) -> list[str]:
    """Lines that report the Component Stress comparison under a cross-check table."""
    if not stress:
        return []
    if not stress.get("available"):
        return ["", f"Component Stress comparison not made: {stress['reason']}."]
    worst = stress["largest_difference"]
    verdict = "all within tolerance" if stress["all_within_tolerance"] else "NOT all within tolerance"
    return [
        "",
        f"Component Stress (AIPE-Core 0.2) of the same point from both models: {stress['rows_compared']} "
        f"quantities compared per slot, {verdict}; largest difference {worst['relative_difference'] * 100:+.3f} % "
        f"({worst['slot']}, {worst['quantity']}: {worst['reference']:.6g} analytical, {worst['other']:.6g} simulated)."
        + "".join(f" MISMATCH: {text}." for text in stress["mismatches"]),
    ]
