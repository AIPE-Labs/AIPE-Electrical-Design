# Changelog

## 0.6.0 — 2026-12-08

The package can be installed with one line and checked with one command, and its manifest says so in the
form AIPE-Registry 0.3 prints for agents. No model and no existing output changed.

**Why 0.6.0:** one new public command (`self-test`). Nothing was removed.

### Added

- `aipe-electrical self-test` (`aipe_electrical.selftest.run_self_test`): recomputes the 10 kW dual active
  bridge point and the 100 kW inverter point and compares five quantities each with stored values (relative
  tolerance 1e-9); with aipe-core installed it also passes both Component Stress documents through
  AIPE-Core's validator. No file, no network, no ngspice; standard library only. Exit status 1 if a check
  fails. The report states what a pass shows and what it does not: it does not show that ngspice is installed
  or that a circuit simulation agrees with the models (that is `ngspice doctor` and the cross-check commands).
  Whether an ngspice executable is found is reported for information and never makes it fail.
- `aipe.yaml`: `quickstart` (install line, what it cannot bring, `self_test`, `first_command`, a
  documentation entry point) and five `tasks` with their usual next steps (AIPE-Registry 0.3).
- CI job `quickstart`: builds the wheel, installs it with the `sim` and `core` extras into a clean
  environment and runs the manifest's `self_test` and `first_command`, as written there, from an empty
  directory on a runner without ngspice. It fails if the install line does not name the package version.

### Changed

- The `core` extra installs aipe-core from PyPI (`aipe-core[validation]>=0.2.2,<0.3`) instead of from a Git
  tag. The 0.2 schemas are unchanged since 0.2.0. With this the package has no direct-URL dependency, so
  `"aipe-electrical[sim,core] @ git+https://...@v0.6.0"` installs in one line.
- CI validates `aipe.yaml` with the AIPE-Registry validator (added after 0.5.0 at Registry v0.2.1, now
  v0.3.0) together with the manifest of AIPE-Core 0.2.2 and the Registry's snapshots of the repositories the
  tasks name as next steps. The validator needs those manifests to know the ids; what it reports about files
  of those other repositories is printed and not checked here.

## 0.5.0 — 2026-12-02

A second topology unit: the three-phase two-level inverter with sine-triangle PWM, with the same parts as
the dual active bridge. Adding it showed where the layout of 0.4.0 was not yet right, and that was fixed in
the same release. Every command and JSON report of 0.4.0 is unchanged.

**Why 0.5.0:** a new topology, nine new commands, five new shared modules. Nothing was removed.

### Added

- `aipe_electrical.topologies.three_phase_inverter` ([docs/three-phase-inverter.md](docs/three-phase-inverter.md)):
  - `spwm` (standard library only): `SpwmOperatingPoint`, `solve` (a switched ideal model: every switching
    instant of sine-triangle PWM with natural sampling, linear current pieces, the six switch positions split
    into forward and reverse conduction, the DC-link capacitor current), `fundamental`, `closed_form_stress`
    (the classical ripple-free results), `analyse`. Its docstring and the document state what a space-vector
    variant would change: only the reference gains a zero-sequence term; it is not implemented.
  - `spec`, `netlist`, `run`: `InverterCircuitSpec`, an ngspice netlist of ideal elements only, an executed
    run with dataset and summary (schema `aipe-inverter-waveform-summary/0.1`) that is valid only as a
    periodic steady state. Load: one inductor per phase into a balanced sinusoidal source in star without
    neutral.
  - `crosscheck`: the switched model against the executed run (schema `aipe-inverter-spwm-crosscheck/0.1`),
    with the closed forms next to it, the Component Stress comparison and the measured run time.
  - `stress`: `analytical_stress`, `analytical_stress_set` (rated, half and one-fifth load) and
    `simulated_stress`. Slots: six switch positions, three phase inductors, the DC-link capacitor.
  - `control`: `design_dq_current_loop`, PI gains and z-plane margins of the dq current loop on the averaged
    plant with one sample of delay. A design only; no closed-loop switching simulation.
