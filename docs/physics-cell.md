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
from cited numbers), **given** (task spec), **assumed** (no source), **unverified**.

Everything this simulator outputs is **simulated**. It is healthy only in #69; wear and injected faults are #70.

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
- **Compressor**: Kaeser SX 3, 5.7 l/s free air (K1) when loaded; loads at 7.0 bar(g), unloads at 7.5 bar(g)
  (assumed band, AC example width). The motor runs all the time (assumed: no stop after idle).
- **Network leak**: 5 % of the compressor's delivery all the time (DOE good practice < 5-10 %; the value is
  assumed).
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
| LineSpeed, CycleCount | Double, UInt64 | – | as legacy | PLC |

Infeed: Running, FaultCode, PackMLState, LineSpeed, CycleCount. Air line: Running, FaultCode, HeaderPressure
(regulated cell header, bar(g)), ReceiverPressure (bar(g)), CompressorState (OPC 40250-1 names; our numbering 3
Unloaded, 6 Loaded), CompressorRunHours and CompressorLoadedHours (whole hours since the run began, UInt64).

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
| `load_pressure` | 7 | bar(g) | assumed | 0.5 bar band, AC p.118 worked example |
| `header_set_point` | 6 | bar(g) | assumed | cell regulator (task spec) |
| `regulator_droop` | 0.02 | bar per Nl/s | assumed | header falls with mean cell flow |
| `regulator_headroom` | 0.3 | bar | assumed | receiver must exceed the set point by this to hold it |
| `network_leak` | 5 | % of delivery | assumed | DOE good practice < 5-10 % (Q4) |
| `line_speeds` | 20 / 25 / 30 | packs/min | given | task spec 20-30; one per shift, drawn per run |
| `shift_length` | 8 | h | given | task spec |
| `plc_timeout` | 1000 | ms | given | task spec, fault 104 |
| `plc_scan` | 2 | ms | assumed | stroke time resolution of the PLC |
| `ambient_temperature` | 20 | °C | assumed | constant; air at T0 |
| `flow_filter` | 3 | s | assumed | within the 0.05-5 s filters of real flow sensors (Q8) |
| `flow_noise` | 1 | % of reading | assumed | one standard deviation |
| `pressure_noise` | 0.002 | bar | assumed | station and header sensors, one standard deviation |
| `regulator_ripple` | 0.003 | bar | assumed | per stroke, one standard deviation |
| `unit_friction_spread` | 0.1 | log sd | assumed | per unit (K7: no source) |
| `unit_valve_spread` | 0.03 | sd | assumed | per unit, relative C |
| `unit_dead_volume_spread` | 0.1 | sd | assumed | per unit, relative |
| `stroke_friction_spread` | 0.03 | log sd | assumed | per stroke (K7: no source) |
| `stroke_pack_mass_spread` | 0.02 | sd | assumed | per pack, relative |

## 9. Not modelled (yet) and limits

- Temperature: air and parts at 20 °C; no heat transfer term (CA07's k0 is not used). #70 adds temperature to wear.
- Wear, injected faults, leak-down tests at idle times: #70. MetroPT-3 bridge for the air supply: #71.
- Cushion needle opening, dead volumes, tube length, header pipe, regulator droop, the pack load and all spreads
  are assumed. Friction comes from proxy cylinders (DNGU-32, CM2L25), up to 7× spread between makers.
- No idle times or breaks between shifts: the cell runs the whole scenario.
- Real performance needs pilot data from the target cell; nothing here is a measurement of a real machine.

## 10. Change log

- 0843306 (2026-11-23): equations, parameters, first check. No model had run on this simulator.
- 83e3bef (same day, before any model ran): numerics only, no equation or value changed: 1 ms / 10 ms steps with
  the linearly implicit pressure step, warm-up from a retract, a second commissioning round. The first models
  (bands, TSPulse, straight line, Chronos on healthy seeds 201-205) ran after this commit.
