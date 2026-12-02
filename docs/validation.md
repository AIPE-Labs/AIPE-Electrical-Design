# Validation record

What has actually been executed, where, and how to repeat it. Newest first. "Analytical" is the lossless
SPS model (`aipe_electrical.topologies.dab.sps`), "simulated" an executed ngspice run of the generated
switching circuit. Nothing here is a comparison with another simulator or with a measurement; none exists yet.

## v0.4.0 (2026-12-02): Component Stress from both models

Question: this repository now hands component-level models an AIPE-Core 0.2 Component Stress document, from
the analytical model and from an executed run. Do the two documents of the same point say the same thing to a
consumer, and does the analytical one agree with the fixture AIPE-Core generates on its own?

Setup as below (Ubuntu 24.04, Python 3.13, ngspice 42) plus `pip install -e ".[core]"` (aipe-core 0.2.0).

```sh
aipe-electrical dab-sim crosscheck --out runs/crosscheck      # writes stress-analytical.json, stress-simulated.json, stress-comparison.md
python -m pytest -s tests/test_dab_stress.py tests/test_dab_stress_ngspice.py
```

**Analytical against simulated**, 10 kW point, Level 1 netlist, analytical model with L_m = 1 mH. Both documents
pass Core's checker. Compared per slot on what a consumer reads, 83 quantities; the table gives one position
of each bridge and the passive components, and the largest difference found over all eight positions:

| Slot | Quantity | Analytical | Simulated | Difference (%) | Tolerance (%) |
| --- | --- | ---: | ---: | ---: | ---: |
| switch.s1 | current, RMS | 9.6715 A | 9.6693 A | -0.023 | 1 |
| switch.s1 | current, average | 6.25 A | 6.2499 A | -0.001 | 1 |
| switch.s1 | turn-on current (soft) | -14.2857 A | -14.2616 A | +0.169 | 3 |
| switch.s1 | turn-off current (hard) | 14.2857 A | 14.2558 A | -0.210 | 3 |
| switch.s1 | switched voltage | 800 V | 800.01 V | +0.001 | 1 |
| switch.s5 | current, RMS | 19.7462 A | 19.7429 A | -0.017 | 1 |
| switch.s5 | current, average | -12.5 A | -12.4929 A | +0.036 | 1 |
| switch.s5 | turn-on current (soft) | -32.5714 A | -32.5218 A | +0.152 | 3 |
| switch.s5 | turn-off current (hard) | 32.5714 A | 32.5375 A | -0.104 | 3 |
| switch.s5 | switched voltage | 400 V | 400.03 V | +0.008 | 1 |
| magnetic.series-inductor | winding current, RMS | 13.6775 A | 13.6771 A | -0.003 | 1 |
| magnetic.series-inductor | flux-linkage swing | 1.000 mV·s | 1.002 mV·s | +0.187 | 1 |
| magnetic.transformer | primary / secondary current, RMS | 13.6775 / 27.9253 A | 13.6771 / 27.9273 A | -0.003 / +0.007 | 1 |
| magnetic.transformer | flux-linkage swing | 4.000 mV·s | 4.0004 mV·s | +0.011 | 1 |
| capacitor.port1 | current, RMS | 5.5520 A | 5.5446 A | -0.134 | 1 |
| capacitor.port2 | current, RMS | 12.4428 A | 12.4609 A | +0.146 | 1 |
| any switch | largest of all rows: reverse peak current of switch.s3 | -14.2857 A | -14.2519 A | +0.237 | 2 |

Event counts and soft/hard labels are equal in both documents (each position: one soft turn-on, one hard
turn-off per period, no reverse recovery). Without L_m in the analytical document the secondary turn-off and
turn-on currents are 4 A short and the comparison fails on exactly those rows, which a test checks.

What made this agreement possible, and what it is worth:

- The simulated event currents are the leg current at the gate edge (i_this − i_complement), not the switch
  current a few samples away. A first version sampled the switch current 50 ns after the edge and was 23 %
  off, because the current slews at 46 A/µs right after the edge. That was a reduction error, not a model
  difference.