- Reference points: 100 kW (800 V DC link, 400 V, 50 Hz, 201 pulses = 10.05 kHz, power factor 0.9 lagging,
  250 uH per phase), which is AIPE-Core's fixture, and 10 kW (2.5 mH).
  - The analytical Component Stress of the 100 kW point equals AIPE-Core's
    `inverter-100kw/component-stress` fixture: structure, labels
    and counts without difference, numbers within 1.1e-8. Nothing in Core's fixture was found wrong.
  - Against ngspice 42: switch and DC-link capacitor RMS currents within 0.05 %, phase RMS current within
    0.01 %, power within 0.14 %, displacement angle within 0.66 % (100 kW) and 0.10 % (10 kW); Component
    Stress of both models within 0.19 % (100 kW) and 0.32 % (10 kW) over 95 quantities, event counts and
    labels equal. Against ngspice 45.2 on the CI runner: switch RMS current within 0.08 %, power within
    0.14 %, Component Stress within 0.50 %. The tables are in [docs/validation.md](docs/validation.md).
  - Run time: one cross-check takes 4.8 s locally and about 6 s on the CI runner (solver 1.3 to 1.5 s for
    40 ms of circuit time); both points add 17 s to a CI job. The inductors start on the periodic currents
    of the switched model, so two fundamental periods are enough.
  - `inverter-control design` also reports that the closed loop keeps its DC gain of 1 with 3 mOhm more
    series resistance than designed for (averaged model): the open-loop sensitivity does not reach the
    current once the loop is closed.
- Commands `inverter-spwm analyse|stress|stress-set`, `inverter-sim default-spec|netlist|run|stress|crosscheck`
  (`--point 100kw|10kw` or `--spec`), `inverter-control design`; JSON helpers
  `json_io.inverter_operating_point_from_dict` and `analyse_inverter_spwm`; examples
  `examples/inverter-100kw-spwm.json` and `inverter-10kw-spwm.json`.
- Shared modules (see "Layout" below): `aipe_electrical.netlists`, `aipe_electrical.ngspice.experiment`,
  `aipe_electrical.stress_reduction`, `aipe_electrical.crosschecks`, and `aipe_electrical.stress.stress_set`.
- `compare_stress` and `stress_scalars` report, per kind of switching event, the mean magnitude of the
  current at the hard events (`hard_current_abs_mean`). Over a sine the signed mean of the event currents is
  near zero; this is the number a switching-loss model reads.
- CI runs the inverter cross-check at both points on every push, prints the tables and the run time to the
  job summary and validates the documents with `aipe-core validate`.

### Layout: what a second topology needed

The claim of 0.3.0 and 0.4.0, "a second topology is one more sub-package; nothing generic has to change",
did not hold. Five things the inverter needed sat inside the DAB unit. They were moved to shared modules and
the DAB unit now uses them:

| was inside `topologies/dab/` | now | used by |
| --- | --- | --- |
| switch position, model cards, solver options of the netlist | `aipe_electrical.netlists` | both netlist generators |
| run ngspice and store netlist, log, dataset, summary, `run.json` | `aipe_electrical.ngspice.experiment.execute` | `run_dab`, `run_inverter` |
| solver samples to conduction intervals, events, waveforms, flux linkage | `aipe_electrical.stress_reduction` | both `simulated_stress` |
| building a stress set from design points | `aipe_electrical.stress.stress_set` | both `analytical_stress_set` |
| cross-check rows, table, Component Stress comparison | `aipe_electrical.crosschecks` | both `crosscheck` modules |

The DAB's outputs did not change: the generated netlists are byte-identical (the netlist hash test passes
unchanged), and the simulated Component Stress of a stored Level 1 and Level 2 run is identical to that of
0.4.0 except for the version string. The inverter unit imports nothing from the DAB unit.

What is still per topology and will be written again for a third one: the steady-state check and the summary
of a run (different quantities), the choice of slots, and one block of commands in `interfaces/sim_cli.py`
and `interfaces/cli.py`. The control parts differ in depth: the DAB has a modulator, a plant and a
closed-loop host simulation, the inverter a loop design only.

### Changed

- `component_stress.rows` in the DAB's `crosscheck.json` and `stress-comparison.md` have 99 rows instead of
  83: the hard-switched current rows were added. No existing row changed.
- `tests/test_dab_stress.py` shares its document comparison with the inverter test (`tests/_compare.py`).
- The `core` extra pins aipe-core 0.2.1 (schemas as 0.2.0). The tests compare with the fixtures that ship
  in that package (`aipe_core.example_path`); the copies under `tests/data/core-0.2.0/` are gone.
- `dab-sim stress` takes `--linear-tolerance` (`simulated_stress(..., linear_tolerance=...)`). The default
  0 keeps every solver sample, as in 0.4.0.
- `aipe.yaml`: capabilities `three-phase-inverter-spwm-analysis` and
  `three-phase-inverter-circuit-generation` added; `compatibility` declares `core: 0.2.x` and
  `engineering_state: 0.2.x` (AIPE-Registry accepts this from its v0.2.0).

### Limits that remain

The inverter model has ideal switches, no dead time, a stiff DC link and the linear range of sine-triangle
PWM. Its circuit runs in open loop and is nearly lossless on purpose: with a phase reactance of 0.08 Ohm,
3 mOhm of series resistance moves the 100 kW power by 1.9 %. No space-vector PWM, no LCL filter, no
closed-loop switching simulation, no comparison with another simulator or a measurement. The DAB limits of
0.4.0 are unchanged.

