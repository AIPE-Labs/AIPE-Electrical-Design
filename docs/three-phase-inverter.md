# Three-phase two-level inverter — `aipe_electrical.topologies.three_phase_inverter`

The second topology unit (since v0.5.0). It has the same parts as the dual active bridge: an analytical
model, a generated ngspice circuit that is executed, a reduction of the waveforms, a cross-check of the two
with the differences reported, Component Stress from both, and a control baseline.

## Circuit and operating point

A stiff DC link `V_dc` feeds three half-bridge legs. Each leg drives, through one inductor `L` per phase, a
balanced sinusoidal three-phase voltage source of line-to-line RMS voltage `V_ll` in star, **without a
neutral connection**. The source stands for a grid or for the back-EMF of a machine. It is the simplest load
that fixes an operating point by power and power factor without adding a state; a passive R-L load would give
the same switch stresses for the same currents.

An operating point is `v_dc`, `v_ll_rms`, `f_out`, `pulses` (switching periods per fundamental period, an
integer), `power` (delivered to the source; negative is rectifier operation), the displacement angle or power
factor of the phase current against the source voltage (positive angle: lagging), and `l_phase`. The bridge
voltage that produces this current follows from the phasor equation of the inductor; it gives the modulation
index `M` (phase-voltage amplitude over `V_dc / 2`). `M > 1` is refused.

Reference points:

