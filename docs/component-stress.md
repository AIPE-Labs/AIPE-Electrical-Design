# Component Stress output (AIPE-Core 0.2 contract)

A Component Stress document is what a circuit-level model hands to component-level models (device loss,
magnetics, capacitors, thermal) for one operating point: for every switch position the conduction intervals
and the time-ordered switching events, for every magnetic component the winding currents and the flux-linkage
excitation, for every capacitor the current. The contract, its schema and the typed objects are AIPE-Core's
([component-stress.md](https://github.com/AIPE-Labs/AIPE-Core/blob/v0.2.2/docs/component-stress.md)); this
repository produces the documents. It builds Core's typed objects and writes them with Core's writer; no
document dictionary is assembled here.

Needs the `core` extra: `pip install "aipe-electrical[core]"` (aipe-core 0.2.x from PyPI, at least 0.2.2, with its checker). The analytical
producer needs nothing else; the reduction of a simulation also needs `sim`.

## Three producers for the dual active bridge

| | Function (`aipe_electrical.topologies.dab.stress`) | Command | Method, fidelity |
| --- | --- | --- | --- |
| Analytical model | `analytical_stress(op)` | `aipe-electrical dab-sps stress` | `analytical`, `ideal_switching` |
| Design points | `analytical_stress_set(rated)` | `aipe-electrical dab-sps stress-set` | a Component Stress Set of the above |
| Executed run | `simulated_stress(run_dir)` | `aipe-electrical dab-sim stress --run DIR` | `simulated`; `ideal_switching` for Level 1, `detailed_switching` for Level 2 |

All three declare the same eleven slots, so a consumer reads them the same way and they can be compared:
`switch.s1` … `switch.s8` (S1–S4 primary legs A and B, S5–S8 secondary legs C and D),
`magnetic.series-inductor` (winding `winding.series-inductor`), `magnetic.transformer` (`winding.primary`,
`winding.secondary`, relative turns 1 and N_s/N_p), `capacitor.port1`, `capacitor.port2`. Time zero is the
rising edge of v_ab (S1 and S4 turn on), which is the analytical model's `rising_edge` origin; the simulated
datasets, whose origin is a quarter period later, are shifted.

### From the analytical model

- Two switch classes, `class.primary-bridge-switch` and `class.secondary-bridge-switch`; the members that
  conduct in the other half period have `time_shift` T/2. The class record is that of S1 (gate on 0 … T/2,
  carries i_L) and of S5 (gate on t_φ … t_φ + T/2, carries −i_s).
- Intervals and waveforms are the exact linear pieces of the model. With `l_magnetising` the secondary
  positions, the secondary winding and the port-2 capacitor carry n·(i_L − i_m) ([models.md](models.md) §1.7);
  without it, n·i_L.
- Events are the two gate edges of each position with the model's current at that instant. Soft or hard is
  the current-direction condition: turning on into reverse current is soft, turning off forward current is
  hard, turning off while reverse conducting is followed by a reverse-recovery event. Every record says
  `commutation_basis: "current_direction"`. **That is a necessary condition, not a ZVS guarantee**; a consumer
  that needs one must not accept it. Dead time and output capacitance are not in this model.
- Stiff DC ports: each port capacitor carries the whole alternating part of its bridge current. The
  transformer flux linkage is the integral of the primary winding voltage, which is the referred port-2
  voltage because all series inductance is outside the transformer.
- Core's output power is not negative. For reverse power flow the operating point names port 2 as the input
  (`input_voltage` = V2, `output_voltage` = V1) and says so in its description; the slots do not change.

For the 10 kW point without magnetising inductance the document equals the fixture AIPE-Core generates with
its own generator (`examples/dab-10kw/component-stress.json`, and the half-load one): same slots, classes,
shifts, every interval, event, breakpoint and label, numbers to nine significant digits. Only texts differ
(ids, descriptions, provenance). `tests/test_dab_stress.py` checks this against copies of the two files.

### The set of design points

`analytical_stress_set(rated)` derives the points the design is judged over from its rated point:

| Member | Role | Point |
| --- | --- | --- |
| `member.rated` | `rated` | rated power, port 1 to port 2 |
| `member.half-load` | `partial_load` | 50 % |
| `member.fifth-load` | `partial_load` | 20 % |
| `member.reverse-rated` | `other` | rated power, port 2 to port 1 (the design is bidirectional) |

There is no voltage corner because the specification this repository holds states fixed port voltages
(800 V, 400 V); and there are no weights because it has no mission profile, so every member is for sizing.
Pass your own `points` (each with `op`, `role`, optionally `weight`) and a `weight_basis` to change either.
On the command line, `--output set.json` writes one file per member next to the set; without it the set is
printed with the members embedded.

### From an executed run

`simulated_stress(run_dir)` reduces the waveform dataset of a run written by `dab-sim run`. It refuses a run
whose summary is not a valid periodic steady state.

- Timeline: whole switching periods from the end of the steady-state window, by default the last one
  (`cycles=None` or `--cycles N` takes more; the document is about 0.35 MB per period for Level 1 and 0.7 MB for Level 2 at T/400).
- One class per switch position, no time shift: nothing is assumed symmetric.
- Conduction: one interval per pair of consecutive solver samples in which the current exceeds 0.1 % of the
  largest switch current, with the gate state of that interval (`gate: off` marks dead-time conduction).
  The current is that of the whole position: channel, anti-parallel diode, output-capacitance and snubber
  branches.
- Events at the gate edges. The current is the leg current at the edge, i_this − i_complement: it is
  continuous through the commutation, so no sampling offset has to be chosen. A reverse-recovery event is
  written where that current is still reverse for the position when the complementary switch turns on.
- Soft or hard: a model with dead time (Level 2) is read from the drain-source voltage just before the gate
  edge (soft below 5 % of the blocking voltage; `commutation_basis: "voltage_waveform"`). A model without
  dead time (Level 1) has no commutation interval to look at, so the current direction decides, as in the
  analytical model, and the record says `current_direction`.
- `blocking_voltage` is the largest drain-source voltage in the window, so it contains the overshoot the
  netlist models.
- Magnetics: winding currents from `i_L` and `i_s`; flux linkage as the running integral of `v_L` and `v_tp`
  with the mean removed; DC bias from the mean of `i_L` and `i_m`.
- Capacitors: the bank at each port (bulk and local decoupling together) carries the bridge DC-side current
  minus what the source or the load carries. The bridge currents are the dataset channels `i_bridge1` and
  `i_bridge2` (new in 0.4.0, the sums of the two high-side switch currents). A stiff voltage-source port has
  no capacitor in the netlist; its record is the alternating part of the bridge current, the same
  assumption as in the analytical document. `voltage.ripple_peak_to_peak` and the slot's `capacitance` are
  given only where the netlist has capacitors.
- Provenance lists the solver version, the netlist hash, the non-idealities of the netlist and the dataset
  as an artifact with its SHA-256.

## Comparing two documents

`aipe_electrical.stress.stress_scalars(stress)` returns what a consumer takes from a document, computed with
Core's own methods and per slot (class stress shifted to the slot): switch RMS, average and peak currents,
blocking voltage, and per kind of event its rate, mean current, mean voltage, the mean magnitude of the
current at its hard events (since v0.5.0: over a sine the signed mean is near zero and says little) and
commutation labels; winding
RMS currents, flux-linkage swing and DC bias; capacitor RMS current and DC voltage.
`compare_stress(reference, other)` compares two documents of the same design on these, slot by slot, with the
tolerances of the cross-check (RMS, averages and voltages 1 %, peaks 2 %, event currents 3 %); event counts
and soft/hard labels must be equal. `aipe-electrical dab-sim crosscheck` runs it for the analytical and the
simulated document of the same point, writes both documents and the table, and fails if a row is outside its
tolerance. The measured differences are in [validation.md](validation.md).

## The three-phase inverter

`aipe_electrical.topologies.three_phase_inverter.stress` has the same three producers
(`analytical_stress`, `analytical_stress_set`, `simulated_stress`; commands `inverter-spwm stress`,
`inverter-spwm stress-set`, `inverter-sim stress --run DIR`). Slots: `switch.a-high` ... `switch.c-low`,
`magnetic.phase-inductor-a` ... `-c`, `capacitor.dc-link`; one document covers one fundamental period
(`switching_periods` = pulse number). With a pulse number that is an odd multiple of three the analytical
document has one switch class with six time shifts; otherwise, and always in the simulated document, one
class per slot. The analytical document of the 100 kW point equals AIPE-Core's own fixture. A simulated
document merges runs of samples on a straight line within a stated tolerance (25.6 MB to 1.45 MB), see
[three-phase-inverter.md](three-phase-inverter.md).

## Adding it to another topology

The topology-independent parts are:

- `aipe_electrical/stress.py`: linear pieces to Core waveforms (`pieces_of`, `wrap_pieces`, `to_waveform`),
  the stress of an ideal switch position from its gate-on windows (`ideal_switch_stress`), provenance, sets of
  design points (`stress_set`), validation and writing (`write_stress`), `stress_scalars` and `compare_stress`;
- `aipe_electrical/stress_reduction.py`: a window of solver samples (`SampledWindow`: channels, Core
  waveforms, zero-mean flux linkage, gate edges) and the stress of one switch position from its current, gate
  and voltage channels (`switch_position_stress`).

A topology unit adds its own `stress.py` with the slots, the provenance and the choice of channels.

## Limits

- Steady state only; one operating point per document.
- The analytical producer has no dead time, no output capacitance and no loss: its soft/hard labels are
  current-direction conditions and its switching currents are those of an ideal commutation.
- The simulated producer is as good as the netlist: behavioural device models with datasheet-sourced or
  assumed parameters, no manufacturer SPICE model, no comparison with a measurement.
- A simulated document can merge solver samples that lie on a straight line within a stated tolerance
  (`linear_tolerance`, relative to the channel's largest magnitude; the provenance states it). Every dropped
  sample is within that tolerance of the line through its kept neighbours; switching events are never merged.
  The inverter merges by default (1e-4: 25.6 MB to 1.45 MB, scalars changed by 2e-5 at most). The DAB keeps
  every sample by default (0.35 MB per period) and merges on request (`--linear-tolerance`).