## 0.4.0 — 2026-12-02

This repository now produces Component Stress, the hand-over to component-level models defined by
AIPE-Core 0.2.0, for the dual active bridge: from the analytical model, at the design's operating points,
and from an executed ngspice run. Everything that existed keeps its output: every JSON report and every
command of 0.3.0 is unchanged (checked byte for byte on `dab-sps analyse`, `design` and `sweep`).

**Why 0.4.0:** one new capability, three new commands, one new optional dependency. Nothing was removed.

### Added

- `aipe_electrical.topologies.dab.stress`: `analytical_stress(op)`, `analytical_stress_set(rated)` and
  `simulated_stress(run_dir)`, returning `aipe_core.ComponentStress` / `StressSet`. They build AIPE-Core's
  typed objects and write through AIPE-Core's writer after its checker has passed.
  - Analytical: two switch classes with half-period shifts, exact linear pieces, with or without the
    magnetising inductance; every switching event is marked `commutation_basis: current_direction`.
  - Set: rated, half load, one-fifth load and rated in reverse, each with its role. No voltage corner
    (the specification here has fixed port voltages) and no weights (it has no mission profile).
  - Simulated: one class per switch position, every solver sample a breakpoint, events at the gate edges with
    the leg current at the edge, soft or hard from the drain-source voltage where the netlist has dead time
    (`voltage_waveform`) and from the current direction where it has none. Refuses a run that is not a valid
    periodic steady state.
- `aipe_electrical.stress`: what every topology shares (linear pieces to Core waveforms, ideal switch
  position from its gate-on windows, `write_stress`, `stress_scalars`, `compare_stress`, `format_comparison`).
- Commands `aipe-electrical dab-sps stress`, `dab-sps stress-set` and `dab-sim stress --run DIR`.
- `aipe-electrical dab-sim crosscheck` also compares the Component Stress of both models (83 quantities per
  slot), writes `stress-analytical.json`, `stress-simulated.json` and `stress-comparison.md`, and adds
  `component_stress` to `crosscheck.json`. Measured at the 10 kW point with ngspice 42: largest difference
  0.24 % (a peak current); switch RMS currents within 0.03 %, event currents within 0.21 %, capacitor RMS
  currents within 0.15 %, flux-linkage swings within 0.19 %; event counts and soft/hard labels equal.
- The analytical document equals AIPE-Core's own fixtures for 10 kW and 5 kW (`examples/dab-10kw/` at Core
  v0.2.0, copies under `tests/data/core-0.2.0/`): structure, labels and numbers to 1e-8; only ids,
  descriptions and provenance texts differ. Nothing in Core's fixture was found wrong.
- Waveform dataset: channels `i_bridge1` and `i_bridge2`, the DC-side currents of the two bridges, from which
  the reduction derives the capacitor currents. Channels were added, none changed
  (`aipe-waveform-dataset/0.1`); the netlist is unchanged, so `netlist_sha256` values are those of 0.3.0,
  while `dataset_sha256` differs because the hash covers every channel.
- `design_for_power(..., l_magnetising=...)`, `sweep_sps_designs(..., l_magnetising=...)`, key
  `l_magnetising_H` and flag `--l-magnetising` on `dab-sps design` and `dab-sps sweep`: the magnetising
  current enters their secondary currents and the secondary ZVS current-direction flag (and the sweep's
  `--require-zvs-current-direction` filter). The result gains the key `l_magnetising_H` only when it is given.
- Optional extra `core` (`aipe-core[validation]` 0.2.0 from its Git tag). Without it the Component Stress
  commands say which extra to install and the cross-check reports the comparison as not available.
- `docs/component-stress.md`; CI validates the produced documents with `aipe-core validate` and runs the
  analytical Component Stress tests in the job that has no numpy.

### Changed

- `crosscheck.json` has the additional key `component_stress`, and `all_within_tolerance` is false when
  that comparison fails. The rows and their tolerances are those of 0.3.0.
- `aipe.yaml`: capability `component-stress-production` added. The `compatibility` fields stay at `0.1.x`
  although the output uses AIPE-Core 0.2.0, until the Registry schema accepts `0.2.x`.

### Limits that remain

The ZVS limits (`zvs_phase_shift_limits`) are still the classical current-direction ones. There is no
charge-based ZVS check and no dead time in the analytical model; its Component Stress says so on every
switching event. Component Stress is steady state only. One topology, one modulation scheme.

## 0.3.0 — 2026-12-01

