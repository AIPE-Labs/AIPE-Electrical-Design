# Contributing to AIPE Electrical Design

**Last updated:** 2026-12-01

## Development setup

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate      macOS/Linux: source .venv/bin/activate
pip install -e ".[dev,sim,plot,core]"
sudo apt-get install ngspice          # or set AIPE_NGSPICE / AIPE_TOOLS_DIR to an existing installation
python -m pytest
python -m ruff check src tests
```

Python 3.10 or newer. The analytical models have no runtime dependencies; `pip install -e ".[dev]"` is enough
to work on them (the simulation, control and Component Stress tests are then not collected). Tests marked `solver` execute
ngspice and are skipped locally when it is absent; CI fails if any test is skipped.

## Layout

| Area | Files |
| --- | --- |
| DAB topology unit | `src/aipe_electrical/topologies/dab/` |
| - analytical SPS model, design sweep | `sps.py`, `sweep.py`; `tests/test_dab_sps.py`, `tests/test_dab_sps_sweep.py` |
| - switching circuit for ngspice | `spec.py`, `gating.py`, `netlist.py`, `run.py`, `waveform_analysis.py`; `tests/test_dab_spec_netlist.py`, `tests/test_gating.py`, `tests/test_dab_ngspice.py`, `tests/test_dab_level2_ngspice.py` |
| - control | `modulator.py`, `plant.py`, `control_baseline.py`; `tests/test_control_*.py` |
| - analytical against simulated | `crosscheck.py`; `tests/test_dab_crosscheck.py`, `tests/test_control_ngspice.py` |
| - Component Stress (AIPE-Core 0.2) | `stress.py`; `tests/test_dab_stress.py`, `tests/test_dab_stress_ngspice.py` (Core's fixtures come from the pinned aipe-core: `aipe_core.example_path`) |
| Three-phase inverter topology unit | `src/aipe_electrical/topologies/three_phase_inverter/` |
| - switched analytical model, closed forms | `spwm.py`; `tests/test_inverter_spwm.py` |
| - switching circuit, control baseline | `spec.py`, `netlist.py`, `run.py`, `control.py`; `tests/test_inverter_circuit.py` |
| - cross-check, Component Stress | `crosscheck.py`, `stress.py`; `tests/test_inverter_stress.py`, `tests/test_inverter_ngspice.py` |
| Component Stress helpers shared by topologies | `src/aipe_electrical/stress.py`, `src/aipe_electrical/stress_reduction.py`; `tests/test_stress_generic.py`, `tests/test_stress_reduction.py` |
| Netlist fragments, experiment runner, cross-check rows shared by topologies | `src/aipe_electrical/netlists.py`, `src/aipe_electrical/ngspice/experiment.py`, `src/aipe_electrical/crosschecks.py`; `tests/test_shared_parts.py` |
| ngspice location, runner, raw files | `src/aipe_electrical/ngspice/`, `tests/test_rawfile.py` |
| Waveform metrics, dataset, steady state | `src/aipe_electrical/waveforms/`, `tests/test_piecewise.py`, `tests/test_metrics.py`, `tests/test_dataset.py`, `tests/test_steady_state.py` |
| Generic controllers | `src/aipe_electrical/control/`, `tests/test_control_controllers.py` |
| CCM sizing, first-order losses, Pareto helpers | `src/aipe_electrical/analysis/`, `src/aipe_electrical/optimisation/`, `tests/test_dcdc.py`, `tests/test_losses.py`, `tests/test_pareto.py` |
| JSON interface and CLI | `src/aipe_electrical/interfaces/`, `tests/test_json_io.py`, `tests/test_cli.py`, `tests/test_sim_cli.py`, `examples/`, `AGENTS.md` (keep in step with the CLI) |
| Derivations, models, validation record | `docs/` |

## Adding a topology

A topology is one sub-package of `src/aipe_electrical/topologies/` (see its `__init__.py` for the parts):
the analytical model of each modulation scheme (standard library only), the circuit specification and netlist
generator, the control plant, a `crosscheck` with a solver-marked test that compares analytical and
simulated values at stated tolerances and prints the differences, and a `stress` module that produces
AIPE-Core Component Stress from both (built from Core's typed objects, with `aipe_electrical.stress`).

What a unit takes from the shared parts, so that it does not write them again:

| Need | Use |
| --- | --- |
| switch position, model cards, solver options, PWL sources in a netlist | `aipe_electrical.netlists` |
| run ngspice, store netlist, log, dataset, summary and `run.json` | `aipe_electrical.ngspice.experiment.execute` |
| metrics, steady-state detection, HDF5 dataset | `aipe_electrical.waveforms` |
| analytical pieces to Component Stress, stress sets, writing, comparing | `aipe_electrical.stress` |
| solver samples to Component Stress (window, switch position, flux linkage) | `aipe_electrical.stress_reduction` |
| cross-check rows, table, Component Stress comparison | `aipe_electrical.crosschecks` |
| PI, 2P2Z, z-domain transfer functions and margins | `aipe_electrical.control` |

Put nothing topology-specific into them, and do not import one topology unit from another: if two units
need the same thing, it moves to a shared module with a test of its own. The unit's commands go into
`aipe_electrical.interfaces` (`cli.py` for what needs only the standard library, `sim_cli.py` for the rest),
its test modules into the lists of `tests/conftest.py` by the extras they need. Netlists use ideal or
self-written elements only: no vendor model files, no third-party text in this repository.

## Rules for changes

- SI units everywhere; a unit suffix in a name (`..._uH`, `..._Hz`) is reserved for JSON keys and CLI output.
- Name direction-dependent quantities explicitly (`turns_ratio_np_ns`, `l_series_total`, `phi_rad`).
- Every formula needs a derivation or a reference in `docs/models.md` and a test with hand-derived
  expected values; the 10 kW benchmark in `tests/test_dab_sps.py` must keep reproducing exactly.
- A tolerance in a cross-check is stated with its reason; a difference the models are known to have is
  reported and bounded, not hidden by a wide tolerance.
- Do not label a necessary condition as a confirmation (ZVS, saturation, thermal limits); state the
  model assumptions in the returned `assumptions`.
- No new runtime dependencies without discussion; optional features go in extras. Modules that the
  analytical commands import must stay standard library only (CI checks this).
- Update `CHANGELOG.md` and, when user-facing behaviour changes, `README.md` in the same pull request.

## Pull requests

Keep changes focused, match the existing style (ruff configuration in `pyproject.toml`), and run the
full test suite on at least one supported Python version. CI (`Tests`) runs ruff and the analytical tests
without optional dependencies, then all tests with ngspice on Python 3.10 to 3.13. By contributing you agree
that your contributions are licensed under the MIT licence of this repository.

## Releases

Nobody tags by hand. To release, a pull request sets `__version__` in `src/aipe_electrical/__init__.py` and
adds a `## <version> — <date>` section to `CHANGELOG.md`. When it is merged and `Tests` has succeeded on
`main`, the `Release` workflow creates the tag `v<version>` at that commit and a GitHub Release with that
section as notes. It does nothing if the tag exists or the changelog has no section for the version.
