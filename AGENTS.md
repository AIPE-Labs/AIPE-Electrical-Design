# Using `aipe-electrical` from an agent

This page is the entry point for AI agents and scripts. Everything below can be used without
reading the source: one command per calculation, JSON in, JSON out, standard library only.

```bash
pip install "git+https://github.com/AIPE-Labs/AIPE-Electrical-Design@v0.2.0"
aipe-electrical --version
```

## Contract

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

## Commands

| Command | Required keys (flag) | Optional keys | Result |
| --- | --- | --- | --- |
| `dab-sps analyse` | `v1_V` (`--v1`), `v2_V` (`--v2`), `turns_ratio_np_ns`, `f_sw_Hz` (`--f-sw`), `l_series_total_H` (`--l-series-total`), exactly one of `power_W` (`--power`), `phi_deg`, `phi_rad` | — | Operating-point report (below) |
| `dab-sps design` | `v1_V`, `v2_V`, `power_W`, `f_sw_Hz`, one of `phi_deg`, `phi_rad` | `turns_ratio_np_ns` (default V1/V2) | Flat report with `series_inductance_total_H` sized for the power, current stresses in `..._A` keys |
| `dab-sps waveform` | as `analyse` | `samples_per_period` (`--samples`, 400), `origin` (`rising_edge` or `centre`) | Arrays `time_s`, `v_ab_V`, `v_cd_referred_V`, `v_L_V`, `i_L_A` |
| `dab-sps sweep` | `v1_V`, `v2_V`, `power_W`, lists `f_sw_Hz`, `turns_ratio_np_ns`, `l_series_total_H` (comma-separated on the command line) | `require_zvs_current_direction`, `pareto_objectives` (`--pareto`; `i_rms_primary`, `i_peak_primary`, `abs_phase_shift`, `power_headroom`) | `points` (feasible combinations) and, if asked, `pareto_front`. Screening only: no loss, magnetic or thermal model |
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

`json_io` offers the same six calculations as the commands (`analyse_sps`, `design_sps`,
`sps_waveform`, `sps_sweep`, `dcdc_design`, `buck_losses`) and raises `ValueError` where the
command exits with status 1. The typed API is `aipe_electrical.converters.dab_sps`; its
derivations and conventions are in [docs/models.md](docs/models.md).

## Not provided

Losses, dead time, magnetising current, charge-based ZVS, modulation schemes other than single
phase shift, and Core engineering-state documents (AIPE-Workflows maps these reports into them).