Circuit simulation and control design of the dual active bridge move here from AIPE-Simulation-Skills.
This repository now owns everything about a topology at circuit level (analytical model, switching
simulation, control), checked against each other in one place; AIPE-Simulation-Skills keeps the usage
skills for simulation tools.

**Source of the moved code:** `AIPE-Labs/AIPE-Simulation-Skills` commit
`493b64a986e1472eef56cc5897d96aefa9564501` (tag `v0.2.1`), package `aipe_simulation` 0.2.1 with its tests,
the test fixture `tests/data/dab-10kw-level2-spec.json` and the documents `docs/dab-models.md`,
`docs/dab-sps-control-spec.md`, `docs/waveform-dataset.md` and the v0.2.1 part of `docs/validation.md`.
The code was reformatted with this repository's ruff settings; behaviour changes are listed under *Changed*.
The netlists use ideal SPICE primitives and behavioural sources written for the generator; no manufacturer
model file and no third-party text came with the move.

**Why 0.3.0:** three public modules of 0.2.0 were renamed and five capabilities were added. The analytical
commands, their JSON keys and their numbers are unchanged.

### Mapping for consumers of `aipe_simulation` 0.2.1 (AIPE-Workflows adapters)

Install: `pip install aipe-simulation-skills` becomes `pip install "aipe-electrical[sim]"` (numpy, h5py,
PyYAML; add `plot` for matplotlib figures). ngspice is installed separately, as before.

Imports. Names inside a module are unchanged unless a row says otherwise:

| `aipe_simulation` 0.2.1 | `aipe_electrical` 0.3.0 |
| --- | --- |
| `aipe_simulation.__version__` | `aipe_electrical.__version__` |
| `aipe_simulation.dab.spec` (`DabCircuitSpec`, `SwitchModel`, `PortModel`, `DcLinkModel`, `SimulationSettings`) | `aipe_electrical.topologies.dab.spec` |
| `aipe_simulation.dab.gating` (`SpsTiming`, `PulseSpec`, `SWITCHES`, `HIGH_SIDE`, `LEG_OF`, `PRIMARY`) | `aipe_electrical.topologies.dab.gating` |
| `aipe_simulation.dab.netlist` (`build_dab_netlist`, `netlist_metadata`, `saved_vectors`, `switch_table`, `SAVED_VECTORS`) | `aipe_electrical.topologies.dab.netlist` |
| `aipe_simulation.dab.run` (`run_dab`, `reanalyse`, `build_dataset`, `DabRunResult`) | `aipe_electrical.topologies.dab.run` |
| `from aipe_simulation.dab import DabCircuitSpec, SpsTiming, PulseSpec, build_dab_netlist, run_dab, DabRunResult` | import each from its module above; `aipe_electrical.topologies.dab` re-exports nothing |
| `aipe_simulation.waveforms.dab_analysis` (`analyse_dab_dataset`, `compare_with_reference`) | `aipe_electrical.topologies.dab.waveform_analysis` |
| `aipe_simulation.waveforms.dataset` (`WaveformDataset`, `Channel`, `FORMAT`) | `aipe_electrical.waveforms.dataset` |
| `aipe_simulation.waveforms.metrics` | `aipe_electrical.waveforms.metrics` |
| `aipe_simulation.waveforms.steady_state` (`find_steady_state_window`, `SteadyStateResult`) | `aipe_electrical.waveforms.steady_state` |
| `aipe_simulation.waveforms.plots` | `aipe_electrical.waveforms.plots` |
| `from aipe_simulation.waveforms import WaveformDataset, rms, ...` | import from `aipe_electrical.waveforms.dataset`, `.metrics`, `.steady_state`; the package re-exports nothing |
| `aipe_simulation.ngspice.locate` (`locate_ngspice`, `qualify_ngspice`, `NgspiceInfo`) | `aipe_electrical.ngspice.locate` |
| `aipe_simulation.ngspice.runner` (`run_netlist`, `NgspiceRun`, `sha256_file`, `sha256_text`) | `aipe_electrical.ngspice.runner` |
| `aipe_simulation.ngspice.rawfile` (`read_raw`, `transient_plot`, `RawPlot`) | `aipe_electrical.ngspice.rawfile` |
| `from aipe_simulation.ngspice import ...` | `from aipe_electrical.ngspice import ...` (same re-exports) |
| `aipe_simulation.control.plant` (`DabSpsPlant`, `DabSpsPlantParameters`, `sps_power`, `sps_output_current`, `output_current_gain`, `phase_shift_for_output_current`, `series_current_at`, `series_current_rms`, `series_current_peak`, `MODEL_ASSUMPTIONS`, ...) | `aipe_electrical.topologies.dab.plant` |
| `aipe_simulation.control.sps_modulator` (`SpsModulator`, `SpsModulatorConfig`, `PhaseRegister`) | `aipe_electrical.topologies.dab.modulator` |
| `aipe_simulation.control.simulate` (`ControlDesign`, `design_controllers`, `run_baseline`, `SCENARIOS`, `Scenario`, `Event`, `ProtectionLimits`, `MODES`) | `aipe_electrical.topologies.dab.control_baseline` |
| `aipe_simulation.control.verify` (`compare_power_with_ngspice`, `format_comparison_table`, `SCHEMA`) | `aipe_electrical.topologies.dab.crosscheck` |
| `aipe_simulation.control.controllers` (`DiscretePI`, `Df22Compensator`, `design_pi_for_static_plant`, `design_2p2z`, `stability_margins`, `LoopSummary`) | `aipe_electrical.control.controllers` |
| `aipe_simulation.control.ztf` (`ZTransfer`) | `aipe_electrical.control.ztf` |
| `from aipe_simulation.control import DiscretePI, Df22Compensator, design_2p2z, design_pi_for_static_plant, stability_margins, ZTransfer` | `from aipe_electrical.control import ...` (same six names) |
| `from aipe_simulation.control import DabSpsPlant, DabSpsPlantParameters, sps_output_current, sps_power` | `from aipe_electrical.topologies.dab.plant import ...` |
| `from aipe_simulation.control import PhaseRegister, SpsModulator, SpsModulatorConfig` | `from aipe_electrical.topologies.dab.modulator import ...` |
| `aipe_simulation.cli.main` | `aipe_electrical.interfaces.cli.main` (with the command names below) |

