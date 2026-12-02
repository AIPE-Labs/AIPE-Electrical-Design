"""Typed specification of one three-phase inverter switching experiment (SI units, canonical hash).

Defaults are the 100 kW reference point: 800 V DC link, 400 V line-to-line RMS, 50 Hz, 201 pulses per
fundamental period (10.05 kHz), power factor 0.9 lagging, 250 uH per phase.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass, field, fields
from typing import Any

from aipe_electrical.topologies.three_phase_inverter import spwm


@dataclass
class IdealSwitch:
    """Ideal switch position: voltage-controlled switch with on-resistance and an anti-parallel diode."""

    # Nearly lossless by default: with the small reactance of the phase inductor the open-loop operating
    # point is very sensitive to series resistance (see docs), and this circuit is the ideal reference.
    r_on: float = 1e-4  # Ohm
    r_off: float = 1e7  # Ohm
    d_is: float = 1e-12  # A
    d_n: float = 1.0
    d_rs: float = 1e-4  # Ohm
    gate_voltage: float = 15.0  # V, logic level of the ideal gate signals
    gate_rise_fall: float = 20e-9  # s; the edge mid-points are the modulator's switching instants


@dataclass
class SimulationSettings:
    """Solver settings; all recorded with the run."""

    periods: int = 2  # simulated fundamental periods; the last one is compared with the one before
    max_step_fraction: int = 100  # maximum time step = switching period / max_step_fraction
    method: str = "gear"  # gear | trap
    maxord: int = 2
    reltol: float = 1e-4
    abstol: float = 1e-8  # A
    vntol: float = 1e-5  # V
    chgtol: float = 1e-14  # C
    # Start the inductors on the periodic currents of the switched ideal model. Without it the start-up
    # offset decays with L / R, which takes many fundamental periods.
    analytic_start: bool = True
    timeout_s: float = 1800.0


@dataclass
class InverterCircuitSpec:
    """Complete description of one inverter switching-circuit experiment."""

    name: str = "inverter-100kw-nominal"
    v_dc: float = 800.0  # V, stiff DC link
    v_ll_rms: float = 400.0  # V, line-to-line RMS of the three-phase source
    f_out: float = 50.0  # Hz
    pulses: int = 201  # switching periods per fundamental period
    power: float = 100e3  # W delivered to the source at the model's fundamental
    displacement_angle_deg: float = math.degrees(math.acos(0.9))  # current lags the source voltage by this
    l_phase: float = 250e-6  # H per phase
    r_phase: float = 1e-4  # Ohm per phase (nearly lossless by default, see IdealSwitch)
    neutral_resistance: float = 1e6  # Ohm from the source star point to the negative rail: DC reference only
    switch: IdealSwitch = field(default_factory=IdealSwitch)
    sim: SimulationSettings = field(default_factory=SimulationSettings)
    notes: list[str] = field(default_factory=list)

    # ---- derived
    def operating_point(self) -> spwm.SpwmOperatingPoint:
        """The analytical operating point this circuit is built for (raises when it is outside the linear range)."""
        return spwm.SpwmOperatingPoint(
            self.v_dc,
            self.v_ll_rms,
            self.f_out,
            self.pulses,
            self.power,
            math.radians(self.displacement_angle_deg),
            self.l_phase,
        )

    @property
    def period(self) -> float:
        return 1.0 / self.f_out

    @property
    def t_sw(self) -> float:
        return self.period / self.pulses

    @property
    def t_max(self) -> float:
        return self.t_sw / self.sim.max_step_fraction

    @property
    def t_stop(self) -> float:
        return self.sim.periods * self.period

    # ---- serialisation
    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> InverterCircuitSpec:
        data = dict(data)
        for key, sub in (("switch", IdealSwitch), ("sim", SimulationSettings)):
            if key in data and isinstance(data[key], dict):
                unknown = set(data[key]) - {f.name for f in fields(sub)}
                if unknown:
                    raise ValueError(f"unknown {key} fields: {sorted(unknown)}")
                data[key] = sub(**data[key])
        unknown = set(data) - {f.name for f in fields(cls)}
        if unknown:
            raise ValueError(f"unknown InverterCircuitSpec fields: {sorted(unknown)}")
        return cls(**data)

    def canonical_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"), allow_nan=False)

    def sha256(self) -> str:
        return hashlib.sha256(self.canonical_json().encode("utf-8")).hexdigest()

    # ---- validation
    def validate(self) -> list[str]:
        problems = []
        for name in ("v_dc", "v_ll_rms", "f_out", "l_phase", "neutral_resistance"):
            if not (isinstance(getattr(self, name), (int, float)) and getattr(self, name) > 0):
                problems.append(f"{name} must be positive")
        if not isinstance(self.pulses, int) or self.pulses < 3:
            problems.append("pulses must be an integer >= 3")
        if self.r_phase < 0:
            problems.append("r_phase must not be negative")
        if not abs(self.displacement_angle_deg) < 90:
            problems.append("displacement_angle_deg must lie within (-90, 90)")
        if self.sim.periods < 2:
            problems.append("sim.periods must be at least 2 (the last period is compared with the one before)")
        if self.sim.max_step_fraction < 20:
            problems.append("sim.max_step_fraction below 20 cannot resolve the switching ripple")
        if self.sim.method not in ("gear", "trap"):
            problems.append("sim.method must be gear or trap")
        if not problems and not 0 < self.switch.gate_rise_fall <= self.t_sw / 50:
            problems.append("switch.gate_rise_fall must be positive and below a fiftieth of the switching period")
        if not problems:
            try:
                self.operating_point()
            except ValueError as exc:
                problems.append(str(exc))
        return problems
