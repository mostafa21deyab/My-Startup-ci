# Simulated conveyor motor: equations and parameters

Issue #79 (spec #78). Used by the conveyor's `MotorCurrent` signal and its `overheat` scenario. Code: `MOTOR` and
`motor_current` in `embodiq/simulator.py` (#80), the `overheat` scenario there (#81); `tests/test_motor_current.py`
keeps `MOTOR` equal to §4; `tests/test_overheat.py` checks the model against §5.

This file was committed **before any model code or test used it** (the physics cell's rule 1, `physics-cell.md`).
Changing an equation or a value later means logging the change in §7 and rerunning every check that used it.
#80 copies the table into the code; a test keeps the two equal.

Labels as in `physics-cell.md`: **claim** (vendor document), **paper** (paper or standard), **derived** (our
arithmetic from cited numbers), **given** (task spec or existing code), **assumed** (no source), **unverified**.

Everything this model outputs is **simulated, physics simplified**. It is not evidence about a real machine.

## 1. Sources

| Key | Source | What we use |
|---|---|---|
| M1 | SEW-EURODRIVE, product information "SF47 DRN80MK4", helical-worm gearmotor S..DRN.. (IE3), created 10/10/2025, p.1 "Motor" block ([PDF](https://documents.mrosupply.com/product_documents/96/81/96818553/424753923_100_SF47_DRN80MK4_ProductData_en_US.pdf)) | 0.55 kW, S1, 380-415 V star 1.32 A, thermal class 155(F), IP54, service factor 1.15 |
| M2 | WEG, data sheet "Three Phase Induction Motor", catalog .7518ES3E56C-S (0.75 HP = 0.56 kW, 4-pole, TEFC IC411, frame 56C), rev. 11/04/2022, p.1 ([PDF](https://esrcommerce.com/customer/docs/skudocs/weg-7518es3e56c-s.pdf)) | insulation class F with temperature rise 80 K; locked rotor time 30 s cold / 17 s hot at 6.9× rated current (60 Hz column); no-load current 0.856 A vs rated 1.37 A (380 V). Its "Heating constant" and "Cooling constant" fields (p.8) are blank. |
| E1 | IEC 60034-1:2010 (Ed. 12.0), Rotating electrical machines, Part 1 ([PDF](https://law.resource.org/pub/us/cfr/ibr/inc/iec/iec.60034-1.2010.pdf)) | §6.3 p.29 ambient ≤ 40 °C; §8.10.1 and Table 7 p.43-44, item 1c (AC, ≤ 200 kW), resistance method: class 130(B) 80 K, class 155(F) 105 K; §9.3.1 p.53 "heating effect … varies approximately as the product of the time and the square of the current"; §9.3.3 p.54 motors ≤ 315 kW withstand 1.5 × rated current for ≥ 2 min |
| E2 | IEC 60255-149:2013 (Ed. 1.0), thermal electrical relays, publisher preview ([PDF](https://assets.vde-verlag.de/iec-normen/preview-pdf/info_iec60255-149%7Bed1.0%7Db.pdf)) | §1: relays "based on a thermal model with memory function"; Annex A, Fig. A.1 "simple first-order thermal system", Fig. A.5 "motor stopped condition"; §6.4 "Performance with specific cooling thermal time constant". Only the contents and scope are in the preview: we did not read the equations. |
| P1 | EPCOS (TDK), data sheet B59300M1300, motor protection triple PTC sensors, 10/02, p.173 ([PDF](https://mm.digikey.com/Volume0/opasdata/d220001/medias/docus/727/B59300M.pdf)) | DIN 44082; rated response temperatures T_NTT 90-160 °C, including 145, 150, 155 ± 5 °C |
| R1 | Siemens, SIRIUS 3RN2 thermistor motor protection relay, device manual 10/2016, A5E34244868001A, §4.2 p.24-25 ([PDF](https://cache.industry.siemens.com/dl/files/602/109737602/att_900395/v1/manual_3RN2_thermistor_motor_protection_de-DE.pdf), German) | type A sensors per IEC 60947-8 / DIN 44081/44082; with 3 sensors in series the relay trips by T_NF + 3 K and resets at T_NF − 7 K (limits); sensors chosen by the motor maker for the maximum allowed motor temperature |
| R2 | Siemens, SIPROTEC 7SK80 manual, E50417-G1140-C344-A5 (11.2012): §2.9 thermal overload protection, p.155; Appendix A.8 settings, p.464 ([manualslib](https://www.manualslib.com/manual/1179658/Siemens-7sk80.html?page=464)) | a motor without external cooling at standstill loses heat more slowly, so the time constant is extended by Kτ; address 4308 "Kτ at STOP", range 0.2-100, **default 5.0**; Kτ = 1 for externally cooled motors |
| D1 | ABB, ACS350 user manual, parameter 3006 MOT THERM TIME, p.197 ([manualslib](https://www.manualslib.com/manual/1046489/Abb-Acs350.html?page=197)) | thermal time constant = time to 63 % of the nominal temperature; rule for NEMA motors: "Motor thermal time = 35 · t6", t6 = time the motor can run at 6 × rated current; 1050 s for a class 30 trip |
| D2 | SEW-EURODRIVE, MOVITRAC B, "List of faults (F00 – F113)", edition 01/24 ([page](https://download.sew-eurodrive.com/download/html/31960413/en-EN/14374155.html)) | fault 31 "TF/TH trip": motor too hot, TF sensor tripped; response "stop without inhibit"; measure "let the motor cool down and reset the fault" |

No vendor found for a small conveyor motor publishes its thermal time constants (M2's fields are blank; SEW, Siemens
and ABB catalogues searched). So τ_heat is derived from a drive vendor's rule (D1) and a peer motor's locked-rotor
time (M2), and τ_cool from a relay vendor's default (R2). Both are flagged in §6.

## 2. The motor

One SEW SF47 DRN80MK4 helical-worm gearmotor drives the belt (M1): 0.55 kW, 4-pole, 400 V star, thermal class
155(F), self-cooled (shaft fan). It carries a winding temperature sensor that reports °C (`MotorTemperature`) and
a PTC sensor set wired to the drive's thermistor input (assumed fit; SEW offers both: TF = PTC for the trip,
PK = PT1000 for the reading). The drive reports its measured motor current (`MotorCurrent`).

## 3. Equations

Symbols: T winding temperature (°C), T_amb ambient, L load as a fraction of rated load, I current (A), t machine
time.

1. **First-order heat balance** (thermal image, E2 Annex A form): C·dT/dt = P_loss − (T − T_amb)/R, so τ = R·C.
2. **Losses scale with load squared** (E1 §9.3.1: heating ∝ time × current²): P_loss = P_loss,rated · L², so the
   steady-state rise is ΔT_ss(L) = ΔT_rated · L². Treating **all** losses (iron, friction and fan too) as ∝ I² is a
   simplification: **assumed**.
3. **Two time constants** (E2 §6.4, R2): running τ = τ_heat; stopped (shaft fan stopped) τ = τ_cool > τ_heat, and
   the heat input is 0 (ΔT_ss = 0, the motor cools toward ambient).
4. **Exact solution between reports.** Load and running state are constant between reports, so
   T(t + Δ) = T_ss + (T(t) − T_ss)·e^(−Δ/τ), T_ss = T_amb + ΔT_ss(L). No Euler steps. Each run starts at the
   healthy steady state (no warm-up).
5. **Current ∝ load** (**assumed**): I = I_rated · L while running, 0 A while stopped. Real induction motors draw
   magnetising current at no load (M2: 0.856 A of 1.37 A rated, 62 %), so this understates the healthy current and
   overstates the jump. The same L feeds item 2, so P_loss ∝ I² stays consistent with the reported current.
6. **Sensor noise**: reported value = true value + N(0, sd), seeded; temperature and current separately. Same seed,
   same run.
7. **Trip rule**: on the first report whose **measured** temperature is ≥ the trip limit: fault code 31, run command
   false (D2: "stop without inhibit"). Once the coasting time has passed, Running and motor feedback go false and
   current reads 0 A. The fault code stays set; nothing restarts the motor (D2: a person resets it). Applying the
   PTC's limit to the PT1000 reading is a simplification: **assumed** (both sensors read the same winding
   temperature; a real PTC trips on its own resistance, R1).
8. **Overload** (the injected fault, hidden truth): from `overload_start`, L = `overload_multiple`. It never
   appears in a report.

## 4. Parameter table

| Name | Value | Unit | Status | Source |
|---|---|---|---|---|
| `rated_power` | 0.55 | kW | claim | M1 (rated load: L = 1 at this shaft power) |
| `rated_current` | 1.32 | A | claim | M1, 380-415 V star, 50 Hz |
| `thermal_class` | 155 (F) | °C | claim | M1; E1 Table 7 class 155(F) |
| `rated_temperature_rise` | 80 | K | assumed | rise at L = 1. M1 gives no rise. Bounds: E1 Table 7 item 1c allows 105 K for class F; 80 K is the class B limit, and M2 (a class F motor of the same size) states 80 K. |
| `ambient_temperature` | 25 | °C | assumed | indoor parcel hall; E1 §6.3 rates the motor up to 40 °C |
| `heating_time_constant` | 1050 (17.5) | s (min) | derived | D1: τ = 35 · t6. t6 taken as M2's cold locked-rotor time of 30 s, which is at 6.9 × rated current, so a lower bound (the I² rule of E1 §9.3.1 gives ≈ 40 s at 6 ×, τ ≈ 23 min). Peer motor, not M1. |
| `cooling_time_constant` | 5250 (87.5) | s (min) | derived | 5 × τ_heat: R2 default Kτ at STOP = 5.0 for a motor without external cooling. A relay default, not a measurement. |
| `ptc_rated_response` | 150 | °C | assumed | P1 offers 145/150/155 ± 5 °C; R1: the motor maker picks it. 150 chosen so R1's trip limit (T_NF + 3 K) stays below the class's 155 °C. |
| `trip_limit` | 150 | °C | assumed | = `ptc_rated_response` (itself assumed); R1: a 3-sensor chain trips by T_NF + 3 K = 153 °C at the latest |
| `healthy_load` | 0.7 | × rated | assumed | belt load in healthy running; a conveyor motor sized with margin (M1 service factor 1.15) |
| `overload_multiple` | 1.5 | × rated | assumed | e.g. a seizing roller; the level E1 §9.3.3 says the motor withstands for ≥ 2 min |
| `overload_start` | 5 | machine min | assumed | gives 5 healthy reports (0-4) before the step |
| `coasting_time` | 1 | s | assumed | belt and gearmotor run down after the run command drops (#78) |
| `temperature_noise` | 0.3 | °C | assumed | one sd. IEC 60751 class B tolerance is a bias, not noise, and is not modelled. |
| `current_noise` | 0.01 | A | assumed | one sd, about 1 % of rated current |
| `trip_fault_code` | 31 | – | claim | D2: SEW fault 31 "TF/TH trip". Differs from the existing scenario's 42. |
| `machine_time_per_report` | 60 | s | assumed | 1 report = 1 machine minute (60 × compression) |
| `report_spacing` | 1.0 | s wall clock | given | `simulate(period=1.0)` default in `embodiq/simulator.py` |

## 5. Derived checks (noise off)

**Healthy margin.** ΔT_ss(0.7) = 80 · 0.7² = 39.2 K, so T = 25 + 39.2 = **64.2 °C** vs trip 150 °C: **margin
85.8 K**. Even at rated load (L = 1), T = 105 °C (margin 45 K). With noise off, a load below 1.25 × rated never
trips (√(125/80) = 1.25); 1.25 × itself sits on the limit (steady state exactly 150 °C), so sensor noise trips
it. Measured with noise, seeds 0-19, 600 reports each: 1.15 × (the service factor) and 1.2 × never trip; 1.25 ×
trips on reports 93-110 (seed 0: 102); 1.3 × trips on reports 44-46 (seed 0: 46).

**Current.** Healthy 1.32 · 0.7 = **0.92 A**; overload 1.32 · 1.5 = **1.98 A** (+1.06 A, about 100 × the noise sd).

**Time to trip.** ΔT_ss(1.5) = 80 · 1.5² = 180 K (T_ss = 205 °C, above the limit). From the healthy rise 39.2 K to
the trip rise 125 K: t = τ_heat · ln((180 − 39.2)/(180 − 125)) = 17.5 · ln(140.8 / 55) = 17.5 · 0.940 =
**16.45 machine min**. Over 2 min, so consistent with E1 §9.3.3.

**Report by report** (report k at machine minute k and wall-clock second k; overload from minute 5):

| Report | Machine min since overload | Current (A) | Temperature (°C) | Moment |
|---|---|---|---|---|
| 0-4 | – | 0.92 | 64.2 | healthy |
| 5 | 0 | 1.98 | 64.2 | **current up** |
| 6 | 1 | 1.98 | 72.0 (+7.8) | **temperature rising** |
| 7-20 | 2-15 | 1.98 | 79.4 … 145.2 (+7.4 … +3.5 per report) | rising |
| 21 | 16 | 1.98 | 148.6 | last report below the limit |
| 22 | 17 | 1.98 | 151.7 | **fault code 31**, run command false |
| 23 | 18 | 0 | 150.3 | **Stopped** (coasting 1 s < 60 s, so one report later) |
| 24 … | 19 … | 0 | falls ≈ 1.4 K per report (τ_cool 87.5 min) | Faulted, Stopped |

- Rising temperature reports before the trip: reports 6-21 = **16** (≥ 5 needed).
- Wall clock, healthy → trip → Stopped: report 0 at 0 s, trip at **22 s**, Stopped at **23 s** (≤ 60 s needed;
  37 s spare for collector and dashboard latency).
- Noise cannot move the trip report: report 21 is 1.4 K below the limit and report 22 is 1.7 K above it (≥ 4.7 sd).
- If τ_heat were the 23 min upper reading (§4), the trip moves to report 27 and Stopped to 28 s: still inside 60 s.

**Closed-form checks for #80's tests.** Step to 1.5 × from healthy: the rise reaches 63 % of its change
(39.2 → 180 K) after τ_heat = 17.5 min, i.e. 153.2 °C, which is past the trip; a step test needs the trip off or a
smaller step (e.g. 0.7 → 1.0: 63 % point 90.0 °C at 17.5 min). After the trip: 63 % of the way from 151.7 °C to
25 °C (71.6 °C) after τ_cool = 87.5 min.

## 6. Not modelled and limits

- One thermal node. No hot spot: E1's resistance-method limits are winding averages; a real end-winding sensor
  reads hotter. No separate rotor, stator iron or frame.
- All losses ∝ L² and current ∝ L (§3 items 2 and 5, assumed). No magnetising current, no slip, no
  torque-speed curve, no gear losses.
- Both time constants come from rules and defaults (D1, R2) and a peer motor (M2), not from a measurement of M1.
  The 5× cooling factor is a relay's default setting.
- No ambient change, no current-based overload relay (IEC 60947-4-1 trip classes, out of scope in #78), no PTC
  resistance model: the trip compares the °C reading with the limit.
- Temperature noise and current noise sd are assumed; no sensor bias or quantisation.
- Real performance needs data from a real conveyor; nothing here is a measurement of a real machine.

## 7. Change log

- 41ffd28 (2026-11-28): equations, sources and parameter table. No model code or test used them yet.
- #80 (2026-11-28): table copied into `embodiq/simulator.py` as `MOTOR`, unchanged; first user is `MotorCurrent`
  (§3 items 5-6: `rated_current`, `healthy_load`, `current_noise`). No value or equation changed.
- #80 (2026-11-28): parameter `coast_down_time` renamed `coasting_time` (the glossary guard rejects "down" in code
  identifiers). Value 1 s and meaning unchanged.
- #81 (2026-11-28): `overheat` scenario implements §3 with the §4 values. No value or equation changed. Readings
  the doc left open, now fixed in code: report k is the state at machine minute k (k × `machine_time_per_report`);
  the load from report k holds until report k + 1; the trip is decided on report k's measured value, so the trip
  report still reads the running current (§5 table); from the trip report on, every interval cools with
  `cooling_time_constant` and no losses, the 1 s `coasting_time` included (as the §5 table does; coasting with
  τ_heat would change report 23 by < 0.1 K). Within one report MotorCurrent is written first (current, temperature,
  fault code, run command, motion), so the collector receives the current step no later than a temperature that
  noise alone pushes above the healthy reports on the overload's first report (41 of seeds 0-199 do that).
  Scenario settings: `overload_multiple`, `overload_start` only; the noise seed is threaded through
  `sample`/`update`/`conveyor`/`simulate` and `simulate --seed`.
- #82 (2026-11-28): `demo --conveyor-scenario overheat` (`embodiq/overheat_demo.py`) plays the scenario at
  `report_spacing` and prints four moments from the dashboard API. No value or equation changed. Two demo
  definitions, not model parameters: healthy reports are the reports before the overload's first report (report 5
  by default); "Temperature rising" is the first temperature report from the overload on above the healthy maximum
  plus a margin of 3 × `temperature_noise` = **0.9 °C**. The margin keeps sensor noise on the overload's first
  report (the 41-of-200-seeds case above) from counting as the rise in all but 1 of seeds 0-999 (seed 433, by
  0.001 K); there the within-report write order still keeps the current first. Seed 0, defaults: current up report 5 (+0 machine min), temperature rising report 6
  (+1), fault code report 22 (+17), Stopped report 23 (+18).
- #78 review (2026-11-28): the demo's moment definitions no longer use hidden truth (ADR 0001, model rule 2). The
  #82 entry's "healthy reports" (reports before the overload's first report) are gone. `find_moments` in
  `embodiq/overheat_demo.py` (also used by the seam-1 test) judges each report against reports received before it:
  "Motor current up" = first current report above every earlier current report + 3 × `current_noise` = **0.03 A**;
  "Temperature rising" = first temperature report above every temperature report received before the current-up
  report + 3 × `temperature_noise` = **0.9 °C**. Machine time is printed since the run began (report 0), not since
  the overload. No value or equation changed. Measured, defaults, seeds 0-999 (rows in write order): current up on
  report 5 for 979 seeds; 21 seeds show it earlier on healthy current noise alone (report 1: 18, 2: 2, 3: 1).
  Temperature rising on report 6 for 998 seeds (5: 1, 3: 1). Fault code report 22 and Stopped report 23 for all
  1000. Seed 0: reports 5, 6, 22, 23 (machine min +5, +6, +22, +23).
- #78 review (2026-11-28): settings are checked in one place, `simulator.check_settings` (typed `SettingsError`);
  the CLI and the demo rely on it. `overload_start` must now be above 0 (was ≥ 0), so report 0 is always healthy;
  the load-squared test starts its step at minute 1 instead of 0 (same reports 200-259, same expected values).
- #78 review (2026-11-28): wording only, to match the glossary and the code: "coast-down" → "coasting" (§3 item
  7, §5 table; parameter `coasting_time`), "normal running" → "healthy running" (§4 `healthy_load`). No value
  changed.
- #78 review (2026-11-28): `trip_limit` label derived → **assumed**: it equals `ptc_rated_response`, which is
  assumed, so nothing derives it. Value unchanged (150 °C).
- #78 review (2026-11-28): §5 "No load at or below 1.25 × rated ever trips" was false with noise (seed 0 trips at
  1.25 × on report 102). Restated with noise off (below 1.25 × never trips; 1.25 × sits on the limit) and with the
  measured trip reports for 1.15, 1.2, 1.25 and 1.3 × (seeds 0-19, 600 reports). No value or equation changed.
- #78 review (2026-11-28): both demo margins raised from 3 × to 6 × the sensor sd (one constant, `MARGIN_SDS` in
  `embodiq/overheat_demo.py`): "Motor current up" + **0.06 A**, "Temperature rising" + **1.8 °C**. Reason: at 3 ×,
  report 1 has one earlier report to compare with, so healthy noise passes with P(Z > 3/√2) ≈ 1.7 % (measured 18 of
  seeds 0-999 on report 1, 21 in all); at 6 ×, P(Z > 6/√2) ≈ 1e-5. Measured, defaults, seeds 0-999 (rows in write
  order): current up on report 5 and temperature rising on report 6 for all 1000 seeds; fault code 22 and Stopped
  23 for all 1000. No model value or equation changed.