Commands (options, printed output and exit codes unchanged):

| `aipe-sim` 0.2.1 | `aipe-electrical` 0.3.0 |
| --- | --- |
| `aipe-sim doctor [--ngspice P] [--workdir D]` | `aipe-electrical ngspice doctor [--ngspice P] [--workdir D]` |
| `aipe-sim dab default-spec` | `aipe-electrical dab-sim default-spec` |
| `aipe-sim dab netlist [--spec F] [--out F]` | `aipe-electrical dab-sim netlist [--spec F] [--out F]` |
| `aipe-sim dab run --out D [--spec F] [--ngspice P] [--cycles N] [--max-step-fraction N] [--analytic-start]` | `aipe-electrical dab-sim run ...` |
| `aipe-sim dab analyse --run D` | `aipe-electrical dab-sim analyse --run D` |
| `aipe-sim control design [--design F]` | `aipe-electrical dab-control design [--design F]` |
| `aipe-sim control simulate --out D [--design F] [--scenario S] [--no-figure]` | `aipe-electrical dab-control simulate ...` |
| `aipe-sim control verify --out D [--phi DEG] [--ngspice P] [--cycles N]` | `aipe-electrical dab-control verify ...` |
| `python -m aipe_simulation.cli ...` | `python -m aipe_electrical.interfaces.cli ...` |
| (new) | `aipe-electrical dab-sim crosscheck --out D [--spec F] [--ngspice P] [--cycles N]` |

Capability ids in `aipe.yaml`. The ids are unchanged; their owner changes from `aipe.simulation-skills` to
`aipe.electrical-design`:

| Capability id | Used by | Provided by (0.3.0) |
| --- | --- | --- |
| `switching-circuit-simulation` | AIPE-Workflows DAB workflow | `aipe_electrical.topologies.dab.run.run_dab` (tool `ngspice`) |
| `averaged-control-analysis` | AIPE-Workflows DAB workflow | `aipe_electrical.topologies.dab.control_baseline`, `.plant` |
| `dab-switching-circuit-generation` | | `aipe_electrical.topologies.dab.netlist`, `.spec`, `.gating` |
| `waveform-analysis-engine` | | `aipe_electrical.waveforms`, `aipe_electrical.topologies.dab.waveform_analysis` |
| `solver-tool-qualification` | | `aipe_electrical.ngspice.locate.qualify_ngspice` |

Values inside the outputs that changed (keys, schema tags and units did not):

- `producer.id` in `run.json`, `waveforms.h5` metadata and the control and verification reports:
  `aipe.simulation-skills.dab` is now `aipe.electrical-design.dab`, `aipe.simulation-skills.control` is now
  `aipe.electrical-design.dab.control`; `producer.version` is this package's version.
- The second line of a generated netlist names the generator:
  `* Generated by aipe_electrical.topologies.dab.netlist (AIPE-Electrical-Design). Units: SI.` Every other
  line is byte-identical for the same specification, but `netlist_sha256` differs from values recorded with
  0.2.1 (Level 2 Workflows specification: `e04c677d...` became `d3d6687e...`). `spec_sha256` is unchanged.
