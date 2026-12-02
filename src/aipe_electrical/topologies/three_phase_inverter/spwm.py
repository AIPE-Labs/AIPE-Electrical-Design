"""Three-phase two-level inverter with sine-triangle PWM: switched ideal model and closed forms.

Circuit
-------
A stiff DC link ``V_dc`` feeds three half-bridge legs. Each leg drives, through one inductor ``L``
per phase, a balanced sinusoidal three-phase voltage source (a grid, or the back-EMF of a
machine) of line-to-line RMS voltage ``V_ll``, connected in star **without neutral connection**.
That source is the simplest load that fixes an operating point by power and power factor without
adding a state; a passive R-L load would give the same switch stresses for the same currents.

Modulation: sine-triangle PWM with natural sampling. Each leg compares its sinusoidal reference
``m(t) = M cos(w t + theta_v - lag)`` with a common triangular carrier that starts each switching
period at +1; the high-side switch is on while the reference is above the carrier, the low-side
switch is its complement (no dead time). ``M`` is the modulation index: phase-voltage amplitude
over ``V_dc / 2``; the linear range ends at ``M = 1``. The pulse number ``pulses`` is the integer
number of switching periods per fundamental period, so the modulation is synchronous and the
waveforms are periodic. For an **odd multiple of three** the three phases are identical apart
from a third of the fundamental period and a low-side switch sees what its high-side switch saw
half a period earlier: all six switch positions are one symmetry class.

Model (:func:`solve`)
---------------------
Ideal switches. Between two consecutive switching instants of any leg the three leg voltages are
constant; the phase-to-star voltage of leg x is ``V_dc (3 s_x - s_a - s_b - s_c) / 3`` with the
switch states ``s`` in {0, 1}. The inductor volt-seconds are integrated exactly at the switching
instants (the source integral is known in closed form) and the current is taken as **linear
between them**. That last step neglects the curvature of the source voltage inside one interval:
an error below ``E w^2 T_sw^2 / (8 L w)`` relative to nothing larger than the ripple, under 0.1 % of
the peak current at 201 pulses. The integration constant of each phase current is fixed by a zero
mean (no DC path, no DC source).

Closed forms (:func:`fundamental`, :func:`closed_form_stress`)
-------------------------------------------------------------
The classical results for a sinusoidal current of amplitude ``I`` and a continuous duty ratio
(switching ripple neglected), with ``cos(phi)`` the displacement factor seen from the bridge::

    switch position, forward part    I_avg = I (1 / (2 pi) + M cos(phi) / 8)
                                     I_rms^2 = I^2 (1 / 8 + M cos(phi) / (3 pi))
    switch position, reverse part    I_avg = I (1 / (2 pi) - M cos(phi) / 8)
                                     I_rms^2 = I^2 (1 / 8 - M cos(phi) / (3 pi))
    DC-link capacitor                I_rms = I_ph,rms sqrt(2 M (sqrt(3) / (4 pi) + cos^2(phi) (sqrt(3) / pi - 9 M / 16)))

(the capacitor formula is Kolar and Round, IEE Proc. Electr. Power Appl. 153(4), 2006). They are
reported next to the switched model's values; the difference is the switching ripple the closed
forms leave out.

What a space-vector variant would change
----------------------------------------
Space-vector PWM is this modulator with a common zero-sequence signal added to the three
references (``-(max + min) / 2`` of the sinusoidal references). The line-to-line voltages and the
fundamental are unchanged, so :func:`fundamental` stays as it is; the linear range grows to
``M = 2 / sqrt(3)``; the switching instants, and with them the ripple, the DC-link capacitor
current and the distribution of the switching events over the period change. In this module only
:func:`reference` would differ. The capacitor closed form above is valid for it as well; the
switch closed forms are too, because the zero-sequence signal carries no fundamental.

Sign conventions
----------------
Phase currents are positive out of the bridge into the inductor. ``displacement_angle`` is the
angle by which the phase current lags the source phase voltage (positive: lagging, inductive).
``power`` is the active power delivered to the source; a negative value is rectifier operation.
All quantities are SI.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from aipe_electrical.waveforms.piecewise import piecewise_linear_mean, piecewise_linear_peak, piecewise_linear_rms

__all__ = [
    "MODEL_ID",
    "PHASES",
    "PHASE_LAGS",
    "SpwmOperatingPoint",
    "SwitchedSolution",
    "analyse",
    "carrier",
    "closed_form_stress",
    "dc_link_current",
    "fundamental",
    "gate_windows",
    "high_side_current_windows",
    "reference",
    "solve",
    "switch_position_metrics",
]

MODEL_ID = "three-phase-two-level-spwm-ideal-switch"
PHASES = ("a", "b", "c")
PHASE_LAGS = (0.0, 2 * math.pi / 3, 4 * math.pi / 3)


def _positive(name: str, value: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be a finite positive number, got {value!r}")
    return float(value)


def _finite(name: str, value: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number, got {value!r}")
    return float(value)


@dataclass(frozen=True)
class SpwmOperatingPoint:
    """One operating point of the inverter (SI units).

    v_dc : DC-link voltage (V).
    v_ll_rms : line-to-line RMS voltage of the three-phase source (V).
    f_out : fundamental frequency (Hz).
    pulses : switching periods per fundamental period (integer >= 3); ``f_sw = pulses * f_out``.
    power : active power delivered to the source (W); negative for rectifier operation.
    displacement_angle : angle by which the phase current lags the source phase voltage (rad),
        within (-pi/2, pi/2); positive is lagging. Use :meth:`from_power_factor` for a power factor.
    l_phase : inductance per phase (H).

    Raises ``ValueError`` when the required modulation index exceeds the linear range (``M > 1``).
    """

    v_dc: float
    v_ll_rms: float
    f_out: float
    pulses: int
    power: float
    displacement_angle: float
    l_phase: float

    def __post_init__(self) -> None:
        for name in ("v_dc", "v_ll_rms", "f_out", "l_phase"):
            object.__setattr__(self, name, _positive(name, getattr(self, name)))
        if isinstance(self.pulses, bool) or not isinstance(self.pulses, int) or self.pulses < 3:
            raise ValueError(f"pulses must be an integer >= 3, got {self.pulses!r}")
        power = _finite("power", self.power)
        angle = _finite("displacement_angle", self.displacement_angle)
        if not abs(angle) < math.pi / 2:
            raise ValueError(
                "displacement_angle must lie within (-pi/2, pi/2) rad; the sign of power sets the direction"
            )
        object.__setattr__(self, "power", power)
        object.__setattr__(self, "displacement_angle", angle)
        if self.modulation_index > 1 + 1e-12:
            raise ValueError(
                f"modulation index {self.modulation_index:.4f} exceeds the linear range of sine-triangle PWM (1); "
                "raise v_dc or lower v_ll_rms, the power or l_phase"
            )

    @classmethod
    def from_power_factor(
        cls,
        *,
        v_dc: float,
        v_ll_rms: float,
        f_out: float,
        pulses: int,
        power: float,
        power_factor: float,
        l_phase: float,
        leading: bool = False,
    ) -> SpwmOperatingPoint:
        """Construct from a displacement power factor in (0, 1]; lagging unless ``leading``."""
        pf = _finite("power_factor", power_factor)
        if not 0 < pf <= 1:
            raise ValueError(f"power_factor must lie within (0, 1], got {power_factor!r}")
        angle = math.acos(pf)
        return cls(v_dc, v_ll_rms, f_out, pulses, power, -angle if leading else angle, l_phase)

    # ---- derived quantities
    @property
    def omega(self) -> float:
        return 2 * math.pi * self.f_out

    @property
    def period(self) -> float:
        """Fundamental period (s)."""
        return 1.0 / self.f_out

    @property
    def f_sw(self) -> float:
        return self.pulses * self.f_out

    @property
    def t_sw(self) -> float:
        """Switching period (s)."""
        return self.period / self.pulses

    @property
    def power_factor(self) -> float:
        return math.cos(self.displacement_angle)

    @property
    def source_phase_voltage_peak(self) -> float:
        """Amplitude of the source phase voltage, ``V_ll sqrt(2/3)`` (V)."""
        return self.v_ll_rms * math.sqrt(2.0 / 3.0)

    @property
    def phase_current_peak(self) -> float:
        """Signed amplitude of the fundamental phase current (A); negative for rectifier operation."""
        return self.power / (math.sqrt(3) * self.v_ll_rms * self.power_factor) * math.sqrt(2)

    @property
    def _bridge_voltage_phasor(self) -> complex:
        """Bridge phase-voltage phasor ``V = E + j w L I`` with the source voltage on the real axis."""
        phi = self.displacement_angle
        current = self.phase_current_peak * complex(math.cos(-phi), math.sin(-phi))
        return complex(self.source_phase_voltage_peak, 0.0) + 1j * self.omega * self.l_phase * current

    @property
    def modulation_index(self) -> float:
        """Bridge phase-voltage amplitude over ``V_dc / 2``."""
        return abs(self._bridge_voltage_phasor) / (self.v_dc / 2)

    @property
    def bridge_voltage_angle(self) -> float:
        """Angle by which the bridge phase voltage leads the source phase voltage (rad)."""
        phasor = self._bridge_voltage_phasor
        return math.atan2(phasor.imag, phasor.real)

    @property
    def symmetric(self) -> bool:
        """True when all six switch positions are one symmetry class: ``pulses`` an odd multiple of three."""
        return self.pulses % 6 == 3


# ------------------------------------------------------------------ modulator


def reference(op: SpwmOperatingPoint, t: float, phase: int) -> float:
    """Sinusoidal reference of leg ``phase`` (0, 1, 2 for a, b, c) at time ``t``, in units of ``V_dc / 2``."""
    return op.modulation_index * math.cos(op.omega * t + op.bridge_voltage_angle - PHASE_LAGS[phase])


def carrier(op: SpwmOperatingPoint, t: float) -> float:
    """Triangular carrier in [-1, 1]: +1 at the start of each switching period, -1 in its middle."""
    x = (t / op.t_sw) % 1.0
    return 1 - 4 * x if x < 0.5 else 4 * x - 3


def gate_windows(op: SpwmOperatingPoint, phase: int) -> list[tuple[float, float]]:
    """High-side gate-on windows ``(t_on, t_off)`` of one leg, one per switching period (natural sampling).

    The crossing instants of reference and carrier are found by fixed-point iteration, which
    converges because the reference changes much less than the carrier within one switching period.
    """
    windows = []
    t_sw = op.t_sw
    for k in range(op.pulses):
        on, off = 0.25, 0.75
        for _ in range(8):
            on = (1 - reference(op, (k + on) * t_sw, phase)) / 4
            off = (3 + reference(op, (k + off) * t_sw, phase)) / 4
        windows.append(((k + on) * t_sw, (k + off) * t_sw))
    return windows


# ------------------------------------------------------------------ switched model


@dataclass(frozen=True)
class SwitchedSolution:
    """Result of :func:`solve`: one fundamental period of the switched ideal model.

    ``instants`` are all switching instants of the three legs plus 0 and the period, in order;
    ``states[k]`` are the high-side switch states (1 = on) of legs a, b, c between ``instants[k]``
    and ``instants[k + 1]``; ``currents[x][k]`` is the current of phase ``x`` at ``instants[k]``,
    linear in between; ``windows[x]`` are the high-side gate-on windows of leg ``x``.
    """

    windows: tuple[tuple[tuple[float, float], ...], ...]
    instants: tuple[float, ...]
    states: tuple[tuple[int, int, int], ...]
    currents: tuple[tuple[float, ...], ...]

    def phase_current(self, phase: int) -> list[tuple[float, float]]:
        """Breakpoints ``[(t, i)]`` of one phase current over the fundamental period."""
        return list(zip(self.instants, self.currents[phase], strict=True))


def solve(op: SpwmOperatingPoint) -> SwitchedSolution:
    """Switching instants, switch states and the three piecewise-linear phase currents (see the module docstring)."""
    T = op.period
    e_peak, omega, inductance = op.source_phase_voltage_peak, op.omega, op.l_phase
    windows = tuple(tuple(gate_windows(op, phase)) for phase in range(3))
    instants = sorted({0.0, T, *(t for phase in windows for window in phase for t in window)})
    states = []
    for t0, t1 in zip(instants[:-1], instants[1:], strict=True):
        middle = 0.5 * (t0 + t1)
        states.append(tuple(int(any(a < middle < b for a, b in phase)) for phase in windows))
    currents = []
    for x, lag in enumerate(PHASE_LAGS):
        volt_seconds, values = 0.0, [0.0]
        for (t0, t1), state in zip(zip(instants[:-1], instants[1:], strict=True), states, strict=True):
            volt_seconds += op.v_dc * (3 * state[x] - sum(state)) / 3 * (t1 - t0)
            source = e_peak * (math.sin(omega * t1 - lag) - math.sin(-lag)) / omega  # integral of the source voltage
            values.append((volt_seconds - source) / inductance)
        mean = sum(0.5 * (values[k] + values[k + 1]) * (instants[k + 1] - instants[k]) for k in range(len(states))) / T
        last = values[-1]  # residual volt-seconds of the sampled modulation, spread evenly over the period
        currents.append(tuple(v - mean - last * (t / T - 0.5) for v, t in zip(values, instants, strict=True)))
    return SwitchedSolution(windows, tuple(instants), tuple(states), tuple(currents))


def high_side_current_windows(solution: SwitchedSolution, phase: int) -> list[list[tuple[float, float, float, float]]]:
    """Linear current pieces ``(t0, i0, t1, i1)`` of the high-side switch of one leg, per gate-on window.

    The high-side position carries the phase current (positive out of the bridge) while its gate is on.
    """
    index = {t: k for k, t in enumerate(solution.instants)}
    current = solution.currents[phase]
    result = []
    for t_on, t_off in solution.windows[phase]:
        a, b = index[t_on], index[t_off]
        result.append(
            [(solution.instants[k], current[k], solution.instants[k + 1], current[k + 1]) for k in range(a, b)]
        )
    return result


def low_side_current_windows(solution: SwitchedSolution, phase: int) -> list[list[tuple[float, float, float, float]]]:
    """Current pieces of the low-side switch of one leg, per gate-on window; it carries minus the phase current.

    A low-side window runs from a high-side turn-off to the next high-side turn-on; the one that
    spans the end of the period is returned as one window running past the period.
    """
    instants, current, T = solution.instants, solution.currents[phase], solution.instants[-1]
    index = {t: k for k, t in enumerate(instants)}
    windows = solution.windows[phase]
    result = []
    for (_, t_off), (t_on, _) in zip(windows, [*windows[1:], windows[0]], strict=True):
        a, b = index[t_off], index[t_on]
        if b > a:
            pieces = [(instants[k], -current[k], instants[k + 1], -current[k + 1]) for k in range(a, b)]
        else:  # wraps: from the last turn-off to the end, then from 0 to the first turn-on
            pieces = [(instants[k], -current[k], instants[k + 1], -current[k + 1]) for k in range(a, len(instants) - 1)]
            pieces += [(instants[k] + T, -current[k], instants[k + 1] + T, -current[k + 1]) for k in range(b)]
        result.append(pieces)
    return result


def dc_link_current(solution: SwitchedSolution) -> list[tuple[float, float, float, float]]:
    """Linear pieces of the current the bridge draws from the DC link: the phase currents of the legs whose
    high-side switch is on."""
    pieces = []
    spans = zip(solution.instants[:-1], solution.instants[1:], strict=True)
    for k, ((t0, t1), state) in enumerate(zip(spans, solution.states, strict=True)):
        pieces.append(
            (
                t0,
                sum(s * i[k] for s, i in zip(state, solution.currents, strict=True)),
                t1,
                sum(s * i[k + 1] for s, i in zip(state, solution.currents, strict=True)),
            )
        )
    return pieces


def _pieces_mean_square(pieces, period: float) -> tuple[float, float]:
    mean = sum(0.5 * (a + b) * (t1 - t0) for t0, a, t1, b in pieces) / period
    square = sum((a * a + a * b + b * b) / 3 * (t1 - t0) for t0, a, t1, b in pieces) / period
    return mean, square


def switch_position_metrics(solution: SwitchedSolution, phase: int = 0, high_side: bool = True) -> dict[str, float]:
    """Average and RMS current of one switch position over the fundamental period, split by direction.

    ``forward`` is the part with positive (drain-to-source, collector-to-emitter) current,
    ``reverse`` the part carried in reverse (anti-parallel diode or third quadrant), as magnitudes.
    """
    windows = high_side_current_windows(solution, phase) if high_side else low_side_current_windows(solution, phase)
    T = solution.instants[-1]
    forward, reverse = [], []
    for window in windows:
        for t0, i0, t1, i1 in window:
            if i0 * i1 < 0:  # split at the zero crossing so that each part has one sign
                tz = t0 + (t1 - t0) * i0 / (i0 - i1)
                parts = [(t0, i0, tz, 0.0), (tz, 0.0, t1, i1)]
            else:
                parts = [(t0, i0, t1, i1)]
            for part in parts:
                (forward if part[1] + part[3] >= 0 else reverse).append(part)
    f_mean, f_square = _pieces_mean_square(forward, T)
    r_mean, r_square = _pieces_mean_square(reverse, T)
    return {
        "current_avg": f_mean + r_mean,
        "current_rms": math.sqrt(f_square + r_square),
        "forward_current_avg": f_mean,
        "forward_current_rms": math.sqrt(f_square),
        "reverse_current_avg": -r_mean,
        "reverse_current_rms": math.sqrt(r_square),
    }


# ------------------------------------------------------------------ closed forms


def fundamental(op: SpwmOperatingPoint) -> dict[str, float]:
    """Fundamental-frequency quantities (exact for the sinusoidal part of the model)."""
    i_peak = abs(op.phase_current_peak)
    # displacement between the bridge phase voltage and the phase current, which the closed forms need
    angle_bridge = op.bridge_voltage_angle + op.displacement_angle + (math.pi if op.power < 0 else 0.0)
    return {
        "modulation_index": op.modulation_index,
        "bridge_voltage_angle_rad": op.bridge_voltage_angle,
        "phase_current_peak_A": i_peak,
        "phase_current_rms_A": i_peak / math.sqrt(2),
        "bridge_phase_voltage_peak_V": op.modulation_index * op.v_dc / 2,
        "source_phase_voltage_peak_V": op.source_phase_voltage_peak,
        "displacement_factor_at_source": op.power_factor,
        "displacement_factor_at_bridge": math.cos(angle_bridge),
        "apparent_power_VA": abs(op.power) / op.power_factor,
        "reactive_power_at_source_var": abs(op.power) * math.tan(op.displacement_angle),
        "dc_link_current_avg_A": op.power / op.v_dc,
    }


def closed_form_stress(op: SpwmOperatingPoint) -> dict[str, float]:
    """Classical closed forms for the switch positions and the DC-link capacitor (ripple neglected)."""
    f = fundamental(op)
    i, m, cos_phi = f["phase_current_peak_A"], f["modulation_index"], f["displacement_factor_at_bridge"]
    k_avg, k_rms = m * cos_phi / 8, m * cos_phi / (3 * math.pi)
    capacitor = 2 * m * (math.sqrt(3) / (4 * math.pi) + cos_phi**2 * (math.sqrt(3) / math.pi - 9 * m / 16))
    return {
        "forward_current_avg_A": i * (1 / (2 * math.pi) + k_avg),
        "forward_current_rms_A": i * math.sqrt(1 / 8 + k_rms),
        "reverse_current_avg_A": i * (1 / (2 * math.pi) - k_avg),
        "reverse_current_rms_A": i * math.sqrt(max(1 / 8 - k_rms, 0.0)),
        "position_current_avg_A": i * 2 * k_avg,
        "position_current_rms_A": i / 2,
        "dc_link_capacitor_current_rms_A": f["phase_current_rms_A"] * math.sqrt(max(capacitor, 0.0)),
    }


# ------------------------------------------------------------------ report


def _q(value: float, unit: str) -> dict:
    return {"value": value, "unit": unit}


def analyse(op: SpwmOperatingPoint, solution: SwitchedSolution | None = None) -> dict:
    """JSON-ready report of the operating point: fundamental quantities, the switched model's stresses and
    the closed forms next to them (quantities as ``{"value", "unit"}``)."""
    from aipe_electrical import __version__

    solution = solution or solve(op)
    f, closed = fundamental(op), closed_form_stress(op)
    phase_a = solution.phase_current(0)
    i_rms = piecewise_linear_rms(phase_a)
    fundamental_rms = f["phase_current_rms_A"]
    ripple_rms = math.sqrt(max(i_rms**2 - _fundamental_rms(solution, op) ** 2, 0.0))
    high = switch_position_metrics(solution, 0, True)
    low = switch_position_metrics(solution, 0, False)
    link = dc_link_current(solution)
    link_mean, link_square = _pieces_mean_square(link, op.period)
    capacitor_rms = math.sqrt(max(link_square - link_mean**2, 0.0))
    return {
        "model": MODEL_ID,
        "model_version": __version__,
        "inputs": {
            "dc_link_voltage": _q(op.v_dc, "V"),
            "source_line_to_line_voltage_rms": _q(op.v_ll_rms, "V"),
            "output_frequency": _q(op.f_out, "Hz"),
            "pulses_per_fundamental_period": op.pulses,
            "switching_frequency": _q(op.f_sw, "Hz"),
            "power": _q(op.power, "W"),
            "displacement_angle": _q(op.displacement_angle, "rad"),
            "power_factor": _q(op.power_factor, "1"),
            "phase_inductance": _q(op.l_phase, "H"),
        },
        "fundamental": {
            "modulation_index": _q(f["modulation_index"], "1"),
            "bridge_voltage_angle": _q(f["bridge_voltage_angle_rad"], "rad"),
            "phase_current_peak": _q(f["phase_current_peak_A"], "A"),
            "phase_current_rms": _q(fundamental_rms, "A"),
            "displacement_factor_at_bridge": _q(f["displacement_factor_at_bridge"], "1"),
            "apparent_power": _q(f["apparent_power_VA"], "VA"),
            "dc_link_current_avg": _q(f["dc_link_current_avg_A"], "A"),
        },
        "switched_model": {
            "switching_instants": len(solution.instants) - 2,
            "six_positions_one_symmetry_class": op.symmetric,
            "phase_current_rms": _q(i_rms, "A"),
            "phase_current_peak": _q(piecewise_linear_peak(phase_a), "A"),
            "phase_current_mean": _q(piecewise_linear_mean(phase_a), "A"),
            "phase_current_ripple_rms": _q(ripple_rms, "A"),
            "phase_current_thd": _q(ripple_rms / fundamental_rms if fundamental_rms else 0.0, "1"),
            "high_side_switch": {key: _q(value, "A") for key, value in high.items()},
            "low_side_switch": {key: _q(value, "A") for key, value in low.items()},
            "dc_link_current_avg": _q(link_mean, "A"),
            "dc_link_capacitor_current_rms": _q(capacitor_rms, "A"),
            "power_from_dc_link": _q(link_mean * op.v_dc, "W"),
        },
        "closed_forms": {key.removesuffix("_A"): _q(value, "A") for key, value in closed.items()},
        "assumptions": [
            "Ideal switches, no dead time, no output capacitance, no conduction or switching loss.",
            "Stiff DC link: the capacitor carries the whole alternating part of the bridge input current.",
            f"Sine-triangle PWM with natural sampling, {op.pulses} pulses per fundamental period, linear range.",
            "One linear inductor per phase into a balanced sinusoidal source in star, no neutral connection.",
            "Phase currents are exact at the switching instants and linear between them; the curvature of the "
            "source voltage inside one interval is neglected.",
            "Closed forms assume a sinusoidal current and a continuous duty ratio; they contain no switching ripple.",
        ],
    }


def _fundamental_rms(solution: SwitchedSolution, op: SpwmOperatingPoint) -> float:
    """RMS of the fundamental component of the switched phase-a current (exact Fourier integral of the pieces)."""
    omega = op.omega
    a = b = 0.0
    points = solution.phase_current(0)
    for (t0, i0), (t1, i1) in zip(points[:-1], points[1:], strict=True):
        if t1 <= t0:
            continue
        slope = (i1 - i0) / (t1 - t0)
        # integrals of (i0 + slope (t - t0)) cos(w t) and ... sin(w t) over [t0, t1]
        c0, c1, s0, s1 = math.cos(omega * t0), math.cos(omega * t1), math.sin(omega * t0), math.sin(omega * t1)
        a += (i1 * s1 - i0 * s0) / omega + slope * (c1 - c0) / omega**2
        b += -(i1 * c1 - i0 * c0) / omega + slope * (s1 - s0) / omega**2
    scale = 2 / op.period
    return math.hypot(a * scale, b * scale) / math.sqrt(2)