- The Level 1 netlist has no dead time, so its soft/hard labels can only be current-direction based, like the
  analytical ones. Agreement of the labels therefore shows that both models see the same current directions,
  not that zero-voltage switching happens.
- The stiff-port capacitor current of the simulated document is derived the same way as the analytical one
  (alternating part of the bridge current), so that row compares the bridge currents, not a capacitor model.

**Analytical against AIPE-Core's fixture.** For 10 kW and for 5 kW without magnetising inductance, the document
produced here equals `examples/dab-10kw/component-stress.json` and `component-stress-half-load.json` of
AIPE-Core v0.2.0: same slots, classes, time shifts, every interval, event, waveform breakpoint and commutation
label, numbers within 1e-8 relative. Differences: ids, descriptions and provenance texts only. Nothing in
Core's fixture was found wrong. Core's generator and this model were written separately from the same closed
forms, so this is a check of the mapping into the contract, not an independent check of the physics.

**Level 2 run** (Workflows specification, dead time 200 ns, output capacitance, RC port). The document passes
Core's checker. What it shows that the ideal models cannot: every position turns on with a collapsed
drain-source voltage (soft, read from the voltage waveform); intervals with the gate off and reverse current
(dead-time diode conduction); blocking voltages 810.5 V and 412.3 V (overshoot); the primary turn-on current is
-5.8 A instead of -14.3 A because the current slews during the dead time; capacitor banks with their
capacitance and voltage ripple. Its switch RMS currents agree with the run's summary within 0.03 % (other
window, trapezoidal there). It is not compared with the analytical document at a tolerance, for the reasons
given under v0.3.0.

**Design-point set.** Four members from the rated point: rated, half load, one-fifth load, rated in reverse;
all pass Core's checker; Core reads the set back from files.

Tests: 462 collected with the `sim` and `core` extras and ngspice (34 marked as solver tests), none skipped;
233 with `core` only; 163 on the standard library alone.

Not established: anything about hardware. No measurement, no manufacturer device model, no second simulator.

## v0.3.0 (2026-12-01): analytical model against the executed simulation, in one repository

Question: now that the analytical model, the switching simulation and the control plant of the dual active
bridge live in one package, do they agree at the 10 kW point, and where they do not, why?

Setup: Ubuntu 24.04 container, Python 3.13, `apt-get install ngspice` (ngspice 42), `pip install -e ".[dev,sim,plot]"`.
CI repeats all of it on every push (Python 3.10 to 3.13, ngspice from the runner's Ubuntu package), prints its own
table into the job summary and fails if a row leaves its tolerance or if any test is skipped. The CI runner of
2026-12-01 had ngspice 45.2, not 42: its run of this pull request gave port-2 power 9 996.99 W (-0.030 %),
series-inductor RMS 13.6780 A (+0.003 %) and secondary switching current 32.5228 A (-0.149 %), with 381 tests
collected and none skipped. The table below is the ngspice 42 run.

```sh
aipe-electrical dab-sim crosscheck --out runs/crosscheck      # also: python -m pytest -s tests/test_dab_crosscheck.py
```

Operating point: 800 V to 400 V, N_p/N_s = 2, 100 kHz, 35 uH total series inductance, phase shift 22.5 deg.
Netlist: Level 1 (ideal switches with R_on = 1 mOhm, antiparallel diodes, primary series resistance 20 mOhm,
magnetising inductance 1 mH, 10 ns gate edges, stiff DC ports), 12 cycles from the analytical initial current,
maximum step T/400; the run is a valid periodic steady state.

The analytical column is the model with the circuit's magnetising inductance (L_m = 1 mH, `l_magnetising`,
[models.md](models.md) §1.7); the last column is what the model says without it.

