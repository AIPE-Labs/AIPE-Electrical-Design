# AIPE — Electrical Design

`aipe_electrical` is the circuit-level design library of the AIPE (AI for Power Engineering) ecosystem. Everything it knows about one converter topology sits in one unit: the analytical model, the switching-circuit simulation executed with ngspice, the control design, and a test that compares the analytical with the simulated results. There are two such units: the dual active bridge (DAB) with single-phase-shift (SPS) modulation, worked out for the AIPE 10 kW case (800 V to 400 V, 100 kHz), and the three-phase two-level inverter with sine-triangle PWM, worked out at 100 kW and 10 kW (800 V DC link, 400 V, 50 Hz, 10.05 kHz). The package also has continuous-conduction sizing formulas for basic DC-DC stages and a first-order buck loss estimate.

The simulation and control code came from AIPE-Simulation-Skills 0.2.1 in v0.3.0 ([CHANGELOG.md](CHANGELOG.md) has the old-to-new mapping). The former experimental "PEA" application was retired in v0.2.0 (last revision: commit `e19baaf` in this repository's history); its thermal module lives in AIPE-Thermal-Design (`aipe_thermal`).

## Features

- **Analytical SPS model of the DAB** (standard library only): power, maximum power, phase shift or total series inductance for a target power, the exact piecewise-linear series current (RMS, peak, value at any instant), switching-instant currents, power-flow direction, sampled waveforms, an optional magnetising inductance for the secondary-side currents, and a lossless design-space sweep with Pareto screening.
- **Executed switching simulation**: a typed circuit specification, SPS gate timing and an ngspice netlist generator for an ideal model (Level 1) and a behavioural non-ideal model (Level 2: dead time, output capacitance, body diode, leakage, DC-link parasitics); a runner that stores netlist, solver log, raw data, an HDF5 waveform dataset and an engineering summary with hashes, and that says so when a run failed or is not a periodic steady state.
- **Control design**: discrete SPS modulator (limits, slew, timer quantisation, dead time), cycle-averaged plant, PI and 2P2Z compensators with z-plane margins, closed-loop host simulation with protection (nominal, fault and input-sag scenarios).
- **Cross-check**: the analytical model against the executed simulation, quantity by quantity, at stated tolerances (`aipe-electrical dab-sim crosscheck`, `tests/test_dab_crosscheck.py`). At the 10 kW point every quantity agrees within 0.21 % (port powers within 0.04 %) when the analytical model is given the circuit's magnetising inductance. Without it the analytical secondary switching current is 14 % too low (28.6 A against 32.5 A simulated at L_m = 1 mH); the cross-check reports that number too ([docs/validation.md](docs/validation.md)).
- **Component Stress**: the hand-over to device, magnetics, capacitor and thermal models in AIPE-Core's 0.2 format, from the analytical model, at the design's operating points (rated, partial load, reverse) and reduced from an executed run; the analytical and the simulated document of the 10 kW point agree within 0.24 % on every quantity a consumer reads, and the analytical one equals the fixture AIPE-Core generates independently ([docs/component-stress.md](docs/component-stress.md)).
- **Three-phase two-level inverter** (since v0.5.0): a switched ideal model with sine-triangle PWM (every switching instant, the current ripple, the six switch positions, the DC-link capacitor current) next to the classical closed forms; the generated ngspice circuit with ideal elements; a cross-check in which the switch and capacitor RMS currents agree within 0.1 % and every quantity within 0.7 % at 100 kW and 10 kW (ngspice 42 and 45.2); Component Stress from both, the analytical document equal to AIPE-Core's own 100 kW fixture; a dq current-loop design on the averaged plant ([docs/three-phase-inverter.md](docs/three-phase-inverter.md)).
- Generic parts outside the topology units: ngspice location, qualification, runner, raw-file reader and experiment runner; netlist fragments; waveform metrics, dataset and steady-state detection; reduction of sampled waveforms to Component Stress; cross-check rows; discrete controllers; Pareto helpers.
- CCM sizing for buck, boost, inverting buck-boost, SEPIC and Cuk; first-order hard-switched buck losses.
- Explicit semantics: SI units, turns ratio `N_p/N_s`, total primary-referred series inductance, phase shift sign (`phi > 0`: port 1 to port 2). ZVS is reported only as a necessary current-direction condition, never as "ZVS confirmed".
- JSON in/out helpers and the `aipe-electrical` command line.

## What the models do not cover

- Two topologies, one modulation scheme each: DAB with SPS (extended, dual and triple phase shift are not modelled) and the two-level inverter with sine-triangle PWM (no space-vector or discontinuous PWM, no dead time, no LCL filter; [docs/three-phase-inverter.md](docs/three-phase-inverter.md) says what a space-vector variant would change).
- The inverter circuit runs in open loop into a stiff source and is nearly lossless on purpose: with a phase reactance of 0.08 Ohm, 3 mOhm of series resistance moves the 100 kW power by 1.9 %. Its current-loop baseline is a design on the averaged plant; no closed-loop switching simulation exists.
- The analytical model is a lossless idealisation: no dead time, no losses, stiff DC ports. The magnetising current is neglected unless you pass `l_magnetising` (`--l-magnetising`, key `l_magnetising_H`, also on `design` and `sweep`); neglecting it at the 10 kW point with L_m = 1 mH understates the secondary peak and switching current by 14 % (4 A) and the secondary RMS current by 2.1 %.
- ZVS is a current-direction condition only. There is no charge-based ZVS check: output capacitance and dead time are not in the analytical model. Its Component Stress marks every switching event accordingly (`commutation_basis: current_direction`); only a Level 2 simulation reads soft or hard from the drain-source voltage.
- The simulation has dead time, output capacitance and losses only in the behavioural Level 2 model, with datasheet-sourced or assumed parameters. No manufacturer SPICE model is executed or bundled, and there is no comparison with another simulator or with a measurement.
- The control baseline runs on a lossless cycle-averaged plant on the host. No firmware was built; loop margins are model margins.
- No magnetics, thermal or cost model: the design-space sweep screens the electrical operating point only.

## Installation

To use the package (one line, then a check that needs no file, no network and no ngspice):

```bash
python -m pip install "aipe-electrical[sim,core] @ git+https://github.com/AIPE-Labs/AIPE-Electrical-Design@v0.6.0"
aipe-electrical self-test           # exit 0: both analytical models reproduce their stored results
aipe-electrical dab-sps analyse --v1 800 --v2 400 --turns-ratio-np-ns 2 --f-sw 100e3 --l-series-total 35e-6 --power 10000
```

The self-test says in its output what a pass shows and what it does not: it does not show that ngspice is installed or that a circuit simulation agrees with the models. ngspice is needed only for `dab-sim run` and `crosscheck`, `dab-control verify` and `inverter-sim run` and `crosscheck`; check it with `aipe-electrical ngspice doctor` and the cross-check commands.

To work on the package:

```bash
pip install -e ".[dev]"             # analytical models and their commands: standard library only
pip install -e ".[dev,sim,plot]"    # plus simulation, waveform analysis, control design (numpy, h5py, PyYAML, matplotlib)
pip install -e ".[dev,core]"        # plus Component Stress output (aipe-core 0.2.x from PyPI)
sudo apt-get install ngspice        # the solver, for executed simulations (Windows: set AIPE_NGSPICE or AIPE_TOOLS_DIR)
python -m pytest
```

Without the `sim` extra the simulation and control tests are not collected, without `core` the Component Stress tests; without ngspice the solver tests are skipped. CI installs both and fails if any test is skipped.

## Usage

```bash
aipe-electrical dab-sps analyse --input examples/dab-10kw-sps.json
aipe-electrical dab-sps design --v1 800 --v2 400 --power 10000 --f-sw 100e3 --phi-deg 22.5
aipe-electrical dab-sps sweep --v1 800 --v2 400 --power 10000 --f-sw 50e3,100e3 --turns-ratio-np-ns 2 --l-series-total 25e-6,35e-6,50e-6
aipe-electrical dcdc buck --v-in 12 --v-out 5 --i-out 2 --f-sw 100e3

aipe-electrical ngspice doctor                                   # is ngspice installed and numerically sound?
aipe-electrical dab-sim run --analytic-start --out runs/dab-l1   # execute the 10 kW Level 1 circuit
aipe-electrical dab-sim crosscheck --out runs/crosscheck         # analytical against simulated, with differences
aipe-electrical dab-control design                               # loop coefficients and margins

aipe-electrical dab-sps stress --input examples/dab-10kw-sps.json --l-magnetising 1e-3 --output stress.json   # Component Stress
aipe-electrical dab-sps stress-set --input examples/dab-10kw-sps.json --output stress/set.json                 # rated, partial load, reverse
aipe-electrical dab-sim stress --run runs/dab-l1 --out stress-simulated.json                                   # from the executed run

aipe-electrical inverter-spwm analyse --input examples/inverter-100kw-spwm.json            # switched model and closed forms
aipe-electrical inverter-spwm stress --input examples/inverter-100kw-spwm.json --output inverter-stress.json
aipe-electrical inverter-sim crosscheck --point 100kw --out runs/inverter-crosscheck       # switched model against ngspice (5 s)
aipe-electrical inverter-control design                                                    # dq current-loop gains and margins
```

```python
import math
from aipe_electrical.topologies.dab import sps

op = sps.SpsOperatingPoint(v1=800, v2=400, turns_ratio_np_ns=2, f_sw=100e3,
                           l_series_total=35e-6, phi_rad=math.radians(22.5))
sps.power(op)        # 10000.0 W (port 1 -> port 2)
sps.current_rms(op)  # 13.6775 A
sps.analyse(op)      # JSON-ready report with SI units and ZVS current-direction conditions

from aipe_electrical.topologies.dab.crosscheck import crosscheck_operating_point
report = crosscheck_operating_point(out_dir="runs/crosscheck")   # needs the sim extra and ngspice
```

## Layout

```
src/aipe_electrical/
  topologies/dab/   sps, sweep                       analytical model, design sweep
                    spec, gating, netlist, run       switching circuit for ngspice
                    waveform_analysis                summary of an executed run
                    modulator, plant, control_baseline   control
                    crosscheck                       analytical against simulated
                    stress                           Component Stress from both
  topologies/three_phase_inverter/
                    spwm                             switched analytical model, closed forms
                    spec, netlist, run               switching circuit for ngspice, summary
                    crosscheck, stress, control      as for the DAB
  stress.py         Component Stress helpers         generic (AIPE-Core 0.2 contract)
  stress_reduction.py   sampled waveforms to Component Stress records   generic
  netlists.py       ideal switch position, models, solver lines         generic
  crosschecks.py    cross-check rows, Component Stress comparison       generic
  ngspice/          locate, runner, rawfile, experiment   generic
  waveforms/        piecewise, metrics, dataset, steady_state, plots
  control/          controllers, ztf
  analysis/         dcdc, losses
  optimisation/     pareto
  interfaces/       cli, sim_cli, json_io
```

A further topology is one more sub-package under `topologies/` with the same parts, its commands in `interfaces/` and its own cross-check test. Adding the inverter showed that the 0.4.0 layout was not there yet: netlist fragments, the experiment runner, the sample reduction and the cross-check rows sat inside the DAB unit. They were moved out in v0.5.0 with the DAB's outputs unchanged ([CHANGELOG.md](CHANGELOG.md)).

## Project Information

- Version: 0.6.0 (`aipe_electrical.__version__`)
- Status: Alpha
- Developer: Fulong Li
- Organisation: Spirit Connect / AIPE Labs
- Repository: https://github.com/AIPE-Labs/AIPE-Electrical-Design
- License: MIT (`LICENSE`)

## Documentation

- [AGENTS.md](AGENTS.md) — entry point for AI agents and scripts: every command, its input keys, output shape and exit status
- [docs/models.md](docs/models.md) — SPS derivation, sign conventions, ZVS condition, limits, CCM and loss formulas
- [docs/three-phase-inverter.md](docs/three-phase-inverter.md) — the inverter unit: circuit, switched model, what space-vector PWM would change, simulation, limits
- [docs/component-stress.md](docs/component-stress.md) — Component Stress output: the producers, slots, what is exact and what is not
- [docs/dab-simulation-models.md](docs/dab-simulation-models.md) — the Level 1 and Level 2 ngspice models and the numerical lessons behind them
- [docs/dab-control.md](docs/dab-control.md) — digital SPS control baseline: modulator, plant, loops, protection
- [docs/waveform-dataset.md](docs/waveform-dataset.md) — the `waveforms.h5` format other packages read
- [docs/validation.md](docs/validation.md) — what was executed, with the measured analytical-versus-simulated differences
- [docs/migration.md](docs/migration.md) — `pea.*` to `aipe_electrical` mapping (v0.2.0) and where the v0.3.0 mapping is
- [CHANGELOG.md](CHANGELOG.md) — release notes, including the mapping from `aipe_simulation` to `aipe_electrical`
- [CONTRIBUTING.md](CONTRIBUTING.md) — development setup, how to add a topology, how a release is made
- [aipe.yaml](aipe.yaml) — AIPE capability manifest (`aipe.electrical-design`)