| | 100 kW (AIPE-Core's fixture) | 10 kW |
| --- | --- | --- |
| DC link, source | 800 V, 400 V line-to-line RMS, 50 Hz | the same |
| Pulses, switching frequency | 201, 10.05 kHz | the same |
| Power factor | 0.9 lagging | the same |
| Inductance per phase | 250 uH | 2.5 mH (same per-unit reactance) |
| Modulation index | 0.8369 | 0.8369 |
| Phase current RMS, fundamental / with ripple | 160.38 A / 160.55 A | 16.04 A / 16.06 A |

## Analytical model (`spwm.py`, standard library only)

Sine-triangle PWM with natural sampling: each leg compares its sinusoidal reference with a common triangular
carrier; the high-side switch is on while the reference is above the carrier, the low-side switch is its
complement. There is no dead time.

`solve(op)` is a **switched** ideal model, not an averaged one. It finds every switching instant (1206 at 201
pulses), applies the leg voltages that are constant between them, integrates the inductor volt-seconds
exactly at the switching instants and takes the current as linear in between. That neglects the curvature of
the source voltage inside one interval, under 0.1 % of the peak current at 201 pulses. Each phase current has
zero mean. From the solution come the phase currents with their ripple, the current of every switch position
split into its forward part (the switch) and its reverse part (the anti-parallel diode or the channel in
reverse), the bridge input current and its alternating part, which is the DC-link capacitor current.

`closed_form_stress(op)` gives the classical results for a sinusoidal current and a continuous duty ratio
(average and RMS current of the forward and the reverse part of a position, and the DC-link capacitor RMS
current after Kolar and Round, 2006). `analyse(op)` reports both. At the 100 kW point the closed forms are
0.11 % below the switched model on the switch RMS current and 0.20 % below on the capacitor RMS current: that
difference is the ripple they leave out.

For an odd pulse number that is a multiple of three (201 = 3 x 67) the three phases are identical apart from
a third of the period, and a low-side switch sees what its high-side switch saw half a period earlier. Then
all six switch positions are one symmetry class. Any other pulse number is solved too; the Component Stress
then has one class per slot.

### What a space-vector variant would change

Space-vector PWM is this modulator with a common zero-sequence signal, `-(max + min) / 2` of the three
sinusoidal references, added to all three. The line-to-line voltages and the fundamental do not change. The
linear range grows from `M = 1` to `M = 2 / sqrt(3)`. The switching instants move, and with them the current
ripple, the DC-link capacitor current and where in the period the switching events fall. In the code only
`spwm.reference` would differ; `solve`, the netlist generator (it takes its gate edges from the same gate
windows), the reduction, the cross-check and the Component Stress producers would be used as they are. It is
not implemented.

## Executed simulation (`spec.py`, `netlist.py`, `run.py`)

`InverterCircuitSpec` describes the experiment; `build_inverter_netlist` writes the ngspice circuit from
ideal elements only: a DC source, six positions made of a voltage-controlled switch with an anti-parallel
diode and a 0 V current-sense source, three inductors with a small series resistance, three sinusoidal
sources in star, and one large resistor that gives the star point a DC reference. The gate signals are
piecewise-linear sources whose edges are the modulator's switching instants. No vendor model, no included
file.

`run_inverter` executes it, stores netlist, log, raw file, the HDF5 waveform dataset and a summary (schema
`aipe-inverter-waveform-summary/0.1`), and marks the run valid only if the last fundamental period repeats
the one before (phase RMS currents within 0.2 %) and the phase currents carry no offset (mean below 0.5 % of
the RMS value).

Two things keep the run short and honest:

- **Start on the periodic currents.** A zero-current start leaves an offset that decays with `L / R`, which
  is seconds for a nearly lossless inductor. The inductors therefore start on the currents of the switched
  analytical model (`sim.analytic_start`, default on). Two fundamental periods are simulated; the second is
  checked against the first. Without the analytic start the run is reported as not a steady state.
- **Nearly lossless on purpose.** The phase reactance at 100 kW is 0.0785 Ohm. In open loop a series
  resistance `R` shifts the fundamental current by about `R / (w L)` of its value in quadrature: 3 mOhm moves
  the 100 kW power by 1.9 %. The reference netlist has 0.1 mOhm in the inductor and 0.1 mOhm in the switch, so
  that the run can be compared with a lossless model. A current controller removes this sensitivity; the
  open-loop circuit cannot. Read the cross-check as a check of the modulation, the ripple and the stresses at
  a given current, not as a statement about losses.

Run time, measured with ngspice 42 on the development container: 1.3 s of solver time for 40 ms of circuit
time (89 000 samples at a maximum step of a hundredth of the switching period), 2.0 s with dataset and
summary. The CI figures are in [validation.md](validation.md).

## Cross-check (`crosscheck.py`)

`aipe-electrical inverter-sim crosscheck --point 100kw|10kw --out DIR` runs the circuit and compares ten
quantities with the switched model, at 1 % (2 % for the peak current and the displacement angle), prints the
closed forms next to them, compares the Component Stress of both, and reports the run time. The measured
differences are in [validation.md](validation.md): at most 0.66 % (the displacement angle at 100 kW), the
switch and capacitor RMS currents within 0.05 % with ngspice 42 and 0.1 % with 45.2.

## Component Stress (`stress.py`)

Slots: `switch.a-high`, `switch.a-low`, `switch.b-high`, `switch.b-low`, `switch.c-high`, `switch.c-low`;
`magnetic.phase-inductor-a`, `-b`, `-c` (winding `winding.phase-inductor`); `capacitor.dc-link`. Time zero
is the start of a carrier period; the document covers one fundamental period (`switching_periods` =
`pulses`).

- `analytical_stress(op)`: from the switched model. With a symmetric pulse number the six switches are one
  class with time shifts of sixths of the period and the three inductors one class with shifts of thirds.
  Soft or hard is decided from the current direction at the edge (`commutation_basis: current_direction`):
  a position that turns on into forward current is hard, one that turns on while its own diode conducts is
  soft; a reverse-recovery event is written where the complementary switch turns on into a conducting diode.
- `analytical_stress_set(rated)`: rated power, half and one-fifth load at the rated power factor.
- `simulated_stress(run_dir)`: from the executed run, one class per slot, nothing assumed symmetric.

The analytical document of the 100 kW point equals the one AIPE-Core generates on its own
(`inverter-100kw/component-stress`, shipped with aipe-core 0.2.1): same slots, classes, time shifts and
labels, every interval, event and breakpoint within 1e-8. Only ids, descriptions and provenance texts differ.

**Document size.** A fundamental period holds some 45 000 solver samples, a hundred times more than the
waveform has corners; written sample by sample the simulated document is 25.6 MB. By default runs of samples
that lie within `1e-4` of the channel's largest magnitude of a straight line are merged
(`linear_tolerance`), which gives 1.45 MB and changes no scalar by more than 2e-5 relative. The tolerance is
stated in the provenance; `linear_tolerance=0` keeps every sample. Switching events are never merged.

## Control baseline (`control.py`)

`aipe-electrical inverter-control design` designs the current loop in the synchronous (dq) frame on the
averaged plant: per axis `L di/dt + R i = v`, with the cross-coupling `w L` and the source voltage fed
forward. The plant is discretised with a zero-order hold at one update per switching period and one sample of
computation delay; the PI zero sits on the plant pole and the gain sets the crossover (default: a twentieth
of the switching frequency). It reports the gains, the z-plane margins and the closed-loop step response,
from the same generic `control` parts the DAB baseline uses. For 250 uH, 2 mOhm, 10.05 kHz: `K_p` = 0.789
V/A, `K_i` = 6.31 V/(A s), crossover 505 Hz, phase margin 62.9 degrees, gain margin 10.05 dB.

The design also answers what closing the loop does to the resistance sensitivity of the open-loop circuit
(`resistance_sensitivity` in its output): with the same gains and 3 mOhm more in the plant than designed for,
the closed loop stays stable and its DC gain stays 1, because the PI integrator sets the current. So on the
averaged model the sensitivity is gone: the current, and with it the power into a stiff source, follows the
reference, and the resistance shows up in the bridge voltage instead. This is computed on the averaged model,
not observed in a switching run.

That is a design on a model. Not done: a closed-loop simulation with the switching circuit, a PLL, the
DC-link voltage loop, anti-windup, dead-time compensation. A closed-loop switching run would need the
modulator inside the solver (behavioural sources that compare the controller output with the carrier) or a
co-simulation step per switching period; neither exists here.

## Limits

- Ideal switches, no dead time, stiff DC link, balanced sinusoidal source, linear range of sine-triangle PWM
  (`M <= 1`), synchronous pulse numbers, steady state.
- No losses: the model and the reference netlist are lossless or nearly so. Soft/hard labels are
  current-direction conditions, a necessary condition only.
- No LCL filter, no grid impedance, no unbalance, no overmodulation, no space-vector or discontinuous PWM.
- No comparison with another simulator or with a measurement.
