# Using `aipe-electrical` from an agent

This page is the entry point for AI agents and scripts. Everything below can be used without
reading the source. There are two groups of commands:

- **Analytical commands** (`dab-sps`, `dcdc`, `buck-losses`): one command per calculation, JSON in,
  JSON out, standard library only. Their contract is the next section.
- **Simulation and control commands** (`ngspice`, `dab-sim`, `dab-control`): execute ngspice on the
  generated DAB switching circuit, compare it with the analytical model, design and simulate the
  control loops. They need the `sim` extra and have their own outputs and exit codes, described
  under [Simulation and control commands](#simulation-and-control-commands).
- **Component Stress commands** (`dab-sps stress`, `dab-sps stress-set`, `dab-sim stress`): the
  hand-over to component-level models in AIPE-Core's 0.2 format. They need the `core` extra and
  are described under [Component Stress](#component-stress).

```bash
python -m pip install "aipe-electrical[sim,core] @ git+https://github.com/AIPE-Labs/AIPE-Electrical-Design@v0.6.0"
aipe-electrical self-test      # exit 0 when the installation computes what the release computed
aipe-electrical --version
```

Without the extras (`pip install "git+https://github.com/AIPE-Labs/AIPE-Electrical-Design@v0.6.0"`) the
analytical commands and the self-test work on the standard library alone; add `plot` for figures.

`aipe-electrical self-test [--output F]` needs no file, no network and no ngspice. It recomputes the 10 kW
dual-active-bridge point and the 100 kW inverter point and compares them with stored values (relative
tolerance 1e-9); with the `core` extra it also passes both Component Stress documents through AIPE-Core's
validator. It prints a JSON report: `passed`, `checks[]` (each with `passed` and its `quantities`),
`environment` (`extras`, and `ngspice.found` for information only), `a_pass_shows`,
`a_pass_does_not_show`. Exit status 0 when every check passed, 1 otherwise. A pass does **not** show that
ngspice is installed or that a circuit simulation agrees with the models: use `ngspice doctor`,
`dab-sim crosscheck` and `inverter-sim crosscheck` for that.

## Contract of the analytical commands

- **Input**: flags, or `--input file.json` holding the keys below (flags override the file; a
  phase-shift flag replaces whichever phase-shift key the file holds). Keys a command does not use
  are ignored (so `_comment` is allowed, and a misspelt optional key silently falls back to its
  default: check spellings against the table). All values are SI; the unit is the key's suffix.
- **Output**: one JSON document on stdout, or in the file given by `--output`.
- **Exit status**: `0` success; `1` the model rejected the inputs (one line `error: ...` on
  stderr, nothing on stdout); `2` command-line usage error.
- **What the numbers are**: exact results of idealised lossless models. They are analytical
  references, not simulated or measured values, and every report repeats its `assumptions`.
  The `zvs_current_direction_conditions` are necessary conditions only, never a ZVS confirmation.
- **Signs**: `phi > 0` and `power > 0` mean power flows from port 1 (primary) to port 2.
  `turns_ratio_np_ns` is always N_p/N_s. `l_series_total_H` is the total series inductance
  referred to the primary (external inductor plus leakage), not the leakage alone.

## Analytical commands

| Command | Required keys (flag) | Optional keys | Result |
| --- | --- | --- | --- |
| `dab-sps analyse` | `v1_V` (`--v1`), `v2_V` (`--v2`), `turns_ratio_np_ns`, `f_sw_Hz` (`--f-sw`), `l_series_total_H` (`--l-series-total`), exactly one of `power_W` (`--power`), `phi_deg`, `phi_rad` | `l_magnetising_H` (`--l-magnetising`; default: magnetising current neglected) | Operating-point report (below) |
| `dab-sps design` | `v1_V`, `v2_V`, `power_W`, `f_sw_Hz`, one of `phi_deg`, `phi_rad` | `turns_ratio_np_ns` (default V1/V2), `l_magnetising_H` | Flat report with `series_inductance_total_H` sized for the power, current stresses in `..._A` keys |
| `dab-sps waveform` | as `analyse` | `l_magnetising_H`, `samples_per_period` (`--samples`, 400), `origin` (`rising_edge` or `centre`) | Arrays `time_s`, `v_ab_V`, `v_cd_referred_V`, `v_L_V`, `i_L_A`; with `l_magnetising_H` also `i_m_A`, `i_s_A` |
| `dab-sps sweep` | `v1_V`, `v2_V`, `power_W`, lists `f_sw_Hz`, `turns_ratio_np_ns`, `l_series_total_H` (comma-separated on the command line) | `l_magnetising_H` (one value for all points), `require_zvs_current_direction`, `pareto_objectives` (`--pareto`; `i_rms_primary`, `i_peak_primary`, `abs_phase_shift`, `power_headroom`) | `points` (feasible combinations) and, if asked, `pareto_front`. Screening only: no loss, magnetic or thermal model |
| `dcdc <buck\|boost\|buck-boost\|sepic\|cuk>` | `v_in_V`, `v_out_V`, `i_out_A`, `f_sw_Hz` | `ripple_current_fraction` (0.3), `ripple_voltage_fraction` (0.01), `coupling_ripple_fraction` (0.05) | `duty`, `inductors[]`, `capacitors[]` in SI |
| `buck-losses` | `v_in_V`, `v_out_V`, `i_out_A`, `f_sw_Hz`, `r_ds_on_high_ohm`, `r_dcr_ohm`, `t_rise_s`, `t_fall_s`, one of `r_ds_on_low_ohm`, `v_f_diode_V` | `ripple_current_pp_A` (0) | Loss breakdown in W and `efficiency` (0..1) |

`aipe-electrical <command> --help` lists the same flags.

## `dab-sps analyse` report

```
model, model_version, phase_shift_source
inputs.{v1, v2, turns_ratio_np_ns, turns_ratio_ns_np, switching_frequency,
        series_inductance_total_primary_referred, phase_shift, phase_shift_deg}
derived.{v2_primary_referred, voltage_ratio_d, period, phase_shift_time, power,
         power_from_waveform_integral, max_power_sps, dc_current_port1, dc_current_port2,
         series_current_rms_primary, series_current_peak_primary, secondary_current_rms,
         secondary_current_peak, primary_switching_current, secondary_switching_current,
         secondary_switching_current_primary_referred}      each {"value": number, "unit": "..."}
derived.power_flow_direction     "port1_to_port2" | "port2_to_port1" | "none"
zvs_current_direction_conditions.{primary, secondary, evidence, limits}
assumptions[]                    strings
waveform_breakpoints_rising_edge_origin[]   {"t": s, "i_L": A}
```

`model_version` is the package version that produced the report; record it with the result.

`l_magnetising_H` (optional, primary referred) places a magnetising inductance across the
transformer primary, on the transformer side of the series inductance. Power, phase shift and
every series-inductor quantity stay as they are; `secondary_current_rms`, `secondary_current_peak`,
`secondary_switching_current`, its primary-referred value and the secondary ZVS flag then include
the magnetising current, and the report gains `inputs.magnetising_inductance_primary_referred`
and `derived.magnetising_current_peak_primary`. Without the key the report is exactly that of
v0.2.0. `dab-sps design` and `dab-sps sweep` take the same key (since v0.4.0): it changes their
secondary currents and the secondary ZVS current-direction flag, and adds `l_magnetising_H` to
the design result and to every sweep point; without it their output is unchanged.

## Worked example (the AIPE 10 kW DAB)

```bash
aipe-electrical dab-sps analyse --input examples/dab-10kw-sps.json
```

800 V to 400 V, N_p/N_s = 2, 100 kHz, 35 uH: phase shift 22.5 deg, P_max 22 857 W,
I_rms 13.6775 A and I_peak 14.2857 A on the primary.

## From Python

```python
from aipe_electrical.interfaces import json_io
report = json_io.analyse_sps({"v1_V": 800, "v2_V": 400, "turns_ratio_np_ns": 2,
                              "f_sw_Hz": 100e3, "l_series_total_H": 35e-6, "power_W": 10e3})
```

`json_io` offers the same six calculations as the analytical commands (`analyse_sps`,
`design_sps`, `sps_waveform`, `sps_sweep`, `dcdc_design`, `buck_losses`) and raises `ValueError`
where the command exits with status 1. The typed API is `aipe_electrical.topologies.dab.sps`
(until v0.2.0: `aipe_electrical.converters.dab_sps`); its derivations and conventions are in
[docs/models.md](docs/models.md).

## Simulation and control commands

Need `pip install "aipe-electrical[sim]"` (numpy, h5py, PyYAML; `plot` adds matplotlib for
figures) and, where a solver runs, ngspice on `PATH` (or `AIPE_NGSPICE` / `AIPE_TOOLS_DIR`).
Without the extra they print `error: this command needs numpy; ...` and exit with status 1.
`--spec` takes a `DabCircuitSpec` as JSON or YAML (print the default with `dab-sim default-spec`);
without it the 10 kW Level 1 benchmark is used. A rejected specification or an unreadable file
gives `error: ...` on stderr and status 1.

| Command | Does | stdout | Exit status |
| --- | --- | --- | --- |
| `ngspice doctor` | locates ngspice and runs a numerical qualification (RC step) | JSON `{"ngspice": {...}}` | 0 qualified, 1 not found, 2 found but not qualified |
| `dab-sim default-spec` | prints the default specification | YAML | 0 |
| `dab-sim netlist [--spec F] [--out F]` | generates the ngspice netlist (no solver, no extra needed for JSON specs) | netlist text | 0 |
| `dab-sim run --out DIR [--spec F] [--analytic-start] [--cycles N]` | executes the circuit and writes the run directory | JSON brief: `run_dir`, `succeeded`, `valid`, `status`, `messages`, `spec_sha256`, `p_in_W`, `p_out_W`, `i_L_rms_A` | 0 valid periodic steady state, 1 solver failed, 2 solver completed but the result is not valid |
| `dab-sim analyse --run DIR` | recomputes `summary.json` of a stored run | JSON `valid`, `status`, `steady_state` | 0 valid, 2 not valid |
| `dab-sim crosscheck --out DIR [--spec F] [--cycles N] [--neglect-magnetising]` | runs the circuit and compares it with the analytical SPS model | Markdown table, then JSON `valid`, `status`, `all_within_tolerance`, `max_abs_relative_difference`, `report` | 0 valid and every quantity inside its tolerance, 1 solver failed, 2 otherwise |
| `dab-control design [--design F]` | designs the current and voltage loops | JSON `design_sha256`, `design`, `controllers` (coefficients, crossover, margins) | 0 both loops stable, 2 otherwise |
| `dab-control simulate --out DIR [--design F] [--scenario nominal\|fault\|input_sag] [--no-figure]` | closed-loop host simulation | JSON brief: loops, per-scenario `final_mode`, `trips`, `figure` | 0 |
| `dab-control verify --out DIR [--phi DEG ...]` | power law of the control plant against ngspice Level 1 runs | Markdown table, then JSON `all_valid`, `max_abs_rel_err_p2`, `report` | 0 all runs valid, 1 otherwise |

Run directory (`dab-sim run`, also `DIR/run` of `crosscheck`): `spec.json`, `metadata.json`,
`circuit.cir`, `circuit.log`, `circuit.raw`, `waveforms.h5` (format `aipe-waveform-dataset/0.1`,
[docs/waveform-dataset.md](docs/waveform-dataset.md)), `summary.json` (schema
`aipe-dab-waveform-summary/0.1`: `ports`, `series_path`, `bridges`, `transformer`, `switches`,
`zvs_overview`, `energy_balance`, `symmetry`, `steady_state`, `valid`, `status`) and `run.json`.
**Use a result only when `valid` is `true`.** `--analytic-start` starts the run on the periodic
orbit of the analytical model; without it the default 24 cycles are not enough and the run is
reported as `not_steady_state`.

`crosscheck.json` (schema `aipe-dab-sps-crosscheck/0.1`): `operating_point`, `simulation`
(status, solver version, hashes, the netlist's non-idealities) and `rows[]`, one per quantity:
`quantity`, `unit`, `analytical`, `simulated`, `difference`, `relative_difference`,
`tolerance_relative`, `within_tolerance`, `note`, and for the secondary-side currents
`analytical_without_magnetising_current`. The analytical column uses the specification's
magnetising inductance (`analytical_magnetising_inductance_H`) unless `--neglect-magnetising` is
given. The same table is in `crosscheck.md`.

From Python the same functions are `aipe_electrical.topologies.dab.run.run_dab`,
`...dab.crosscheck.crosscheck_operating_point`, `...dab.control_baseline.design_controllers` and
`run_baseline`; they return the dictionaries the commands print.

Simulation time conventions differ from the analytical default: the simulated time origin is the
centre of the primary positive half-cycle (`origin="centre"` in the analytical functions).

## Component Stress

Need `pip install "aipe-electrical[core]"` (aipe-core 0.2.x from PyPI; `dab-sim stress` also needs `sim`).
The output is an AIPE-Core 0.2 document, validated with Core's checker before it is written and
serialised by Core (`--output`/`--out` to a file, otherwise stdout). Exit status: `0` written;
`1` with `error: ...` on stderr when the inputs are rejected, the run is not a valid steady
state, the document does not conform, or the extra is missing. Format and field meanings:
AIPE-Core `docs/component-stress.md`; what this producer puts into them:
[docs/component-stress.md](docs/component-stress.md).

| Command | Input | Output |
| --- | --- | --- |
| `dab-sps stress` | the keys and flags of `dab-sps analyse`, including `l_magnetising_H` | one `component-stress` document from the analytical model: `provenance.method` `analytical`, every switching event marked `commutation_basis: current_direction` |
| `dab-sps stress-set` | the rated point, same keys | a `component-stress-set`: `member.rated` (role `rated`), `member.half-load` and `member.fifth-load` (`partial_load`), `member.reverse-rated` (`other`); with `--output set.json` each member is a file next to it (`rated.json`, ...), on stdout the members are embedded |
| `dab-sim stress --run DIR [--out F] [--cycles N] [--linear-tolerance X]` | a run directory of `dab-sim run` whose summary is `valid` | one document reduced from the waveforms: `provenance.method` `simulated`, the dataset as an artifact; `commutation_basis` is `voltage_waveform` for a netlist with dead time, `current_direction` otherwise |

Slots in every document: `switch.s1` ... `switch.s8`, `magnetic.series-inductor`,
`magnetic.transformer` (windings `winding.primary`, `winding.secondary`), `capacitor.port1`,
`capacitor.port2`; time zero is the rising edge of the primary bridge voltage. A
`current_direction` label is a necessary condition for soft switching, not a guarantee.

`dab-sim crosscheck` also writes `stress-analytical.json`, `stress-simulated.json` and
`stress-comparison.md` and adds `component_stress` (`available`, `all_within_tolerance`,
`max_abs_relative_difference`, `rows`) to `crosscheck.json`; a row outside its tolerance makes the
command exit with 2. Without the `core` extra the comparison is reported as not available.

From Python: `aipe_electrical.topologies.dab.stress.analytical_stress(op)`,
`analytical_stress_set(rated)`, `simulated_stress(run_dir)` return `aipe_core` objects;
`aipe_electrical.stress.write_stress(obj, path)` validates and writes,
`compare_stress(a, b)` compares two documents on the quantities a consumer reads.

## Three-phase two-level inverter (since v0.5.0)

Model, conventions and limits: [docs/three-phase-inverter.md](docs/three-phase-inverter.md). Input keys
(flags in brackets), all SI: `v_dc_V` (`--v-dc`), `v_ll_rms_V` (`--v-ll-rms`), `f_out_Hz` (`--f-out`),
`pulses` (`--pulses`, integer switching periods per fundamental period), `power_W` (`--power`, delivered to
the three-phase source; negative: rectifier operation), `l_phase_H` (`--l-phase`) and exactly one of
`power_factor` (`--power-factor`, lagging; JSON key `leading: true` for leading) or
`displacement_angle_deg` (`--displacement-angle-deg`, positive: the current lags the source voltage).
Example input: `examples/inverter-100kw-spwm.json`. Flags override the keys of `--input`.

| Command | Needs | Output | Exit status |
| --- | --- | --- | --- |
| `inverter-spwm analyse` | nothing | JSON report: `inputs`, `fundamental` (modulation index, phase current, bridge voltage angle), `switched_model` (phase current RMS, peak, ripple and THD; `high_side_switch` and `low_side_switch` with `current_avg`, `current_rms` and their `forward_*` and `reverse_*` parts; `dc_link_capacitor_current_rms`; `six_positions_one_symmetry_class`), `closed_forms`, `assumptions` | 0; 1 with `error: ...` when the input is rejected or the modulation index exceeds 1 |
| `inverter-spwm stress` | `core` | one AIPE-Core `component-stress` document from the switched model | 0 / 1 |
| `inverter-spwm stress-set` | `core` | a `component-stress-set`: `member.rated`, `member.half-load`, `member.fifth-load` | 0 / 1 |
| `inverter-sim default-spec [--point 100kw\|10kw]` | `sim` | the `InverterCircuitSpec` of a reference point (YAML) | 0 |
| `inverter-sim netlist [--spec F \| --point P] [--out F]` | `sim` | the ngspice netlist | 0 |
| `inverter-sim run --out DIR [--spec F \| --point P]` | `sim`, ngspice | JSON brief: `run_dir`, `succeeded`, `valid`, `status`, `messages`, `spec_sha256`, `solver_s`, `p_dc_W`, `p_ac_W`, `i_phase_rms_A` | 0 valid periodic steady state, 1 solver failed, 2 completed but not valid |
| `inverter-sim stress --run DIR [--out F] [--linear-tolerance X]` | `sim`, `core` | one document reduced from a valid run | 0 / 1 |
| `inverter-sim crosscheck --out DIR [--spec F \| --point P]` | `sim`, ngspice (`core` for the Component Stress part) | Markdown table, then JSON `valid`, `status`, `all_within_tolerance`, `max_abs_relative_difference`, `component_stress`, `timing`, `report` | 0 valid and everything inside its tolerance, 1 solver failed, 2 otherwise |
| `inverter-control design [--spec F \| --point P] [--r-phase R] [--crossover-hz F]` | `sim` | JSON: `kp_V_per_A`, `ki_V_per_As`, `margins`, `step_response`, `assumptions` | 0 stable, 2 otherwise |

The run directory has the same files as a DAB run; `summary.json` has schema
`aipe-inverter-waveform-summary/0.1` (`dc_link`, `ac_side`, `phases`, `switches`, `steady_state`, `valid`,
`status`). `crosscheck.json` has schema `aipe-inverter-spwm-crosscheck/0.1` with the same row fields as the
DAB cross-check plus `closed_form` on the rows that have one, `timing` (seconds) and `sensitivity_note`.
Component Stress slots: `switch.a-high` ... `switch.c-low`, `magnetic.phase-inductor-a` ... `-c`,
`capacitor.dc-link`. A whole cross-check takes about 5 s.

From Python: `aipe_electrical.topologies.three_phase_inverter.spwm` (`SpwmOperatingPoint`, `solve`,
`analyse`), `.stress`, `.run.run_inverter`, `.crosscheck.crosscheck_operating_point`,
`.control.design_dq_current_loop`.

## Not provided

- DAB modulation schemes other than single phase shift; inverter modulation other than sine-triangle PWM
  (no space-vector PWM, no dead time, no LCL filter, no closed-loop switching simulation); other topologies.
- In the analytical model: losses, dead time, charge-based ZVS; the magnetising current only when
  `l_magnetising_H` is given. The Level 2
  simulation has dead time, output capacitance and losses, with behavioural (not manufacturer)
  device models.
- Manufacturer SPICE models, comparison with another simulator, measurements, firmware.
- Core engineering-state documents (AIPE-Workflows maps these reports into them); Component Stress
  for transients, and voltage corners or weights in the stress set (the specification here states
  fixed port voltages and no mission profile).