- `sim.initial_series_current` written by `--analytic-start` is computed by the analytical model; the value
  is the same (14.285714285714288 A at the 10 kW point).

### Mapping for consumers of `aipe_electrical` 0.2.0

| 0.2.0 | 0.3.0 |
| --- | --- |
| `aipe_electrical.converters.dab_sps` | `aipe_electrical.topologies.dab.sps` |
| `aipe_electrical.optimisation.dab_sps_sweep` | `aipe_electrical.topologies.dab.sweep` |
| `aipe_electrical.analysis.waveforms` | `aipe_electrical.waveforms.piecewise` |

Functions, signatures, results and JSON keys of these modules are unchanged; no alias is kept under the old
paths. `aipe_electrical.interfaces.json_io`, `aipe_electrical.analysis.dcdc`, `analysis.losses`,
`optimisation.pareto` and the `aipe-electrical dab-sps | dcdc | buck-losses` commands are where they were.
The package `aipe_electrical.converters` no longer exists.

### Added

- `aipe_electrical.topologies.dab`: the topology unit. Analytical model (`sps`, `sweep`), switching circuit
  for ngspice (`spec`, `gating`, `netlist`, `run`, `waveform_analysis`), control (`modulator`, `plant`,
  `control_baseline`) and `crosscheck`.
- `topologies.dab.crosscheck.crosscheck_operating_point` and `aipe-electrical dab-sim crosscheck`: one
  operating point, analytical against simulated, quantity by quantity (port powers and DC currents, series
  and secondary current RMS and peak, both switching currents, phase shift) with difference, stated tolerance
  and pass flag; report schema `aipe-dab-sps-crosscheck/0.1`. The analytical model is evaluated with the
  specification's magnetising inductance; rows it affects also report the value without it.
  `--neglect-magnetising` (`include_magnetising=False`) compares against the model without, with the base
  tolerance plus the magnetising-current peak as a stated bound on those rows.
- Optional magnetising inductance in the analytical model: `SpsOperatingPoint(..., l_magnetising=L_m)`,
  JSON key `l_magnetising_H`, flag `--l-magnetising` on `dab-sps analyse` and `dab-sps waveform`. It is
  placed across the transformer primary on the transformer side of the series inductance (where the netlist
  has it) and changes only the secondary-side currents: `secondary_current_rms`, `secondary_current_peak`,
  `secondary_switching_current` and the secondary ZVS current-direction flag; new functions
  `magnetising_current_at`, `magnetising_current_peak`, `secondary_current_breakpoints`,
  `secondary_current_rms`, `secondary_current_peak`. Without it every result and report is byte-identical
  to 0.2.0 (`docs/models.md` §1.7).
- `tests/test_dab_crosscheck.py` (10 tests) for the 10 kW point. Measured with ngspice 42: every quantity
  within 0.21 % of the analytical model with L_m (port powers 0.03 %, series-inductor RMS 0.003 %, secondary
  RMS 0.013 %, secondary peak 0.18 %, secondary switching current 0.15 %). Without L_m in the analytical
  model the simulated secondary peak and switching currents are 14 % (4 A) and the secondary RMS 2.1 %
  above it. Full table in `docs/validation.md`.
- The cross-check point uses the values of the circuit specification (L_m = 1 mH, no leakage split), not
  the values of the designed transformer: the field simulation recorded by AIPE-Workflows v0.3.0 gives
  5.18 mH magnetising and 1.48 uH leakage inductance, and feeding those back is the Workflows `reconcile`
  step. The 14 % is therefore a property of the assumed 1 mH, not of the design.
- Generic packages `aipe_electrical.ngspice`, `aipe_electrical.waveforms` (`dataset`, `metrics`,
  `steady_state`, `plots` next to the existing exact `piecewise` metrics) and `aipe_electrical.control`.
- Optional extras `sim` (numpy, h5py, PyYAML) and `plot` (matplotlib). The analytical models, the netlist
  generator and the analytical commands still need the standard library only; a simulation command without
  the extra says which one to install.
- `sps.series_current_breakpoints(v1, v2_primary_referred, f_sw, l_series_total, phi_rad)`: the waveform
  construction as a function of raw quantities, valid also for a discharged port 2.
- CI: a `core` job (no optional dependency installed, analytical tests, lint) and a `full` job (Python 3.10
  to 3.13, ngspice from the Ubuntu package, all tests, failure if any test is skipped, the cross-check table
  in the job summary, the Level 2 run, run artefacts uploaded).
- `.github/workflows/release.yml`: after `Tests` succeeds on `main`, creates the tag `v<version>` and a GitHub
  Release from this changelog's section when the tag does not exist yet.