| Quantity | Analytical | Simulated | Difference | Difference (%) | Tolerance (%) | Analytical without L_m |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Power drawn from port 1 | 10 000 W | 10 002.0 W | +2.0 W | +0.020 | 1 | same |
| Power delivered to port 2 | 10 000 W | 9 996.75 W | -3.25 W | -0.032 | 1 | same |
| DC current, port 1 | 12.5 A | 12.5025 A | +0.0025 A | +0.020 | 1 | same |
| DC current, port 2 | 25 A | 24.9919 A | -0.0081 A | -0.032 | 1 | same |
| Series-inductor current, RMS | 13.6775 A | 13.6779 A | +0.0004 A | +0.003 | 1 | same |
| Series-inductor current, peak | 14.2857 A | 14.3154 A | +0.030 A | +0.208 | 2 | same |
| Transformer primary current i_s/n, RMS | 13.9627 A | 13.9644 A | +0.0018 A | +0.013 | 1 | 13.6775 A (simulation +2.10 %) |
| Secondary current, RMS | 27.9253 A | 27.9289 A | +0.0036 A | +0.013 | 1 | 27.3551 A (simulation +2.10 %) |
| Secondary current, peak | 32.5714 A | 32.6284 A | +0.057 A | +0.175 | 2 | 28.5714 A (simulation +14.20 %) |
| Primary switching current (i_L at the rising edge of v_ab) | -14.2857 A | -14.2616 A | +0.024 A | +0.169 | 3 | same |
| Secondary switching current (i_s at the rising edge of v_cd) | 32.5714 A | 32.5218 A | -0.050 A | -0.153 | 3 | 28.5714 A (simulation +13.83 %) |
| Phase shift | 22.5 deg | 22.5000 deg | -2e-7 deg | 0.000 | 0.5 | same |

Reading it:

- **With the magnetising inductance in the analytical model, every quantity agrees within 0.21 %.** The 5.3 W
  between the two port powers is the conduction loss the netlist has and the analytical model does not
  (13.68 A RMS in 20 mOhm is 3.7 W; the rest is in the switches).
- **Without it, the secondary-side currents are wrong by up to 14 %.** The magnetising current is a triangle
  with the peak n V2 T / (4 L_m) = 2 A on the primary, 4 A on the secondary, at its extreme when the secondary
  bridge switches. Neglecting it understates the secondary peak and switching currents by 4.0 A (14 %) and
  the RMS by 2.1 %. These are the quantities that decide the secondary bridge's switching condition, so a
  design decision about them should not be taken from the model without L_m. The series inductor sits on
  the other side of the magnetising branch and does not carry it, which is why the powers and the
  series-inductor rows are the same with and without.
- `aipe-electrical dab-sim crosscheck --neglect-magnetising` compares against the model without L_m; the four
  affected rows then get their base tolerance plus the magnetising peak relative to the analytical value
  (about 15 %), which is a bound (a current metric cannot move by more than the peak of what is added), not a
  fit. With L_m = 1 H in the netlist (2 mA) the model without L_m agrees within 0.23 % in every row.
- **The 14 % is a property of the L_m = 1 mH assumed in the circuit specification, not of the designed
  transformer.** The field simulation of the designed transformer recorded by AIPE-Workflows v0.3.0 gives
  5.18 mH magnetising and 1.48 uH leakage inductance; feeding those back into the circuit is the Workflows
  `reconcile` step and is not part of this cross-check. With 5.18 mH the magnetising peak would be 0.39 A
  on the primary (computed from the formula above, not simulated here).
- The analytical model still has no charge balance: with or without L_m its ZVS statement is a
  current-direction condition.

The power law of the control plant, which since this release is the analytical model's, at three phase shifts
(`aipe-electrical dab-control verify`, T/200):

| phi (deg) | P analytical (W) | P2 simulated (W) | Difference (%) | P1 simulated (W) | Difference (%) | i_L RMS analytical (A) | i_L RMS simulated (A) | Difference (%) |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 10 | 4797.2 | 4795.9 | -0.026 | 4797.1 | -0.001 | 6.231 | 6.233 | +0.039 |
| 22.5 | 10000.0 | 9995.3 | -0.047 | 10000.9 | +0.009 | 13.678 | 13.680 | +0.019 |
| 35 | 14321.0 | 14314.5 | -0.045 | 14326.7 | +0.040 | 20.732 | 20.735 | +0.016 |

The move itself: the Level 2 run of the Workflows specification gives the same numbers as before the move
(input 9694.38 W, output 9607.95 W, i_L RMS 13.2998 A, port-2 voltage 392.080 V, loss 131.23 W; compare the
"Linux, ngspice 42" column below). The generated netlist differs from the one of AIPE-Simulation-Skills 0.2.1 in
its generator comment line only, so its SHA-256 changed; `tests/test_dab_level2_ngspice.py` checks that
restoring that line restores the recorded hash.

