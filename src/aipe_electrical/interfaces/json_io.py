"""JSON-friendly dictionaries in and out of the analytical models.

Input keys carry explicit SI unit suffixes (``v1_V``, ``f_sw_Hz``, ``l_series_total_H``,
``phi_rad`` / ``phi_deg`` / ``power_W``). Outputs are plain ``dict`` objects that
``json.dumps`` accepts without a custom encoder.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from aipe_electrical.analysis import dcdc, losses
from aipe_electrical.topologies.dab import sps as dab_sps
from aipe_electrical.topologies.dab import sweep as dab_sps_sweep
from aipe_electrical.topologies.three_phase_inverter import spwm as inverter_spwm

__all__ = [
    "DCDC_TOPOLOGIES",
    "analyse_inverter_spwm",
    "analyse_sps",
    "buck_losses",
    "dcdc_design",
    "design_sps",
    "sps_operating_point_from_dict",
    "sps_sweep",
    "sps_waveform",
]

SPS_CIRCUIT_KEYS = ("v1_V", "v2_V", "turns_ratio_np_ns", "f_sw_Hz", "l_series_total_H")
SPS_PHASE_KEYS = ("phi_rad", "phi_deg", "power_W")


def _number(payload: Mapping[str, Any], key: str) -> float:
    if key not in payload:
        raise ValueError(f"missing required key '{key}'")
    value = payload[key]
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"'{key}' must be a finite number, got {value!r}")
    return float(value)


def _optional_number(payload: Mapping[str, Any], key: str, default: float) -> float:
    return _number(payload, key) if payload.get(key) is not None else default


def _optional_magnetising(payload: Mapping[str, Any]) -> float | None:
    return _number(payload, "l_magnetising_H") if payload.get("l_magnetising_H") is not None else None


def sps_operating_point_from_dict(payload: Mapping[str, Any]) -> tuple[dab_sps.SpsOperatingPoint, str]:
    """Build an operating point; the phase shift comes from exactly one of ``phi_rad``, ``phi_deg`` or ``power_W``.

    The optional key ``l_magnetising_H`` adds a magnetising inductance (see :mod:`aipe_electrical.topologies.dab.sps`).

    Returns ``(operating_point, phase_shift_source)`` where the source is ``"phi_rad"``,
    ``"phi_deg"`` or ``"solved for power_W"``.
    """
    given = [key for key in SPS_PHASE_KEYS if payload.get(key) is not None]
    if len(given) != 1:
        raise ValueError(f"give exactly one of {', '.join(SPS_PHASE_KEYS)}; got {given or 'none'}")
    circuit = {
        "v1": _number(payload, "v1_V"),
        "v2": _number(payload, "v2_V"),
        "turns_ratio_np_ns": _number(payload, "turns_ratio_np_ns"),
        "f_sw": _number(payload, "f_sw_Hz"),
        "l_series_total": _number(payload, "l_series_total_H"),
    }
    # Optional: magnetising inductance, primary referred. It does not change the power or the phase shift.
    l_m = _optional_magnetising(payload)
    key = given[0]
    if key == "phi_rad":
        return dab_sps.SpsOperatingPoint(**circuit, phi_rad=_number(payload, key), l_magnetising=l_m), "phi_rad"
    if key == "phi_deg":
        phi = math.radians(_number(payload, key))
        return dab_sps.SpsOperatingPoint(**circuit, phi_rad=phi, l_magnetising=l_m), "phi_deg"
    phi = dab_sps.phase_shift_for_power(**circuit, p=_number(payload, "power_W"))
    return dab_sps.SpsOperatingPoint(**circuit, phi_rad=phi, l_magnetising=l_m), "solved for power_W"


def analyse_sps(payload: Mapping[str, Any]) -> dict:
    """Full :func:`aipe_electrical.topologies.dab.sps.analyse` report plus ``phase_shift_source``."""
    op, source = sps_operating_point_from_dict(payload)
    report = dab_sps.analyse(op)
    report["phase_shift_source"] = source
    return report


def design_sps(payload: Mapping[str, Any]) -> dict:
    """Size the total series inductance for ``power_W`` at ``phi_deg``/``phi_rad`` (replaces ``dab_design``).

    Keys: ``v1_V``, ``v2_V``, ``power_W``, ``f_sw_Hz``, one of ``phi_deg``/``phi_rad``, optional
    ``turns_ratio_np_ns`` (default: voltage-matching ratio ``V1/V2``) and ``l_magnetising_H``
    (magnetising inductance for the secondary-side currents and ZVS flag; adds the key
    ``l_magnetising_H`` to the result).
    """
    given = [key for key in ("phi_rad", "phi_deg") if payload.get(key) is not None]
    if len(given) != 1:
        raise ValueError("give exactly one of phi_rad, phi_deg")
    phi = _number(payload, "phi_rad") if given[0] == "phi_rad" else math.radians(_number(payload, "phi_deg"))
    n = _number(payload, "turns_ratio_np_ns") if payload.get("turns_ratio_np_ns") is not None else None
    op = dab_sps.design_for_power(
        v1=_number(payload, "v1_V"),
        v2=_number(payload, "v2_V"),
        p=_number(payload, "power_W"),
        f_sw=_number(payload, "f_sw_Hz"),
        phi_rad=phi,
        turns_ratio_np_ns=n,
        l_magnetising=_optional_magnetising(payload),
    )
    report = dab_sps.analyse(op)
    derived = report["derived"]
    return {
        **({} if op.l_magnetising is None else {"l_magnetising_H": op.l_magnetising}),
        "model": report["model"],
        "model_version": report["model_version"],
        "turns_ratio_np_ns": op.turns_ratio_np_ns,
        "turns_ratio_ns_np": op.turns_ratio_ns_np,
        "turns_ratio_source": "given" if n is not None else "voltage-matching V1/V2 (d = 1)",
        "voltage_ratio_d": op.d,
        "series_inductance_total_H": op.l_series_total,
        "series_inductance_total_uH": op.l_series_total * 1e6,
        "series_inductance_note": (
            "total primary-referred series inductance (external inductor plus transformer leakage), "
            "not the transformer leakage alone"
        ),
        "phase_shift_rad": op.phi_rad,
        "phase_shift_deg": op.phi_deg,
        "f_sw_Hz": op.f_sw,
        "power_W": derived["power"]["value"],
        "power_flow_direction": derived["power_flow_direction"],
        "max_power_W": derived["max_power_sps"]["value"],
        "series_current_rms_primary_A": derived["series_current_rms_primary"]["value"],
        "series_current_peak_primary_A": derived["series_current_peak_primary"]["value"],
        "secondary_current_rms_A": derived["secondary_current_rms"]["value"],
        "secondary_current_peak_A": derived["secondary_current_peak"]["value"],
        "dc_current_port1_A": derived["dc_current_port1"]["value"],
        "dc_current_port2_A": derived["dc_current_port2"]["value"],
        "zvs_current_direction_conditions": report["zvs_current_direction_conditions"],
        "assumptions": report["assumptions"],
    }


def sps_waveform(payload: Mapping[str, Any]) -> dict:
    """Sampled one-period waveforms; optional ``samples_per_period`` (default 400) and ``origin``."""
    op, source = sps_operating_point_from_dict(payload)
    samples = payload.get("samples_per_period", 400)
    origin = payload.get("origin", "rising_edge")
    result = dab_sps.sample_waveforms(op, samples_per_period=int(samples), origin=origin)
    result["phase_shift_source"] = source
    result["phi_rad"] = op.phi_rad
    return result


def _number_list(payload: Mapping[str, Any], key: str) -> list[float]:
    if key not in payload:
        raise ValueError(f"missing required key '{key}'")
    values = payload[key]
    if isinstance(values, (int, float)) and not isinstance(values, bool):
        values = [values]
    if not isinstance(values, (list, tuple)) or not values:
        raise ValueError(f"'{key}' must be a non-empty list of numbers")
    return [_number({key: value}, key) for value in values]


def sps_sweep(payload: Mapping[str, Any]) -> dict:
    """Lossless SPS design-space sweep (screening only) for a signed ``power_W``.

    Keys: ``v1_V``, ``v2_V``, ``power_W``, lists ``f_sw_Hz``, ``turns_ratio_np_ns`` and
    ``l_series_total_H`` (a single number is accepted as a one-element list), optional
    ``require_zvs_current_direction`` (false), ``l_magnetising_H`` (one magnetising inductance for all
    points; changes the secondary currents and the secondary ZVS flag) and ``pareto_objectives`` (list of names from
    :data:`aipe_electrical.topologies.dab.sweep.OBJECTIVES`; when given, ``pareto_front``
    holds the non-dominated points).
    """
    require = payload.get("require_zvs_current_direction", False)
    if not isinstance(require, bool):
        raise ValueError("'require_zvs_current_direction' must be true or false")
    frequencies = _number_list(payload, "f_sw_Hz")
    ratios = _number_list(payload, "turns_ratio_np_ns")
    inductances = _number_list(payload, "l_series_total_H")
    points = dab_sps_sweep.sweep_sps_designs(
        v1=_number(payload, "v1_V"),
        v2=_number(payload, "v2_V"),
        p=_number(payload, "power_W"),
        switching_frequencies=frequencies,
        turns_ratios_np_ns=ratios,
        series_inductances=inductances,
        require_zvs_current_direction=require,
        l_magnetising=_optional_magnetising(payload),
    )
    result: dict[str, Any] = {
        "model": dab_sps.MODEL_ID,
        "combinations_evaluated": len(frequencies) * len(ratios) * len(inductances),
        "points_returned": len(points),
        "points": [point.to_dict() for point in points],
        "assumptions": [
            "Lossless SPS model only: losses, magnetics, thermal behaviour and cost are not modelled.",
            "Combinations whose |power| exceeds the SPS maximum are skipped"
            + (", as are points failing a ZVS current-direction condition." if require else "."),
        ],
    }
    objectives = payload.get("pareto_objectives")
    if objectives is not None:
        if not isinstance(objectives, (list, tuple)) or not all(isinstance(name, str) for name in objectives):
            raise ValueError("'pareto_objectives' must be a list of objective names")
        result["pareto_objectives"] = list(objectives)
        result["pareto_front"] = [
            point.to_dict() for point in dab_sps_sweep.pareto_sps_designs(points, tuple(objectives))
        ]
    return result


DCDC_TOPOLOGIES = ("buck", "boost", "buck-boost", "sepic", "cuk")


def dcdc_design(topology: str, payload: Mapping[str, Any]) -> dict:
    """CCM sizing for one of :data:`DCDC_TOPOLOGIES`.

    Keys: ``v_in_V``, ``v_out_V`` (magnitude for inverting topologies), ``i_out_A``, ``f_sw_Hz``,
    optional ``ripple_current_fraction`` (0.3), ``ripple_voltage_fraction`` (0.01) and, for
    SEPIC/Cuk, ``coupling_ripple_fraction`` (0.05).
    """
    if topology not in DCDC_TOPOLOGIES:
        raise ValueError(f"unknown topology {topology!r}; choose from {DCDC_TOPOLOGIES}")
    common = {
        "v_in": _number(payload, "v_in_V"),
        "i_out": _number(payload, "i_out_A"),
        "f_sw": _number(payload, "f_sw_Hz"),
        "ripple_current_fraction": _optional_number(payload, "ripple_current_fraction", 0.3),
        "ripple_voltage_fraction": _optional_number(payload, "ripple_voltage_fraction", 0.01),
    }
    v_out = _number(payload, "v_out_V")
    if topology == "buck":
        design = dcdc.buck_ccm(v_out=v_out, **common)
    elif topology == "boost":
        design = dcdc.boost_ccm(v_out=v_out, **common)
    elif topology == "buck-boost":
        design = dcdc.buck_boost_ccm(v_out_magnitude=abs(v_out), **common)
    else:
        coupling = _optional_number(payload, "coupling_ripple_fraction", 0.05)
        if topology == "sepic":
            design = dcdc.sepic_ccm(v_out=v_out, coupling_ripple_fraction=coupling, **common)
        else:
            design = dcdc.cuk_ccm(v_out_magnitude=abs(v_out), coupling_ripple_fraction=coupling, **common)
    return design.to_dict()


def buck_losses(payload: Mapping[str, Any]) -> dict:
    """First-order buck losses; keys ``v_in_V``, ``v_out_V``, ``i_out_A``, ``f_sw_Hz``, ``r_ds_on_high_ohm``,
    ``r_dcr_ohm``, ``t_rise_s``, ``t_fall_s``, one of ``r_ds_on_low_ohm``/``v_f_diode_V``,
    optional ``ripple_current_pp_A``.
    """
    return losses.buck_first_order_losses(
        v_in=_number(payload, "v_in_V"),
        v_out=_number(payload, "v_out_V"),
        i_out=_number(payload, "i_out_A"),
        f_sw=_number(payload, "f_sw_Hz"),
        r_ds_on_high=_number(payload, "r_ds_on_high_ohm"),
        r_dcr=_number(payload, "r_dcr_ohm"),
        t_rise=_number(payload, "t_rise_s"),
        t_fall=_number(payload, "t_fall_s"),
        r_ds_on_low=_number(payload, "r_ds_on_low_ohm") if payload.get("r_ds_on_low_ohm") is not None else None,
        v_f_diode=_number(payload, "v_f_diode_V") if payload.get("v_f_diode_V") is not None else None,
        ripple_current_pp=_optional_number(payload, "ripple_current_pp_A", 0.0),
    ).to_dict()


# ------------------------------------------------------------------ three-phase inverter

INVERTER_KEYS = ("v_dc_V", "v_ll_rms_V", "f_out_Hz", "pulses", "power_W", "l_phase_H")
INVERTER_ANGLE_KEYS = ("power_factor", "displacement_angle_deg")


def inverter_operating_point_from_dict(payload: Mapping[str, Any]) -> inverter_spwm.SpwmOperatingPoint:
    """Build an inverter operating point.

    Keys: ``v_dc_V``, ``v_ll_rms_V``, ``f_out_Hz``, ``pulses`` (integer), ``power_W``, ``l_phase_H`` and
    exactly one of ``power_factor`` (in (0, 1], lagging unless ``leading`` is true) or
    ``displacement_angle_deg`` (positive: the current lags the source voltage).
    """
    given = [key for key in INVERTER_ANGLE_KEYS if payload.get(key) is not None]
    if len(given) != 1:
        raise ValueError(f"give exactly one of {', '.join(INVERTER_ANGLE_KEYS)}; got {given or 'none'}")
    pulses = _number(payload, "pulses")
    if pulses != int(pulses):
        raise ValueError(f"'pulses' must be an integer, got {payload['pulses']!r}")
    common = {
        "v_dc": _number(payload, "v_dc_V"),
        "v_ll_rms": _number(payload, "v_ll_rms_V"),
        "f_out": _number(payload, "f_out_Hz"),
        "pulses": int(pulses),
        "power": _number(payload, "power_W"),
        "l_phase": _number(payload, "l_phase_H"),
    }
    if given[0] == "power_factor":
        leading = payload.get("leading", False)
        if not isinstance(leading, bool):
            raise ValueError("'leading' must be true or false")
        return inverter_spwm.SpwmOperatingPoint.from_power_factor(
            **common, power_factor=_number(payload, "power_factor"), leading=leading
        )
    angle = math.radians(_number(payload, "displacement_angle_deg"))
    return inverter_spwm.SpwmOperatingPoint(displacement_angle=angle, **common)


def analyse_inverter_spwm(payload: Mapping[str, Any]) -> dict:
    """Report of :func:`aipe_electrical.topologies.three_phase_inverter.spwm.analyse` for a JSON operating point."""
    return inverter_spwm.analyse(inverter_operating_point_from_dict(payload))
