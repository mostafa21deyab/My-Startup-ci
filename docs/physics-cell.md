# Physics packaging cell: equations and parameters

Issue #69 (spec #62, Track 1). Code: `embodiq/physics_cell.py`. Selectable as simulator `physics`; the first
simulator (`embodiq/packaging.py`) stays selectable as `legacy` (`embodiq/simulators.py`).

This file and the parameter table in the code (`PARAMETERS`) were committed **before any model ran on this
simulator** (#62 rule 1). Changing an equation or a value after a model result exists means logging the change here
and rerunning everything.

Sources and keys (F1, S2, I3, CA06, AN05, TR19, K1, AC …) are those of
[Simulator parameters and wear ranges](research/2026-11-22-simulator-parameters-and-wear-ranges.md). One new
source: **SC1** = SMC AS in-line speed controllers catalog, "Flow Rate and Sonic Conductance", p.3
(<https://static.smc.eu/pdf/AS-B_in-line_EU.pdf>), model AS3002F, the current successor of the AS3001F named in
the speed chart. Labels: **claim** (vendor document), **paper** (paper or standard), **derived** (our arithmetic
from cited numbers), **given** (task spec), **calibrated** (MetroPT-3 training split, bridge #71), **assumed** (no
source), **unverified**.

Everything this simulator outputs is **simulated**. #69 built the healthy cell; #70 added wear, injected faults, idle times and leak-down tests (§9-11).

## 1. What one sample is

`play(scenario, seed, run_seconds)` keeps the legacy interface: one sample every 0.25 s of real time, each a
snapshot of every station at one machine hour (48 h in 60 s: one sample per 0.2 machine hours). Physics runs at
real speed: for each sample and each pneumatic station the simulator integrates **one and a half real machine cycles** (a cycle is 2.0 to
3.0 s, from the line speed). The warm-up half brings the chambers to their periodic state; the full cycle is reported:
its extend and retract stroke times, its air use, and the station's state at a random moment of that cycle
(valve command, end sensors, position, instantaneous flow). Counters and totals between samples add the cycles the
line speed implies (cycles in 0.2 h × air per cycle).

## 2. Equations, per pneumatic station

Symbols: p absolute pressure, V volume, T = T0 = 293.15 K (air at 20 °C throughout, assumed), R = 287 J/(kg·K),
x piston position (0 retracted, L extended), v velocity, A_A cap-side area, A_B rod-side area, A_rod rod area.

1. **ISO 6358 flow through a restriction** (I3 Formulae 1-3; ISO 6358-1:2013), sonic conductance C, critical
   ratio b, subsonic index m, upstream p1, downstream p2, Δpc = 0:
   - choked, p2/p1 ≤ b: q_m = C·ρ0·p1·√(T0/T1)
   - subsonic: q_m = C·ρ0·p1·√(T0/T1)·[1 − ((p2/p1 − b)/(1 − b))²]^m
   - above a ratio of 0.98 the flow is made linear in (1 − p2/p1) down to 0 at equal pressures (assumed numerical
     regularisation: the exact form has an infinite slope at equal pressures).
   - reverse flow uses the same element with the roles swapped (assumed symmetric).
2. **Elements in series** (valve, tube, speed controller, cushion needle), no volume between them: one combined
   element found numerically, as ISO 6358-3 §6 does (march the flow through each element, Formulae 19-29 idea):
   C from the largest flow that passes with the outlet at 0, b where the flow first drops below 99.9 % of it, m
   from the flow at the midpoint between b and 1 (derived method).
3. **Tube** (I3 Formulae 13-17, resin, ±15 %): C = π·d²/(2·10³·√(k·L/d + 1)), b = 4.8·10²·C/d², m = 0.58 − 0.1·b,
   k = 2.35·10⁻³·d^−0.31 (SI). 5.7 mm × 1 m gives C = 2.92 dm³/(s·bar), b = 0.43, m = 0.54 (note: ≈ 2.9 / 0.40 /
   0.54). The tube's 25.5 cm³ is lumped with its chamber (assumed; in reality it sits beyond the meter-out).
4. **Chamber pressure** (Richer & Hurmuzlu 2000, via CA06 p.302 "Model M4"):
   - dp/dt = (R·T/V)·(α_in·ṁ_in − α_out·ṁ_out) − α·(p/V)·dV/dt, α_in = 1.4, α_out = 1.0, α = 1.2
   - V_A = V_A0 + A_A·x, V_B = V_B0 + A_B·(L − x); V_0 = dead volume (assumed) + tube volume.
5. **Flow paths** (5/2 single-solenoid valve; energised: P→A, B→exhaust):
   - supply into a chamber: station supply line (assumed C 5, b 0.4) + valve P→A + tube + speed-controller free
     flow (check valve), in series;
   - exhaust from a chamber: speed controller (meter-out, the technician's setting) + tube + valve A→EA;
   - inside the cushion length at the end being approached: cushion needle (assumed C 0.15) + the same path.
   - valve opening: dead time t_d, then first-order, t_d + 2.3·τ = the catalog response (≤ 19 ms, S2); t_d = 5 ms
     and the split are assumed (research Q2 item 6 recommends the form). A path's C scales with the opening.
6. **Piston motion** (Trentini et al. 2020 Eq. 15): M·ẍ = p_A·A_A − p_B·A_B − p_atm·A_rod − F_f − F_load
   - F_f static Stribeck map (Assad et al. 2014 Eq. 12, exponent n per TR19): [F_C + (F_S − F_C)·e^(−(|v|/v_s)^n)]·
     sgn(v) + σ2·v, extend and retract values separate; at v = 0 the piston sticks until the net force exceeds F_S
     (Karnopp stick, assumed numerical form).
   - pusher load: pack mass on the plate while extending, plus sliding friction μ·m·g (μ assumed).
   - end stops: rigid and inelastic (assumed; impacts stay below the 0.4 J / 0.30 J limits at these speeds).
7. **End sensors** (D-A93 reed, S3): on when the piston passes the switch point (assumed 2 mm before the stroke
   end, ± 0.5 mm per unit), off once it moves back past it by the hysteresis (≤ 2 mm); operate time 1.2 ms. The
   PLC stroke time = valve command → sensor on + operate time + up to one 2 ms PLC scan (assumed).
8. **Integration**: explicit Euler, 1 ms steps while anything moves, 10 ms once the piston rests at its end and
   the valve has settled; the chamber pressures are stepped linearly implicitly in the linear-flow part (item 1),
   so a resting chamber settles stably at long steps. All samples of a run and both stations are integrated
   together as arrays (numpy). Checks: the speed-chart case gives 935 mm/s at these steps and 936-937 mm/s at
   0.1 ms; a healthy 8 h run's median stroke times move by ≤ 0.7 ms between these steps and 0.25 ms / 1 ms.
9. **Periodic state**: each measured cycle follows a warm-up that starts at a retract from rest (extended, cap
   side at supply), so residual chamber pressures from the previous stroke are in the measured one.

## 3. Air supply

- **Receiver** (CA06 Eq. 10 with n = 1, fixed volume): dp/dt = (R·T/V)·(ṁ_compressor − ṁ_cell − ṁ_leak), V =
  270 L receiver + 10 L pipe (assumed). Constant demand between samples, so p is piecewise linear and is advanced
  exactly from one pressure-switch event to the next.
- **Compressor**: Kaeser SX 3, 5.7 l/s free air (K1) when loaded; loads at 6.72 bar(g) (calibrated, #71: the
  MetroPT-3 train's load point scaled onto the cell), unloads at 7.5 bar(g) (assumed, the SX 3 rating). The motor
  runs all the time (assumed: no stop after idle).
- **Network leak**: 4.7 % of the compressor's delivery all the time (calibrated, #71: DOE load/unload test on the
  train's lowest-demand cycles, kept as a share; DOE good practice < 5-10 %).
- **Air-line pressure sensors** (HeaderPressure, ReceiverPressure, the whole-cell decay): 0.0012 bar sd
  (calibrated, #71: MetroPT-3 TP3 noise, kept). Station sensors keep the assumed 0.002 bar.
- **Cell header**: a regulator holds 6.0 bar(g) (assumed, task spec), less a droop of 0.02 bar per Nl/s of mean cell
  flow (assumed), plus 0.003 bar ripple per stroke (assumed). The regulator needs 0.3 bar headroom above the set
  point (assumed); healthy, the receiver never falls that low.
- **Station pressure** (`InletPressure`): the header less the drop across the station supply line at the
  station's instantaneous flow at the sample moment (inverse of item 1).

## 4. The flow-control setting (derivation)

Healthy stroke time is a commissioning setting, not a part property (research Q1 item 3).

1. With the meter-out choked and the chamber isothermal, the rod-side outflow is ṁ = C·ρ0·p_B and its volume flow
   at chamber pressure is ṁ/ρ_B = C·p0. So v ≈ C·p0/A_B: **C ≈ v·A_B/p0** (derived; research note: 0.3 m/s ×
   691 mm² / 100 kPa ≈ 0.2 dm³/(s·bar)). This ignores the pressure build-up time, the valve, tube and cushion.
2. The simulator therefore does what a technician does (`commission`): each unit is run at the commissioning line
   speed (25 packs/min, assumed) with both needles over 12 openings from 0.03 dm³/(s·bar) to fully open (1.9,
   SC1), the opening that makes the PLC read the unit's target stroke time is interpolated (log-log), then once
   more over six openings within 0.8-1.25× of that pick (the unit then reads its target within about 1 ms). Extend
   targets: pusher 300-400 ms (given), sealer 250-350 ms (assumed); retract targets drawn from the same ranges;
   one draw per unit per run. A target faster than fully open leaves the needle fully open.
3. Result (one unit, simulated): pusher extend needle 0.33 / 0.27 / 0.22 dm³/(s·bar) for 300 / 350 / 400 ms
   (retract, cap side: 0.52 / 0.42 / 0.35); sealer extend 0.08 / 0.07 / 0.06 for 250 / 300 / 350 ms. Somewhat
   above item 1's estimate, because the build-up time, the series valve and tube, and the cushion take part of the
   stroke time.

## 5. Signals

Per pneumatic station (pusher P1, sealer S1), sources and names as the legacy cell:

| Signal | Type | Unit | What it is | Real device (research Q8) |
|---|---|---|---|---|
| Running, FaultCode | Boolean, UInt16 | – | as legacy; fault 104 on a stroke over 1000 ms | PLC |
| PackMLState | UInt16 | – | 6 Execute, 9 Aborted (ISA-TR88.00.02 numbering) | OPC 30050 |
| ValveCommand, ExtendedSensor, RetractedSensor | Boolean | – | at the sample moment | PLC, D-A93 |
| StrokeTime | Double | ms | **extend** stroke as the PLC measures it (name kept so early warning, bands and TSPulse keep working) | Beckhoff TF8560 move time |
| RetractStrokeTime | Double | ms | retract stroke | same |
| ValveSwitchCount | UInt64 | switches | coil switch-on count (one coil, single solenoid) | SMC EX260 IO-Link |
| CoilFault | Boolean | – | coil open/short flag (false while healthy) | EX260 / EX600 |
| InletPressure | Double | bar(g) | station pressure; now on both stations | SMC AMS / Festo SPAU |
| AirFlow | Double | l/min (ISO 6358 ref.) | station flow, mean over a 3 s filter | SMC AMS / Festo SFAM |
| AirUsed | UInt64 | l | totalised station air | same |
| Position | Double | mm | pusher only, 0.05 mm resolution; not banded | Festo SDAT-MHS |
| LeakDownExtended, LeakDownRetracted | Double | bar/min | station leak-down test at idle times (#70, §9); not banded | Festo MSE6-E2M standby leak test, SMC AMS |
| LineSpeed, CycleCount | Double, UInt64 | – | as legacy | PLC |

Infeed: Running, FaultCode, PackMLState, LineSpeed, CycleCount. Air line: Running, FaultCode, HeaderPressure
(regulated cell header, bar(g)), ReceiverPressure (bar(g)), CompressorState (OPC 40250-1 names; our numbering 3
Unloaded, 6 Loaded), CompressorRunHours and CompressorLoadedHours (whole hours since the run began, UInt64), LeakDownRate (whole-cell decay at a break, bar/min, #70).

Counters and totals are integers, so the healthy bands (every Double but LineSpeed) never band a counter.

## 6. First check: piston speed against the vendor chart

Case (research note, "Validation target"): SY5120-01, ø32 cylinder (CM2, 12 mm rod), 300 mm stroke, 0.5 MPa, 50 %
load, 1 m tube T0806 (6 mm bore), speed controller fully open (SC1: controlled flow C 1.9, b 0.1), no air cushion
(CM2 has rubber bumpers). The CM2's moving mass is not published; Festo's DSBC formula gives 380 g (assumed). "50 %
load" is read as a load whose weight is 50 % of the theoretical force (20.5 kg); horizontal = that mass only,
upward = lifting it (assumed reading of the chart). Average speed = stroke / (valve command → stroke end).

| Case | Simulated | SMC chart (read by eye ± 25) | Gap |
|---|---|---|---|
| ø32 horizontal | 935 mm/s | ≈ 580 mm/s | **+61 %** |
| ø32 upward | 593 mm/s | ≈ 360 mm/s | **+65 %** |
| upward / horizontal | 0.634 | 0.621 | +2 % |

Reading: the model gets the **effect of load direction right** (ratio within 2 %) but runs about **1.6× too fast**
with the needles fully open. Likely reasons, none tuned away: the chart's definition of average speed and of
"50 % load" are not stated in our copy; speed-controller and fitting restrictions beyond SC1's numbers; CM2
friction and mass are proxies. Consequence for the cell: stroke times are set by commissioning (§4), so the gap
moves the **needle opening** the simulator finds (it finds a smaller opening than a real cell would need), not the
healthy stroke times. `speed_check()` reproduces this table; `tests/test_physics_cell.py` holds it to its stated
gap (simulated within 0-80 % faster than the chart, ratio within 10 %).

## 7. Per run, per unit, per stroke

- **Per run** (from the seed): line speed per 8 h shift from {20, 25, 30} packs/min (given), pack mass 1-5 kg
  (assumed), the receiver's starting pressure and state.
- **Per unit** (two identical parts differ slightly; all assumed, K7): friction × lognormal (sd 0.10), valve C ×
  (1 + N(0, 0.03)), valve response 0.7-1.0 × catalog, dead volume × (1 + N(0, 0.10)), switch points ± 0.5 mm, its
  own stroke-time targets and so its own needle openings.
- **Per stroke** (assumed, K7): friction × lognormal (sd 0.03), pack mass × (1 + N(0, 0.02)), regulator ripple,
  the sample moment within the cycle, PLC scan, pressure (0.002 bar) and flow (1 %) sensor noise.

## 8. Parameter table

Generated from `embodiq.physics_cell.PARAMETERS`; a test keeps this table and the code equal. Pairs are
extend / retract.

| Name | Value | Unit | Status | Source |
|---|---|---|---|---|
| `gas_constant` | 287 | J/(kg·K) | paper | ideal-gas constant of air |
| `reference_temperature` | 293.15 | K | paper | ISO 6358:1989 T0 |
| `reference_density` | 1.185 | kg/m³ | unverified | ISO 6358 ρ0 (ideal gas gives 1.182-1.188) |
| `atmosphere` | 101.325 | kPa | assumed | standard atmosphere at the cell |
| `alpha_charging` | 1.4 | - | paper | Richer & Hurmuzlu 2000 via CA06 p.302 |
| `alpha_discharging` | 1 | - | paper | Richer & Hurmuzlu 2000 via CA06 p.302 |
| `alpha_volume` | 1.2 | - | paper | Richer & Hurmuzlu 2000 via CA06 p.302 |
| `subsonic_index_default` | 0.5 | - | assumed | ISO 6358 default m where none is published (I3) |
| `laminar_ratio` | 0.98 | - | assumed | flow made linear in Δp above this pressure ratio (numerics) |
| `pusher_bore` | 32 | mm | claim | F1 |
| `pusher_rod` | 12 | mm | claim | F1 |
| `pusher_stroke` | 100 | mm | assumed | our pick within F1's 1-2800 mm |
| `pusher_moving_mass` | 0.2 | kg | derived | F1: 110 g + 9 g per 10 mm stroke |
| `pusher_cushion_length` | 17 | mm | claim | F2/F3 datasheets (F1 2013 catalog says 20) |
| `pusher_dead_volume` | 5 | cm³ | assumed | none published (note 1) |
| `pusher_static_friction` | 10 / 5 | N | paper | AN05 Table 3, Festo DNGU-32 proxy, extend/retract |
| `pusher_coulomb_friction` | 8.8 / 3.7 | N | paper | AN05 Table 3 (proxy) |
| `pusher_viscous_friction` | 44 / 40 | N·s/m | paper | AN05 Table 3 (proxy) |
| `pusher_stribeck_velocity` | 10 / 13 | mm/s | paper | AN05 Table 3 (proxy) |
| `pusher_stribeck_exponent` | 2 / 2 | - | paper | Assad et al. 2014 Eq. 12 |
| `pusher_plate_mass` | 0.5 | kg | assumed | pusher plate on the rod |
| `pack_mass` | 1 / 5 | kg | assumed | range; one value drawn per run |
| `pack_sliding_friction` | 0.3 | - | assumed | μ of a pack sliding on the transfer plate |
| `sealer_bore` | 25 | mm | claim | F4 |
| `sealer_rod` | 10 | mm | claim | F4 |
| `sealer_stroke` | 50 | mm | claim | F4 (model -50) |
| `sealer_moving_mass` | 0.101 | kg | derived | F4: 71 g + 6 g per 10 mm stroke |
| `sealer_cushion_length` | 17 | mm | claim | F4 |
| `sealer_dead_volume` | 3 | cm³ | assumed | none published |
| `sealer_static_friction` | 15 / 18 | N | paper | TR19, SMC CM2L25 proxy, extend/retract |
| `sealer_coulomb_friction` | 6 / 5.8 | N | paper | TR19 (proxy) |
| `sealer_viscous_friction` | 30 / 25 | N·s/m | paper | TR19 σ2 (proxy) |
| `sealer_stribeck_velocity` | 14 / 12 | mm/s | paper | TR19 (proxy) |
| `sealer_stribeck_exponent` | 2.5 / 1.2 | - | paper | TR19 (proxy) |
| `sealer_head_mass` | 0.5 | kg | assumed | sealing head on the rod; mounted horizontal |
| `valve_supply_C` | 1.9 | dm³/(s·bar) | claim | S2 flow table, P→A |
| `valve_supply_b` | 0.35 | - | claim | S2, P→A |
| `valve_exhaust_C` | 2.4 | dm³/(s·bar) | claim | S2, A→EA |
| `valve_exhaust_b` | 0.39 | - | claim | S2, A→EA |
| `valve_response` | 19 | ms | claim | S2: ≤ 19 ms at 0.5 MPa (upper bound) |
| `valve_dead_time` | 5 | ms | assumed | pure delay before the spool opens (Q2 item 6 form) |
| `valve_response_spread` | 0.7 / 1 | × catalog | assumed | per unit; the catalog gives an upper bound |
| `speed_controller_free_C` | 1.6 | dm³/(s·bar) | claim | SC1 AS3002F ø8, free flow (needle closed) |
| `speed_controller_free_b` | 0.2 | - | claim | SC1 AS3002F ø8 |
| `speed_controller_open_C` | 1.9 | dm³/(s·bar) | claim | SC1 AS3002F ø8, controlled flow, needle open |
| `speed_controller_b` | 0.1 | - | claim | SC1 AS3002F ø8, controlled flow (kept when throttled: assumed) |
| `cushion_C` | 0.15 | dm³/(s·bar) | assumed | cushion needle opening; no source |
| `pusher_stroke_target` | 300 / 400 | ms | given | task spec: 100 mm in 300-400 ms; drawn per unit |
| `sealer_stroke_target` | 250 / 350 | ms | assumed | drawn per unit |
| `commissioning_line_speed` | 25 | packs/min | assumed | speed the technician sets the needles at |
| `tube_inner_diameter` | 5.7 | mm | claim | F8 Festo PUN-H 8×1.25 |
| `tube_length` | 1 | m | assumed | valve to cylinder, each line (SMC chart uses 1 m) |
| `station_supply_C` | 5 | dm³/(s·bar) | assumed | header branch + station air-management unit |
| `station_supply_b` | 0.4 | - | assumed | header branch + station air-management unit |
| `sensor_hysteresis` | 2 | mm | claim | S3: ≤ 2 mm |
| `sensor_operate_time` | 1.2 | ms | claim | S3 |
| `sensor_switch_offset` | 2 | mm | assumed | switch point before the stroke end (installation) |
| `sensor_position_spread` | 0.5 | mm | assumed | per unit, one standard deviation |
| `compressor_delivery` | 5.7 | l/s | claim | K1: 0.34 m³/min at 7.5 bar |
| `receiver_volume` | 270 | L | claim | K1 |
| `pipe_volume` | 10 | L | assumed | header pipe to the cell |
| `unload_pressure` | 7.5 | bar(g) | assumed | band top at the SX 3 rating pressure |
| `load_pressure` | 6.72 | bar(g) | calibrated | MetroPT-3 training split (bridge #71; research note Q7 addendum): scaled, the train's load point share between its limit and unload point |
| `header_set_point` | 6 | bar(g) | assumed | cell regulator (task spec) |
| `regulator_droop` | 0.02 | bar per Nl/s | assumed | header falls with mean cell flow |
| `regulator_headroom` | 0.3 | bar | assumed | receiver must exceed the set point by this to hold it |
| `network_leak` | 4.7 | % of delivery | calibrated | MetroPT-3 training split (bridge #71; research note Q7 addendum): kept as a share, DOE load/unload test on its lowest-demand cycles |
| `line_speeds` | 20 / 25 / 30 | packs/min | given | task spec 20-30; one per shift, drawn per run |
| `shift_length` | 8 | h | given | task spec |
| `plc_timeout` | 1000 | ms | given | task spec, fault 104 |
| `plc_scan` | 2 | ms | assumed | stroke time resolution of the PLC |
| `ambient_temperature` | 20 | °C | assumed | constant; air at T0 |
| `flow_filter` | 3 | s | assumed | within the 0.05-5 s filters of real flow sensors (Q8) |
| `flow_noise` | 1 | % of reading | assumed | one standard deviation |
| `pressure_noise` | 0.002 | bar | assumed | station sensors, one standard deviation |
| `air_line_pressure_noise` | 0.0012 | bar | calibrated | MetroPT-3 training split (bridge #71; research note Q7 addendum): kept, TP3 noise; header and receiver sensors, one sd |
| `regulator_ripple` | 0.003 | bar | assumed | per stroke, one standard deviation |
| `unit_friction_spread` | 0.1 | log sd | assumed | per unit (K7: no source) |
| `unit_valve_spread` | 0.03 | sd | assumed | per unit, relative C |
| `unit_dead_volume_spread` | 0.1 | sd | assumed | per unit, relative |
| `stroke_friction_spread` | 0.03 | log sd | assumed | per stroke (K7: no source) |
| `stroke_pack_mass_spread` | 0.02 | sd | assumed | per pack, relative |

## 9. Idle times, leak-down tests and the air balance (#70)

- **Breaks** (assumed): one 30 min break per 8 h shift, 4.0 h into it. The cell idles retracted, valves off
  (PackML Idle, `Running` false); the stations' standing leaks still flow and show in `AirFlow`.
- **Station leak-down test** (research A5-A6, as ISO 10099 tests each chamber): at the run's start and at each
  break the station's shut-off valve closes; the cylinder is held extended, then retracted. The held volume
  (chamber + dead volume + tube + 0.013 L to the shut-off, assumed) decays through its leaks to atmosphere
  (isothermal, ISO 6358 leak hole, b = m = 0.5 assumed). Reading: (p after a 10 s settle − p 30 s later) / 0.5 min,
  with the pressure sensor's noise, published as `LeakDownExtended` / `LeakDownRetracted` (bar/min) until the next
  test.
- **Whole-cell decay** (DOE method 2): during each break the compressor is held stopped for 10 min
  (`CompressorState` 0 Stopped) and the receiver's decay is published as the air line's `LeakDownRate`: network
  leak + every standing leak + any header leak, plus the receiver's gas temperature drift over the hold
  (0.5 K sd, assumed; A6: 1 K ≈ 0.03 bar).
- Reproduced (seeds 11-15, 24 h each, 4 tests per run): new cylinder 0.04-0.36 bar/min in the station hold; at the
  12 dm³/h limit ≈ 1.4-1.6; whole cell ≈ 0.063 bar/min, + ≈ 0.0007 bar/min from the cylinder at its limit, less
  than half the run-to-run spread (`tests/test_physics_faults.py`). The research arithmetic: 0.18 / 1.8 / 0.062 /
  0.00075.
- **Air balance**: the cell's demand is each station's commissioned air per cycle scaled with the supply pressure
  (a chamber filled to p holds air ∝ p, ideal gas, derived) at the line speed, plus its leaks (each line half the
  cycle, a piston bypass all of it), plus any header leak. While the compressor keeps up, the regulator holds the
  header. Once the receiver has fallen to the set point plus the regulator's 0.3 bar headroom, the header settles
  where that demand meets what the compressor still delivers. A 270 L receiver empties in minutes, so at one
  sample per 0.2 h a compressor loss looks sudden.

## 10. Wear and faults (#70)

Code: `embodiq/physics_faults.py` (catalogue, damage law, scenario format) and `embodiq/physics_cell.py` (`play`,
`recorded_faults`). Research: [Unlisted faults and usage-driven wear](research/2026-11-23-unlisted-faults-and-usage-wear.md).
No fault has a typed-in speed or a time ramp.

1. **Damage per use** (Palmgren–Miner, assumed for seals): each wearing part keeps D, 0 new, 1 out of spec for
   this unit. Per cycle (per Nl of air for the filter): dD = uses · stress / (u · η_ref).
   - η_ref: KANG η = e^20.433 · 1.9^-1.6986 · 6.3^-1.0559 ≈ 3.6·10⁷ cycles (seals, guides, fittings); valve
     η = B10 / (−ln 0.9)^(1/β) from SMC's B10 47 M; reed η from 2 M operations taken as B10; filter: 2 years of the
     station's nominal air (SAF), 16 h/day, 250 days/year, 25 packs/min.
   - u: this unit's life, Weibull(scale 1, β 3.3654), drawn once per run per fault (its own random stream).
   - stress: (W/1.9 kg)^1.70 (C, U5; W = pack + plate on the pusher, the head on the sealer) · (P/6.3 bar)^1.06
     (A, C, E, U5; P the header) · 2^((T − 23 °C)/10) (A, C, E, U5; T the station's temperature) · lubrication
     (C, E, U5: factory grease 1, oiled 1, washed out 10).
2. **Damage to a physical quantity**: log-linear from new (D 0) to the limit (D 1) to a large value (D 2), and on
   at the second segment's slope (shape assumed).

   | Kind | Quantity | New (D 0) | Out of spec (D 1) | D 2 |
   |---|---|---|---|---|
   | A fitting leak | leak C on one cylinder line | ISO 10099 1.2 / 0.8 dm³/h | 12 dm³/h (ISO 19973-3) | 1/16″ hole |
   | U5 piston-seal bypass | leak C across the piston | ISO 10099 1.2 / 0.8 dm³/h | 12 dm³/h | 1/32″ hole |
   | C guide friction | Fs, Fc and viscous × factor | 1 | 5 (CZ, derived) | 20 (dry, ISC) |
   | U2 filter clogging | filter C in the station supply | 0.01 MPa drop at 100 Nl/min | 0.1 MPa (SAF) | 0.3 MPa |
   | E valve sticking | spool stiction x (of the return force) | 0.3 | x for 2.5× off-time after 24 h rest | linear in D |
   | B dead | reed contact | works | dead (sudden: ② = ③) | – |

   E: x = 0.3 + (x₁ − 0.3) · D · ln(1 + rest/1 s) / ln(1 + 24 h/1 s); switching delay √((1 − 0.3)/(1 − x)) × the
   dead time; stuck at x ≥ 1. A stroke after a 30 min break uses that rest (valves rest de-energised, so it delays
   the on-switch); running strokes rest half a cycle.
3. **Events** (begin at an hour): B shifted (switch point moves by `shift_mm`), D (compressor delivery × `capacity`
   and/or a header leak of `leak_mm`), U1 (one meter-out needle × `opening`, after maintenance). Out of spec at once.
4. **Stops and repairs**: a stroke over 1000 ms raises fault 104. The faults that caused it are found physically:
   each out-of-spec fault on the timed-out station or the air line is taken away alone and the sample re-integrated;
   if the stroke then finishes, it caused the stop (if none alone does, all count). With `reset_hours`,
   maintenance replaces those parts only; other worn parts stay.
5. **Recorded faults** (`recorded_faults`, truth store only): starting age, drawn life, conditions, quantities at
   each mark, ② out of spec and ③ stop (machine hours), and the signature: every published Double (but line speed,
   position and receiver) and test that moved more than 3× its healthy scatter from the run's **no-fault twin**
   (the same scenario and seed without that fault: all noise is drawn per sample up front, so the twins differ only
   by physics), from ② to ③ or the run's end, while both runs stood stopped or ran at the same samples. Out of
   spec, shown by nothing and no stop: **not detectable**, with the sensor or test that would show it.

**Fault scenario format** (`"format": "physics"`; legacy scenarios keep their own format and simulator):

```json
{"format": "physics", "name": "physics-story", "title": "...", "machine_hours": 48, "seed": 47, "reset_hours": 2,
 "conditions": {"ambient_c": 22, "pack_mass_kg": 4.0,
                "stations": {"pusher": {"lubrication": "washed out"}, "sealer": {"temperature_c": 45}}},
 "faults": [{"id": "C1", "kind": "C", "station": "pusher", "component": "guide P1-G1", "starting_age": 2.08},
            {"id": "U1", "kind": "U1", "station": "sealer", "component": "flow control S1-F2",
             "begins_hours": 30, "direction": "retract", "opening": 0.15}]}
```

Wearing kinds (A, B dead, C, E, U2, U5) take `starting_age` (0-3, a fraction of the unit's own life; ≥ 1 is past
out of spec); events (B `"mode": "shifted"`, D, U1) take `begins_hours`. A takes `line` (cap or rod). Conditions
default to 20 °C, factory grease and a pack mass drawn from 1-5 kg. Unknown fields are refused.

**Parameter table** (generated from `embodiq.physics_faults.WEAR`; a test keeps it, the copy in the research note
and the code equal):

| Name | Value | Unit | Status | Source |
|---|---|---|---|---|
| `kang_intercept` | 20.433 | ln cycles | paper | KANG: η = e^20.433 · W^-1.6986 · P^-1.0559 |
| `kang_load_exponent` | 1.6986 | - | paper | KANG Table 7 |
| `kang_pressure_exponent` | 1.0559 | - | paper | KANG Table 7 |
| `weibull_shape` | 3.3654 | - | paper | KANG: one β for all 5 test cells (p = 0.58) |
| `kang_reference_load` | 1.9 | kg | paper | KANG use level |
| `kang_reference_pressure` | 6.3 | bar(g) | paper | ISO 19973-1 test pressure (I1), KANG use level |
| `miner_sum` | linear | - | assumed | Palmgren–Miner damage sum; not validated for seals (research Q3 rec 2) |
| `wear_reference_temperature` | 23 | °C | paper | ISO 19973-1 test temperature 23 ± 10 °C (I1) |
| `temperature_doubling` | 10 | K | claim | FR: +10 °C doubles the elastomer ageing rate |
| `lubrication_factory_grease` | 1 | × | paper | ISO 19973-1 runs with no added lubrication (I1) |
| `lubrication_oiled` | 1 | × | assumed | no source gives a life gain for oiled air |
| `lubrication_washed_out` | 10 | × | assumed | oiled, then the oiler stopped (FT, SSY): runs dry; wear ∝ friction (Archard), dry 5-20× lubricated (ISC 2024 review) |
| `valve_b10` | 4.7e+07 | cycles | unverified | SMC SY B10 47 M (manual copy, one source; A4) |
| `reed_b10` | 2e+06 | operations | assumed | GR100 minimum life at 24 V/10 mA (claim) taken as B10; not D-A93 |
| `fitting_life` | Kang η | cycles | assumed | no fitting life found; the cylinder-seal law is used |
| `filter_life` | 2 | years | assumed | SAF: replace before 2 years; taken as the life at nominal flow |
| `filter_duty` | 16 / 250 | h/day, days/year | assumed | research Q5 calendar arithmetic |
| `leak_new` | 1.2 / 0.8 | dm³/h ANR | paper | ISO 10099 Table 1 acceptance, ø32 / ø25, per chamber; each new unit draws 0 to this (assumed) |
| `leak_limit` | 12 | dm³/h ANR | unverified | ISO 19973-3 §8.3 via Chang 2017 and the ISO 19973-1 Annex B snippet (corroborated number; bore row unverified) |
| `leak_test_pressure` | 6.3 | bar(g) | paper | ISO 19973-1 test pressure, for the ANR to C conversion |
| `fitting_leak_large` | 0.0625 | inch hole | derived | TIP3 1/16″ orifice ≈ 2.7 Nl/s at 6 bar; at D = 2 (assumed position) |
| `bypass_large` | 0.03125 | inch hole | derived | TIP3 1/32″ orifice ≈ 0.69 Nl/s at 6 bar; at D = 2 (assumed position) |
| `leak_hole_b` | 0.5 | - | assumed | critical pressure ratio of a leak orifice |
| `friction_limit` | 5 | × healthy | derived | CZ failure at 0.12 MPa minimum actuating pressure ≈ 97 N on ø32 vs 10-18 N healthy: 5-10× (Q4), lower end |
| `friction_large` | 20 | × healthy | assumed | upper end of dry vs lubricated friction 5-20× (ISC review); at D = 2 |
| `valve_off_time_limit` | 2.5 | × catalog | paper | ISO 19973-2 Amd 1 Annex B: off-time > 2.5 × catalog |
| `valve_limit_rest` | 24 | h | paper | ISO 19973-2 Amd 1 B.3.4: off-time after a 24 h rest |
| `valve_healthy_stiction` | 0.3 | of the return force | assumed | spool seal stiction of a new valve |
| `stiction_rest_law` | ln(1 + t / 1 s) | - | assumed | static friction grows with the log of rest time (Dieterich 1972, rocks); scaled to 1 at 24 h |
| `valve_delay_law` | √((1 − x0)/(1 − x)) | - | assumed | spool travel time under the net return force; x = stiction / return force, stuck at x ≥ 1 |
| `valve_stuck_delay` | 10 | s | assumed | a stuck spool waits longer than any PLC timeout |
| `filter_new_drop` | 0.01 | MPa | assumed | new element at the reference flow |
| `filter_limit` | 0.1 | MPa | claim | SAF p.7: replace when the pressure drop reaches 0.1 MPa |
| `filter_large` | 0.3 | MPa | assumed | at D = 2 |
| `filter_reference_flow` | 100 | Nl/min | assumed | a station's flow while a cylinder fills |
| `break_start` | 4 | h into each shift | assumed | one break per 8 h shift |
| `break_length` | 0.5 | h | assumed | one 30 min break per shift |
| `leak_test_settle` | 10 | s | derived | A6: gas temperature settles in ≈ 1.6 s; hold after a settle |
| `leak_test_hold` | 30 | s | derived | A6: a 30-60 s hold after a 10 s settle |
| `leak_test_supply_volume` | 0.013 | L | assumed | 0.5 m of the 5.7 mm tube between shut-off and valve |
| `cell_test_hold` | 10 | min | assumed | receiver decay with the compressor stopped (DOE method 2) |
| `receiver_temperature_drift` | 0.5 | K | assumed | one sd over a hold; A6: 1 K ≈ 0.03 bar |
| `detection_scatter` | 3 | × healthy scatter | assumed | a signal shows a fault when it moves this far from its no-fault twin |

## 11. Signatures from the physics, cross-checked against the vendors' tables (K14)

No pneumatics engineer is available (K14). Each signature below comes from the physics: the largest change against
the no-fault twin, seed 21, 24 h (`recorded_faults`, `shown_by`); the tests in `tests/test_physics_signatures.py`
hold them to the vendor entries. It is compared with the vendor's own troubleshooting text (research note Q1 and
its sources). Mismatches are open problems in the register (P31-P34).

| Fault | Physics (simulated) | Vendor / research | Match |
|---|---|---|---|
| U1 needle at 0.6× on extend | extend +144 ms, retract +5 ms, pressures ±0.03 bar, no standstill flow | Festo FD §9 Tab. 7 "throttle the exhaust air too much"; SMC b01 restrictor; Q1: one direction only, pressures normal | ✅ |
| U1 needle at 0.15× | fault 104 at the step: ② = ③ | SMC b01 "Restrictor … fully closed" → does not operate | ✅ |
| U2 filter at 1.6 (0.17 MPa) | inlet −2.7 bar at a moment during a stroke, static and header normal; extend +43, retract +18 ms | SAF "Clog of the element", 0.1 MPa limit; Q1: sag under flow only | ✅ (the sag shows only on samples taken during a stroke) |
| U5 at its 12 dm³/h limit | leak-down +1.4 / +1.5 bar/min both holds; flow +0.2 l/min; strokes ±3 ms | SMC b02/b03 "always leakage from the silencer" → piston seal; Q1: flow at both ends | ✅ station test only (A6) |
| U5 at 1.5 (176 dm³/h) | flow +2.9 l/min, both holds +2.5-3.0 bar/min, whole cell +0.01 bar/min | same | ✅ |
| A cap-line fitting at 1.5 (354 dm³/h) | extended hold +2.6 bar/min, retracted hold unchanged; flow +2.1 l/min; **retract 19 ms faster**; no stop | SMC b03 external leakage; Q1 reasoning: "flow at standstill", legacy: slows to a stop | ❌ P31 (it shows only while its line holds air; at 354 dm³/h the cell keeps running) |
| C guide at 1.6 (11.5× friction) | extend +264, retract +239 ms, smooth, pressure normal; stall ≈ 24× | Festo FD §9 "irregular / jerky motion" | ❌ P32 (no stick-slip: smooth slowing) |
| D compressor at 12 % | header −3.7 bar, both stations slower (+24 / +40 ms extend), no stop | SMC b01 insufficient supply; Q1: header falls, both slow | ✅ ⚠️ P33 (looks sudden at 0.2 h samples; no stop) |
| D 6 mm header leak | header < 1 bar, stop within 0.2 h | same | ✅ |
| E valve at 2.0 | running strokes unchanged; stuck on the first stroke after the 4.0-4.5 h break, rod still retracted | ISO 19973-2 Amd 1: off-time after a 24 h rest; SMC: switch once per 30 days | ⚠️ P34 (delays the on-switch after a rest off; ISO tests the off-switch after a rest on) |
| E valve at 1.2 | nothing on any signal or test before a stop: **not detectable** | ISO off-time test would show it | ✅ (K12) |
| B reed dead | fault 104 on the next extend, `ExtendedSensor` never true, nothing before: ② = ③ | SMC b01 / Q1 | ✅ |
| B slipped 1 mm / 5 mm | extend reads +8 ms / never switches → 104 | SSW "loose set bracket"; Q1: shows as B | ✅ (legacy's +800 ms shift is not physical) |

## 12. Not modelled (yet) and limits

- Gas temperature constant 20 °C; a station's temperature only scales wear (no heat transfer, CA07's k0 unused).
- MetroPT-3 bridge (#71) sets only the air supply's load point, network leak share and air-line sensor noise
  (research note Q7 addendum); everything else stays as the table says. Leak-down readings are not banded or judged
  by any detector yet (#72).
- Every wear life and curve shape is a single-paper or vendor figure, or assumed (table above; K7). The Kang law
  is from one conference paper (stage 1); Miner's rule is not validated for seals; the D 2 points are assumed.
- No stick-slip (P32), no cushion mis-set (U3), no clogged silencer (U4), no coil faults (`CoilFault` stays false).
- The filter element is in the supply path only when a U2 fault is played; the healthy cell has none.
- The air balance uses the commissioned air per cycle (scaled by pressure, plus leaks), not each sample's
  integrated air: `AirUsed` and the receiver can differ by a few percent.
- Cushion needle opening, dead volumes, tube length, header pipe, regulator droop, the pack load and all spreads
  are assumed. Friction comes from proxy cylinders (DNGU-32, CM2L25), up to 7× spread between makers.
- Real performance needs pilot data from the target cell; nothing here is a measurement of a real machine.

## 13. Change log

- 0843306 (2026-11-23): equations, parameters, first check. No model had run on this simulator.
- 83e3bef (same day, before any model ran): numerics only, no equation or value changed: 1 ms / 10 ms steps with
  the linearly implicit pressure step, warm-up from a retract, a second commissioning round. The first models
  (bands, TSPulse, straight line, Chronos on healthy seeds 201-205) ran after this commit.
- #70 (2026-11-24), after #69's healthy model runs: **healthy runs changed**, so every #69 healthy result must be
  rerun (bands are refit and the TSPulse limits recalibrate on their own: their caches key on the bands).
  - one 30 min break per shift with leak-down tests (new signals; PackML Idle; counters skip break minutes);
  - every new unit leaks 0 to the ISO 10099 acceptance value per chamber and across its piston (uniform, assumed);
  - all noise drawn per sample up front (same distributions, other draws), so a fault never reshuffles the noise;
  - the valve spool is a first-order state (identical speed check: 935 / 593 mm/s), with separate on/off delays;
  - wear, injected faults, the air balance and recorded faults as in §9-10. No model ran on the physics fault
    scenarios before this commit.
- #71 (2026-11-24), bridge: **the air supply changed**, so every physics result before it must be rerun (#72 reruns
  them anyway, P30). From MetroPT-3's training split (method and values in the research note's Q7 addendum, written
  before any model ran on the calibrated cell): load point 7.0 → 6.72 bar(g), network leak 5 → 4.7 % of delivery,
  air-line pressure sensor noise 0.002 → 0.0012 bar (station sensors unchanged). Same random draws, so runs differ
  only through these values. Status "calibrated" added to the parameter table.