- Documents `docs/dab-simulation-models.md`, `docs/dab-control.md`, `docs/waveform-dataset.md`,
  `docs/validation.md`.

### Changed

- The control plant no longer carries its own derivation of the series current: `plant.series_current_*`
  call the analytical model. The test that compared the two used to be skipped unless a sibling checkout was
  present; it now always runs.
- Python 3.13 is tested. `pytest` without the `sim` extra does not collect the simulation and control test
  modules (`tests/conftest.py`).
- Simulation commands report a rejected specification as `error: ...` with exit status 1 instead of a traceback.
- Tests no longer default `AIPE_TOOLS_DIR` to a path of the original development machine.

### Removed

- `aipe_electrical.converters` and the module paths listed in the 0.2.0 mapping above.

### Limits that remain

One topology and one modulation scheme. The analytical model has no dead time, no loss and no charge-based
ZVS check, and it has a magnetising current only when given `l_magnetising` (never in the design sweep); the simulation has dead time, output capacitance and loss only in the
behavioural Level 2 model, without manufacturer device models; the control baseline is a host-side model with
no firmware behind it. See `README.md` and `docs/models.md` §1.5.

## 0.2.0 — 2026-11-27

First tagged release (`v0.2.0`), made from `AIPE-Labs/AIPE-Electrical-Design`. The refactor below
was merged on 2026-10-21; the items in *Release preparation* were added before tagging. No model
equation or existing output key changed in the release preparation.

### Release preparation (2026-11-27)

- Repository moved to the `AIPE-Labs` organisation; links in `pyproject.toml`, `aipe.yaml` and the
  docs updated.
- `AGENTS.md`: entry point for agents (commands, input keys, output shapes, exit status).
- `aipe-electrical dab-sps sweep` and `json_io.sps_sweep`: the design-space sweep, declared as a
  capability in `aipe.yaml`, was reachable from Python only.
- CLI: a phase-shift flag (`--power`, `--phi-deg`, `--phi-rad`) now replaces the phase-shift key of
  the `--input` file instead of failing with "give exactly one of".
- Reviewed against an independent numerical integration of the inductor voltage (200 random
  operating points, both power-flow directions): RMS current within 0.05 % and power within 0.01 %
  of P_max, limited by the step size of the check. The check is not part of the test suite.

### After the release

- Documentation only: the statements that the legacy PEA application is archived at a tag `legacy-pea-v0.1` were
  removed. That tag was never created; the legacy code is the commit `e19baaf` in the history.
- History rewritten on 2026-11-28 to remove third-party material that the legacy application had carried (text
  extracted from a textbook, vendor SPICE model files, and knowledge-base entries derived from the textbook). No file
  of the current tree changed, but every commit hash did: the legacy revision formerly cited as `614ecd5` is now
  `e19baaf`, and `v0.2.0` was re-published on the rewritten history.

### Refactor (merged 2026-10-21)

Refactor of the repository (formerly *AIPE-Design-Agent*, distribution `pea` 0.1.0) into the
installable package `aipe_electrical` (distribution `aipe-electrical`).

**Why 0.2.0 and not a patch:** the import package, the distribution name, the public API
(dataclass fields, keyword-only functions, output keys) and the dependency set all changed, and
the legacy `pea` application is no longer shipped. The version stays below 1.0 because the models
are idealised analytical references without measured validation (status: Alpha).

**Archive:** the complete pre-refactor repository (upstream `main` = `e19baaf`) is
not tagged; it stays in the Git history. Everything listed under *Removed* can be read from that commit.

### Added

- `aipe_electrical.converters.dab_sps`: lossless SPS dual-active-bridge model migrated from
  `pea.converters.dab_sps` with explicit semantics — `SpsOperatingPoint(v1, v2, turns_ratio_np_ns,
  f_sw, l_series_total, phi_rad)`, `from_degrees`, `with_phase_shift`, `turns_ratio_ns_np`,
  `power_flow_direction`, `matched_turns_ratio_np_ns`, `total_series_inductance_primary`
  (external + leakage, secondary parts scaled by `(N_p/N_s)^2`), keyword-only `max_power`,
  `phase_shift_for_power`, `series_inductance_for_power`, `design_for_power` (replaces
  `pea.tools.calculator.dab_design`), `SwitchingCurrents` and `ZvsCurrentDirectionLimits`
  dataclasses with an evidence label, `phase_shift_limits`.
- `aipe_electrical.analysis.waveforms` (exact piecewise-linear mean/RMS/peak, triangular ripple RMS),
  `analysis.dcdc` (CCM sizing: buck, boost, inverting buck-boost, SEPIC, Cuk; SI units, dataclasses),
  `analysis.losses` (first-order hard-switched buck losses).
