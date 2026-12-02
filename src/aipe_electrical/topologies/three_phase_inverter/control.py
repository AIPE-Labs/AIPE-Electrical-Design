"""dq current-loop baseline of the three-phase inverter on its averaged plant (design and margins only).

Built from the topology-independent parts of :mod:`aipe_electrical.control` (discrete PI, z-domain
transfer functions, margins); nothing of the DAB's control baseline is used or needed.

Averaged plant
--------------
In the rotating frame aligned with the source voltage, with the switching ripple averaged out::

    L di_d/dt = v_d - R i_d + w L i_q - e_d
    L di_q/dt = v_q - R i_q - w L i_d - e_q

With the cross-coupling terms ``w L i`` and the source voltage ``e`` fed forward by the controller,
each axis is the first-order plant ``i / v = 1 / (R + s L)``. The bridge voltage is held over one
sampling interval ``Ts`` (one update per switching period), which gives the exact discrete plant
``G(z) = (1 - a) / (R (z - a))`` with ``a = exp(-R Ts / L)``; the computation takes one more sample.

Controller
----------
One PI per axis, ``Kp = w_c L`` and ``Ki = w_c R`` (the zero cancels the plant pole), which makes the
loop gain ``w_c / s`` in continuous time with crossover ``w_c``; the two delays cost phase. The
function reports the z-plane margins of the resulting discrete loop instead of assuming them.

Not done here: no closed-loop time simulation, no check against the switching model, no PLL, no
anti-windup study, no DC-link voltage loop. The output of the PI is a voltage; divide by
``V_dc / 2`` for the modulation index.
"""

from __future__ import annotations

import math

from aipe_electrical.control.controllers import DiscretePI, stability_margins
from aipe_electrical.control.ztf import ZTransfer

__all__ = ["design_dq_current_loop", "rl_plant"]


def rl_plant(l_phase: float, r_phase: float, ts: float) -> ZTransfer:
    """Zero-order-hold discretisation of ``1 / (R + s L)``: sampled current per held volt (A/V)."""
    for name, value in (("l_phase", l_phase), ("ts", ts)):
        if not (math.isfinite(value) and value > 0):
            raise ValueError(f"{name} must be a finite positive number")
    if not (math.isfinite(r_phase) and r_phase >= 0):
        raise ValueError("r_phase must be a finite non-negative number")
    if r_phase == 0:
        return ZTransfer([0.0, ts / l_phase], [1.0, -1.0])
    a = math.exp(-r_phase * ts / l_phase)
    return ZTransfer([0.0, (1 - a) / r_phase], [1.0, -a])


def design_dq_current_loop(
    *,
    l_phase: float,
    r_phase: float,
    f_sw: float,
    v_dc: float,
    crossover_hz: float | None = None,
    computation_delay_samples: int = 1,
) -> dict:
    """PI gains of the dq current loop and the margins of the discrete loop.

    ``crossover_hz`` defaults to a twentieth of the switching (= sampling) frequency. Returns the PI
    (voltage output, limited to the linear range ``+/- V_dc / 2``), the plant and loop transfer
    functions, the margins and the first samples of the closed-loop step response.
    """
    if not (math.isfinite(f_sw) and f_sw > 0 and math.isfinite(v_dc) and v_dc > 0):
        raise ValueError("f_sw and v_dc must be finite positive numbers")
    ts = 1.0 / f_sw
    f_c = f_sw / 20 if crossover_hz is None else crossover_hz
    if not 0 < f_c < 0.5 * f_sw:
        raise ValueError("crossover_hz must lie between 0 and the Nyquist frequency")
    plant = rl_plant(l_phase, r_phase, ts)
    w_c = 2 * math.pi * f_c
    pi = DiscretePI(kp=w_c * l_phase, ki=w_c * r_phase, ts=ts, u_min=-v_dc / 2, u_max=v_dc / 2)
    loop = pi.transfer_function() * plant * ZTransfer.delay(computation_delay_samples)
    margins = stability_margins(loop, ts)
    step = loop.feedback().step_response(60)
    # The open-loop circuit is very sensitive to series resistance (current shift about R / (w L)). With the
    # loop closed on the averaged plant the integrator sets the current: same gains, plant with more resistance.
    extra = 3e-3
    detuned = (
        pi.transfer_function() * rl_plant(l_phase, r_phase + extra, ts) * ZTransfer.delay(computation_delay_samples)
    ).feedback()
    return {
        "pi": pi.to_dict(),
        "kp_V_per_A": pi.kp,
        "ki_V_per_As": pi.ki,
        "kp_modulation_index_per_A": pi.kp / (v_dc / 2),
        "sampling_period_s": ts,
        "crossover_target_hz": f_c,
        "computation_delay_samples": computation_delay_samples,
        "plant_tf_z": plant.to_dict(),
        "loop_tf_z": loop.to_dict(),
        "margins": margins,
        "step_response": {
            "samples": [float(v) for v in step],
            "overshoot": float(max(step) - 1.0),
            "settled_within_2_percent_after_samples": next(
                (k for k in range(len(step)) if all(abs(v - 1.0) <= 0.02 for v in step[k:])), None
            ),
        },
        "resistance_sensitivity": {
            "extra_resistance_Ohm": extra,
            "closed_loop_dc_gain": float(loop.feedback().dc_gain()),
            "closed_loop_dc_gain_with_extra_resistance": float(detuned.dc_gain()),
            "stable_with_extra_resistance": bool(detuned.is_stable()),
            "note": "Averaged model: the PI integrator holds the current at its reference for any series "
            "resistance, so the open-loop sensitivity of the switching circuit does not appear in the current. "
            "Not shown by a closed-loop switching simulation.",
        },
        "feedforward": {
            "decoupling_d_V": "- w L i_q",
            "decoupling_q_V": "+ w L i_d",
            "source_voltage": "e_d, e_q added to the PI outputs",
        },
        "assumptions": [
            "Averaged plant: switching ripple neglected; valid well below the switching frequency.",
            "Cross-coupling and source voltage are fed forward exactly; parameter errors in L leave a coupling.",
            "Bridge voltage held for one sampling period (one update per switching period) and one sample of "
            "computation delay.",
            "Linear range of the modulator; no anti-windup, PLL or DC-link voltage loop is designed here.",
            "Host-side design only: no closed-loop simulation with the switching model, no firmware.",
        ],
    }