Tests: 381 collected with the `sim` extra and ngspice, 25 of them marked as solver tests, none skipped. Without the
extra, 161 analytical tests run on the standard library alone. Before the move: 119 here, 243 in
AIPE-Simulation-Skills (one of them always skipped: its cross-check against this repository's model, which now runs).

What this does and does not establish:

- The analytical model and the ideal switching simulation describe the same circuit to 0.21 %, once the
  analytical model is given the magnetising inductance; the size of the error without it is recorded.
- Both were written in this project. Agreement between them rules out errors in one that the other does not
  share (signs, factors of n, time origin, RMS integration); it is not evidence that either describes hardware.
- The Level 2 behavioural model is not compared with the analytical model at a tolerance: it has 200 ns dead
  time and 1.4 % loss, and delivers 9.6 kW into its resistive load at 22.5 deg. That difference is reported,
  not bounded.

## Record carried over from AIPE-Simulation-Skills v0.2.1 (2026-11-27): the executed DAB simulation on a clean Linux machine

Written when the code was the `aipe_simulation` package (command `aipe-sim`); kept as written.

Question: can the ngspice simulation that the AIPE-Workflows 10 kW dual-active-bridge example relies on be
repeated by anyone, without the Windows machine it was first recorded on?

Setup: a fresh Ubuntu 24.04 container, Python 3.13, `apt-get install ngspice` (ngspice 42),
`pip install -e ".[dev,plot]"`. Nothing else.

| Check | Result |
| --- | --- |
| `aipe-sim doctor` | ngspice 42 found on `PATH`; RC step-response qualification passed (relative errors 2e-6 and 7e-7) |
| `python -m pytest -q tests/` | 242 passed, 1 skipped, about 15 s. All solver-marked tests executed. The skip is an optional cross-check against a file of another repository (AIPE-Design-Agent) |
| Level 1 (ideal) run, Workflows specification `phi_22p5`, 12 cycles | valid steady state in 0.1 s |
| Level 2 (behavioural) run, Workflows specification `circuit-sim-level2`, 160 cycles, 1.4e5 time points | valid steady state in 7 s |

Comparison with the results recorded in AIPE-Workflows (`examples/dab-10kw/results/`, commit 6284f18,
ngspice 47 on Windows 11, 2026-10-21). The generated netlists are byte-identical (same SHA-256), so the
only differences are solver version and platform:

| Quantity (Level 2) | Linux, ngspice 42 | Windows, ngspice 47 | Relative difference |
| --- | --- | --- | --- |
| Input power | 9694.38 W | 9694.20 W | 1.9e-5 |
| Output power | 9607.95 W | 9607.83 W | 1.2e-5 |
| i_L RMS | 13.2998 A | 13.2997 A | 8e-6 |
| i_L peak | 14.3449 A | 14.3438 A | 7e-5 |
| Port 2 voltage | 392.080 V | 392.077 V | 6e-6 |
| Total loss | 131.23 W | 131.66 W | 3.3e-3 |
| Peak drain-source voltage, primary / secondary | 810.5 / 412.3 V | 810.1 / 412.3 V | 5e-4 |

Level 1 agrees to 2e-5 in power and RMS current; its total loss (5.56 W against 5.46 W) differs by 2 %
because it is a 5 W difference of two 10 kW averages. The HDF5 file hashes differ between the two machines,
as they must: the solvers choose different time points (140 121 against 139 224).

What this does and does not establish:

- The executed simulation is reproducible from this repository with the stock Ubuntu ngspice package. It
  does not depend on ngspice 47 or on Windows.
- CI now repeats the Level 2 run on every push (`tests/test_dab_level2_ngspice.py`) and fails if power,
  current or port voltage move by more than 0.1 %, or the loss by more than 3 %, from the recorded result.
  Before this release CI executed ngspice but only the Level 1 model.
- It is agreement between two versions of one solver on one model. It is not a validation of the model
  against another simulator, a manufacturer device model or a measurement; none of those exists yet.