- `aipe_electrical.optimisation.pareto` (generic non-dominated filter and min-max weighted ranking)
  and `optimisation.dab_sps_sweep` (lossless SPS design-space sweep with named objectives).
- `aipe_electrical.interfaces.json_io` and the `aipe-electrical` CLI (`dab-sps analyse|design|waveform`,
  `dcdc <topology>`, `buck-losses`); `examples/dab-10kw-sps.json`.
- `pyproject.toml` (src layout, no runtime dependencies, `dev` extra), GitHub Actions matrix
  (Python 3.10/3.11/3.12, `pip install -e .[dev]`, ruff, pytest, CLI smoke), `docs/models.md`,
  `docs/migration.md`, `aipe.yaml` with id `aipe.electrical-design`.

### Changed (semantics)

- Turns ratio is always named by direction: `turns_ratio_np_ns` (`N_p/N_s`) with `turns_ratio_ns_np`
  derived; the legacy `dab_design` output `turns_ratio_n` (which was `N_s/N_p`) is gone.
- The sized DAB inductance is reported as `series_inductance_total_H` / `series_inductance_total_uH`
  (total primary-referred series inductance); the legacy key `leakage_inductance_uH` was a misnomer and
  has no alias because no consumer remains.
- Phase shift: `phi_rad` fields, `phi_deg` helpers; `|phi| <= pi/2` enforced everywhere; reverse power
  flow (`phi < 0`, `p < 0`) supported by the inverse functions.
- ZVS: `analyse()["zvs_current_direction_conditions"]` with `evidence` text; the legacy
  `ZVS_status: "Achievable"` and `zvs_current_conditions` keys are retired.
- `analyse()` adds `model_version`, `inputs.turns_ratio_ns_np`, `inputs.phase_shift_deg`,
  `derived.power_flow_direction`, `derived.secondary_switching_current_primary_referred`; renames
  `inputs.series_inductance_primary_referred` to `inputs.series_inductance_total_primary_referred`.
- `switching_currents()` / `zvs_phase_shift_limits()` return dataclasses (`.to_dict()`), keys
  `*_zvs_current_direction_ok` and `*_min_abs_phi_rad`.
- CCM buck-boost ripple is defined relative to the inductor current `I_out/(1-D)` (the legacy code
  used the input current); all `analysis` functions take SI inputs and return unrounded values.

### Removed (last present in commit `e19baaf`)

LangChain agent (`pea/agent`, `pea/tools/langchain_tools.py`), knowledge/RAG (`pea/knowledge`,
`data/raw`, `scripts/extract_pdf.py`, `.env.example`), Streamlit `app.py` and `.streamlit/`,
static `index.html`, desktop shell (`pea/desktop.py`, `run_pea_desktop.bat`), component catalogue
(`pea/components`) and vendor SPICE JSON library (`data/spice_models_json`, `scripts/spice_to_json.py`),
magnetics tables (`pea/tools/magnetics_data.py`), calculators not migrated (`pea/tools/calculator.py`:
forward, flyback, LLC, cascade, inductor/transformer design, topology recommendation, `execute_tool`),
Pareto candidate optimiser (`pea/optimization.py`), CAD envelope (`pea/cad.py`), orchestration
prototype (`pea/orchestration`, `pea/registry`, `pea/state`, `pea/adapters`, `pea/review`,
`docs/ecosystem-orchestration.md`, `examples/ecosystem`, `tests/fixtures`), `pea/cli.py`,
`scripts/agent_smoke_test.py`, `requirements*.txt`, `TESTING.md`, the old `test.yml` workflow and
the legacy tests `test_calculator.py`, `test_optimizer.py`, `test_orchestration.py`.

### Moved to another repository

- `pea/thermal/` (thermal networks, electrothermal loop, cooling comparison, Stage A heat-sink screening,
  10 kW DAB thermal case) and `tests/test_thermal_*.py` now live in AIPE-Thermal-Design as the
  `aipe_thermal` package (distribution `aipe-thermal` 0.2.0); they were removed here once that package
  was published. The symbol-by-symbol mapping is in AIPE-Thermal-Design's documentation.

### Retained

- `LICENSE` (MIT, Fulong Li).

### Tests

119 tests for `aipe_electrical`, all passing locally on Python 3.13 (CI: 3.10, 3.11, 3.12). The 10 kW benchmark
(800 V -> 400 V, `N_p/N_s = 2`, 100 kHz, 35 uH) reproduces phi = 22.5 deg, P_max = 22 857 W,
I_rms = 13.6775 A, I_peak = 14.2857 A.

## 0.1.0

Legacy "PEA" Power Electronics AI Agent application (last revision: commit `e19baaf`; never tagged).
