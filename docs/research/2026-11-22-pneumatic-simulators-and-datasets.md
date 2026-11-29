# Pneumatic simulators and datasets for the packaging cell

Research date: 2026-11-22. Public primary sources only: official docs, source repos, dataset landing pages, original papers and vendor datasheets. Two small archives were downloaded to read their documentation (DAMADICS benchmark definition and DABLib). Nothing else was installed or run. Vendor statements are marked as claims. "Unverified" means we could not confirm it from a primary source. This is not legal advice; check each licence with counsel before use.

Our target: pusher and sealer double-acting cylinders, 5/2 valves, one compressor and a shared header, PLC fault 104 (stroke timeout), per-cycle stroke time, reed/inductive end sensors, inlet and header pressure, cycle counts, over OPC UA and MQTT. Faults: **A** fitting/tube leak · **B** end sensor dead or shifted · **C** guide friction/wear · **D** compressor or shared-line pressure drop (fast or slow, two stations) · **E** valve sticking · **U** unknown.

Today `embodiq/packaging.py` computes stroke time as `healthy × (6.05 − 2.6) / (pressure − need)` and grows each fault as `(linear ramp)^1.5` over a fixed `ramp_hours`. Both the formula and the ramp are invented.

## Summary

- ❌ **No public dataset matches our cell.** We found no dataset with per-stroke time from a 5/2-valve cylinder, end-sensor faults (B) and a shared header. Every candidate below is an analogue.
- ✅ **The best real compressed-air data is MetroPT-3.** It comes from a metro train's air production unit: compressor, panel and reservoir pressures, motor current and valve signals. It has four real air-leak failures taken from maintenance reports. Licence CC BY 4.0 ([UCI](https://archive.ics.uci.edu/dataset/791/metropt+3+dataset)). MetroPT-2 adds one more air leak ([Zenodo](https://zenodo.org/records/7766691)). ⚠️ The data is unlabelled except for the failure windows, and four events is a small number.
- ✅ **The best per-cycle, graded-fault data is UCI Hydraulic.** It has 2,205 cycles of 60 s. Valve switching lag runs 100/90/80/73 %, which is an analogue of E. Internal pump leakage runs 0/1/2 (analogue of A), and accumulator pressure runs 130→90 bar (analogue of D). CC BY 4.0 ([UCI](https://archive.ics.uci.edu/dataset/447/condition+monitoring+of+hydraulic+systems)). ⚠️ It is hydraulic, not pneumatic.
- ⚠️ **The closest machine type is the Genesis demonstrator:** a pick-and-place unit with a pneumatic gripper, read over OPC DA every 50 ms. One run has "air pressure reduced over time" (D, gradual). The licence is **CC BY-NC-SA 4.0**, a non-commercial licence ([Kaggle API metadata](https://www.kaggle.com/api/v1/datasets/view/inIT-OWL/genesis-demonstrator-data-for-machine-learning)).
- ✅ **Mixed fault speeds exist in real testbed data.** SKAB injects one fault with five time profiles (sharp, linear, step, impulse, exponential) ([data README](https://raw.githubusercontent.com/waico/SKAB/master/data/README.md)). DAMADICS defines both abrupt and incipient modes for 19 actuator faults ([DABLib](https://iair.mchtr.pw.edu.pl/Damadics)).
- ✅ **The best physics grounding is open and small.** ProgPy's `PneumaticValve` has leak areas, friction and spring wear as *states*, each with a wear *rate* ([docs](https://nasa.github.io/progpy/api_ref/progpy/IncludedModels.html)). NASA validated this model family on a physical leak-injection testbed, using measured open and close times ([Kulkarni et al. 2017](https://pmc.ncbi.nlm.nih.gov/articles/PMC7398137)). Open and close times are the direct analogue of our stroke time.
- ⚠️ **Simulators:** no free tool ships a ready 5/2-valve + double-acting cylinder + fault-injection model.
  - Modelon's Pneumatics Library has the components, but it is commercial.
  - Simscape has gas actuator blocks, but its fault-ready Fluids blocks are liquid only (R2026b).
  - Hopsan's pneumatic library has no cylinder or directional valve.
  - The Modelica Standard Library (MSL) has generic gas volumes and valves only.
- ➡️ **Recommendation:** write our own small Python model from published, validated equations: ISO 6358 valve flow, two-chamber cylinder, friction, a sensor switch point and a header with a compressor. Take the parameters from vendor datasheets. Model each fault as a physical parameter with a *random* wear rate. Benchmark detectors on MetroPT-3, UCI Hydraulic and SKAB before any pilot data exists.

## Comparison

Fault coverage: ✅ direct or close analogue · ◐ weak analogue · — none. "Offline" means it can run with no runtime internet after a one-time download (ADR 0005).

### Simulators and digital twins

| Candidate | What it models | A | B | C | D | E | U | Fault speed | Validation evidence | Licence / cost | Offline | Effort to reach our OPC UA/MQTT |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| **Own Python model from published equations** (ISO 6358 flow, two-chamber ODE) | Whatever we write. Equations from [Beater & Clauss 2003](https://modelica.org/events/Conference2003/papers/h03_pneumatic_Beater.pdf), [Richer & Hurmuzlu 2000](https://scilit.com/publications/cff8fe53cdf0ad3fc73f7566f8109663), [ISO 6358-1](https://www.iso.org/standard/56612.html) | ✅ | ✅ | ✅ | ✅ | ✅ | ◐ | Any; wear rate is a parameter | Equations validated in the cited papers; *our* parameters are not | Ours. ISO 6358 text is paid | ✅ | Low. Same process as today's simulator |
| **NASA ProgPy `PneumaticValve`** | Pneumatically actuated valve: piston, two ports, 3 leak areas, spring, friction; 5 failure events ([docs](https://nasa.github.io/progpy/api_ref/progpy/IncludedModels.html)) | ✅ | — | ✅ | ◐ (supply pressure is an input) | ◐ | — | Wear rates are states (`wb, wi, wt, wk, wr`) | Model family partly validated on a leak-injection testbed ([Kulkarni 2017](https://pmc.ncbi.nlm.nih.gov/articles/PMC7398137)) | NOSA 1.3 (see [models note](2026-11-19-industrial-diagnosis-models.md)) | ✅ pure Python | Low. Import as a reference or a dependency |
| **OpenModelica + Modelica Standard Library** | Generic fluid: `SweptVolume` piston chamber ([docs](https://doc.modelica.org/Modelica%204.0.0/Resources/helpDymola/Modelica_Fluid_Machines.html)), `ValveCompressible` choked gas flow ([docs](https://doc.modelica.org/Modelica%204.0.0/Resources/helpDymola/Modelica_Fluid_Valves.html)). No pneumatic cylinder or 5/2 valve | ◐ | — | ◐ | ✅ | ◐ | — | Any, by input signals | Library-level only | MSL BSD-3 ([repo](https://github.com/modelica/ModelicaStandardLibrary)). OpenModelica AGPL-3 or OSMC-PL; runtime also BSD ([runtime text](https://openmodelica.org/osmc-pl/osmc-pl-1.8-runtime.txt)) | ✅ | High. Build the components, export a co-simulation FMU, step it with FMPy (BSD-2, [repo](https://github.com/CATIA-Systems/FMPy)) |
| **Modelon Pneumatics Library** (Dymola / Modelon Impact) | Cylinders with cushioning, directional valves with first-order spool dynamics, lines, fittings, nozzles, volumes, sensors ([product deck](https://modelon.com/wp-content/uploads/2022/07/PL-2021.2-2.11-ProductPresentation.pdf)) | ✅ | — | ◐ | ✅ | ◐ | — | Any | Ancestor PneuLib: "excellent correlation" for line pressure drop in lab tests ([Beater & Clauss 2003](https://modelica.org/events/Conference2003/papers/h03_pneumatic_Beater.pdf)). Current library: vendor claim | Commercial. Price unverified | ✅ (unverified licence-server need) | High. Same FMU route; FMI shown in a vendor example |
| **MATLAB Simscape (Foundation + Fluids)** | Gas `Double-Acting Actuator (G)` since R2023b ([ref](https://www.mathworks.com/help/hydro/ref/doubleactingactuatorg.html)). "Pneumatic Actuation Circuit" example with a 4-way spool valve ([example](https://au.mathworks.com/help/simscape/ug/pneumatic-actuation-circuit.html)) | ✅ | — | ◐ | ✅ | ◐ | — | Timed or conditional fault triggers ([faults](https://www.mathworks.com/help/simscape/ug/about-simscape-faults.html)) | MathWorks product. No pneumatic validation found | Commercial. Price not checked | ✅ after FMU export | High. Standalone FMU needs Simulink Compiler; a variable-step FMU needs MATLAB Runtime ([docs](https://www.mathworks.com/help/slcompiler/create-standalone-fmus.html)) |
| **Hopsan** (Linköping Univ.) | Fluid power. Pneumatic set: orifice, volume, machine, sources, sensors only ([repo tree](https://github.com/Hopsan/hopsan/tree/master/componentLibraries/defaultLibrary/Pneumatic)) | ◐ | — | — | ◐ | — | — | Any | Academic tool. No pneumatic validation found | Core Apache-2.0, GUI GPL-3.0 ([repo](https://github.com/Hopsan/hopsan)) | ✅ | High. Write a cylinder and a 5/2 valve in C++; FMU export or CLI |
| **DAMADICS DABLib** (Simulink) | Industrial control valve + pneumatic diaphragm servo-motor + positioner, 19 faults ([site](https://iair.mchtr.pw.edu.pl/Damadics)) | ✅ f5, f9, f10 | ◐ f13–f15 (sensor faults) | ✅ f4, f8 | ✅ f16 supply-pressure drop | ✅ f4 | — | Abrupt and incipient modes | Built around 3 real actuators at Lublin Sugar Factory ([paper](https://doi.org/10.1016/j.conengprac.2005.06.015)) | Licence not stated (unverified). Needs MATLAB/Simulink; written for "Matlab 5.2 / Simulink 2.2 or higher" (DABLib.pdf) | ✅ | Medium–high. Opening 2002 `.mdl` files in current MATLAB is unverified |
| **Factory I/O** | 3D kinematic scenes. Has a "Pusher" part ([parts](https://docs.factoryio.com/manual/parts/)). No air physics | — | ◐ forced tags | — | — | — | — | Manual | None for physics | Commercial; licence activated by share code ([help](https://factoryio.helpscoutdocs.com/article/41-migrating-from-old-cloud-license-files)). Price unverified | ⚠️ unverified | Medium. Has an "OPC Client DA/UA" driver ([drivers](https://docs.factoryio.com/manual/drivers/)); no MQTT listed |
| **OpenPLC Runtime v4** | Real IEC 61131-3 PLC logic (e.g. the 104 timeout) | — | — | — | — | — | — | — | — | GPL-3 or commercial ([repo](https://github.com/Autonomy-Logic/openplc-runtime)). v3 is end-of-life ([v3](https://github.com/thiagoralves/OpenPLC_v3)) | ✅ | Medium. OPC UA plugin file present; features unverified |
| **CODESYS Control Win SL** | Real soft-PLC with an OPC UA server | — | — | — | — | — | — | — | — | Demo mode 2 h, then manual restart; full licence paid ([FAQ](https://store.codesys.com/en/frequently-asked-questions-faq), [OPC UA SL](https://store.codesys.com/en/codesys-opc-ua-server-sl.html)) | ✅ | Medium. Windows only |
| **Festo FluidSIM** | Training simulator for pneumatic circuits | ◐ | — | — | ◐ | — | — | Manual | Vendor teaching tool | Subscription; price after sign-in ([AppWorld](https://www.festo.com/appworld/fluidsim-365-1-year-subscription.html)) | ✅ Windows version | High. No streaming API found (unverified) |

### Real (and challenge) datasets

| Dataset | System | A | B | C | D | E | U | Fault speed | Labels / realism | Licence | Offline | Effort |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| **MetroPT-3** ([UCI](https://archive.ics.uci.edu/dataset/791/metropt+3+dataset)) | Metro train air production unit: TP2 compressor, TP3 panel, reservoir, H1/DV pressure drops, motor current, oil temperature, 8 digital signals; Feb–Aug 2020, ~1.5 M rows | ✅ air leak | — | — | ✅ (compressor/header side) | — | — | Real; failure windows of 4.5 h to ~2 days | Real fleet. 4 failure windows from maintenance reports; otherwise unlabelled. Sampling stated as both 1 Hz and 0.1 Hz | CC BY 4.0 | ✅ CSV 208 MB | Low. Replay rows to OPC UA/MQTT |
| **MetroPT-2** ([Zenodo](https://zenodo.org/records/7766691)) | Same kind of unit, 2022, 1 Hz, adds GPS | ✅ 1 air leak | — | — | ✅ | — | ◐ oil leak | Real | 2 failures | CC BY 4.0 | ✅ 2.9 GB | Low |
| **UCI Hydraulic** ([UCI](https://archive.ics.uci.edu/dataset/447/condition+monitoring+of+hydraulic+systems)) | Hydraulic test rig: PS1–6 at 100 Hz, flows, temperatures, vibration, motor power | ◐ pump internal leak | — | — | ◐ accumulator pressure | ✅ valve switching lag | — | Graded severity, constant within each cycle; `stable` flag | Real rig, designed experiment | CC BY 4.0 | ✅ | Low. Already per cycle, like our strokes |
| **SKAB** ([repo](https://github.com/waico/SKAB)) | Water loop: pump, motor, 2 valves; 8 channels | ◐ simulated fluid leaks (other/1–4) | — | — | ◐ | ✅ valve1/valve2 closing | — | ✅ Mixed: sharp, linear, step, impulse, exponential, slow, sudden ([data README](https://raw.githubusercontent.com/waico/SKAB/master/data/README.md)) | Real testbed (now under repair); point labels plus changepoint labels; leaderboard | GPL-3.0 | ✅ | Low |
| **Genesis demonstrator** ([Kaggle metadata](https://www.kaggle.com/api/v1/datasets/view/inIT-OWL/genesis-demonstrator-data-for-machine-learning)) | Pick-and-place with a pneumatic gripper and an air tank, PLC, OPC DA, 50 ms | — | — | ✅ linear drive jammed/impaired | ✅ "air pressure was reduced over time" | — | — | Gradual (pressure, drive) plus labelled jam events | Real demonstrator; 1 labelled anomaly type; pressure and drive runs unlabelled | **CC BY-NC-SA 4.0** | ✅ 3.9 MB | Low |
| **DAMADICS Lublin data** ([site](https://iair.mchtr.pw.edu.pl/Damadics)) | 3 real pneumatic valve actuators, sugar factory, 27 Oct–23 Nov 2001, daily files | ✅ | ◐ | ✅ | ✅ | ✅ | — | Natural and artificially generated faults | Fault report is in the definition file; labelling per file unverified | Not stated (unverified) | ✅ | Medium |
| **PHME 2021 challenge** ([repo](https://github.com/PHME-Datachallenge/Data-Challenge-2021)) | Real CSEM production line: SCARA robot, vacuum gripper, pneumatic fuse feeder, >50 signals | ✅ feeder pressure leak ([paper list](https://papers.phmsociety.org/index.php/phme/article/view/3040)) | — | — | ◐ | — | ✅ held-out classes in refinement set | Injected; per-experiment | Real testbed; few experiments per class | **CC BY-NC-SA 4.0**; password needs challenge registration | ✅ | Medium |
| **PHMAP 2023 challenge** ([page](https://data.phmsociety.org/?p=2215)) | JAXA propulsion simulator (water, 4 solenoid valves, 8 pressure sensors, 1 kHz) | — | — | — | — | ✅ valve opening 0–<100 % | ✅ "unknown anomalies" in test set | Static per run | **Simulated**, not real | Terms unverified | ✅ | Medium |
| **PRONTO** ([Zenodo](https://zenodo.org/records/1341583)) | Cranfield multiphase (air + water) flow rig, 1 Hz process data + 5–10 kHz | ✅ air-line leak, stepwise opening | — | — | ✅ air-line blockage | — | — | Gradual, stepwise valve positions (tech report) | Real rig | CC BY 4.0 | ✅ 1.7 GB | Medium. Not a cylinder |
| **MIMII (valve)** ([Zenodo](https://zenodo.org/records/3384388)) | Audio of solenoid valves opening and closing ([paper](https://ar5iv.labs.arxiv.org/html/1909.09347)) | — | — | — | — | ◐ contamination | — | Static | Real recordings; audio only | CC BY-SA 4.0 | ✅ | ❌ Wrong modality for our signals |
| **IDMT-ISA-Compressed-Air** ([Zenodo](https://zenodo.org/records/7551606)) | Audio of vent and tube leaks in a compressed-air network | ◐ | — | — | — | — | — | Static | Real lab recordings | **CC BY-NC-ND 4.0** | ✅ | ❌ Audio only |
| **NASA PCoE repository** ([list](https://www.nasa.gov/intelligent-systems-division/discovery-and-systems-health/pcoe/pcoe-data-set-repository/)) | 21 sets: batteries, bearings, turbofan, etc. | — | — | — | — | — | — | — | — | Use at own risk | — | ❌ No pneumatic set listed. The NASA valve-testbed data is not listed (unverified whether released) |

## Notes per candidate

**ProgPy `PneumaticValve` (strongest physics anchor).**
- What it is: states include leak areas `Aeb, Aet, Ai`, spring `k` and friction `r`. Their wear rates `wb, wi, wt, wk, wr` are also states in the `WithWear` variant ([docs](https://nasa.github.io/progpy/api_ref/progpy/IncludedModels.html)).
- Why it fits:
  - Fault speed becomes a sampled rate, not a hard-coded ramp. This meets the owner's rule.
  - Its validation used measured open and close times. Nominal open and close times were tuned to about 3.5 s. Leaks were injected through proportional valves opened 1 % per cycle ([Kulkarni 2017](https://pmc.ncbi.nlm.nih.gov/articles/PMC7398137)).
- Validation result: relative accuracy of end-of-life prediction was 84–98 % across four leak types. Friction and spring faults were *not* validated, because "they cannot easily be injected" (same paper).
- Gaps:
  - It models a spring-return process valve, not a 5/2 valve and a double-acting cylinder.
  - Flow uses Perry's orifice equations, not ISO 6358.
  - It has no end sensors and no shared header.
  - The docs have small inconsistencies, such as event counts and the reference year.

**ISO 6358 and vendor datasheets (parameter source).**
- What it is: ISO 6358-1:2013 defines component flow by sonic conductance C, critical pressure ratio b, subsonic index m and cracking pressure ([ISO](https://www.iso.org/standard/56612.html); parameter list from [Amd 1 sample](https://cdn.standards.iteh.ai/samples/75902/e479c169acca454cafb2218e5e55261e/ISO-6358-1-2013-Amd-1-2020.pdf)).
- Why it fits: vendors publish C and b per valve. Example: SMC lists the SY3000 at C ≈ 1.1 dm³/(s·bar), b ≈ 0.30 ([SMC catalog](https://www.smcworld.com/webcatalog/en-vn/series/SY-5-E)). Sources disagree slightly: one SMC PDF gives b = 0.28. Beater & Clauss built PneuLib's nozzle model on ISO 6358 ([paper](https://modelica.org/events/Conference2003/papers/h03_pneumatic_Beater.pdf)).
- Result: every flow parameter in our model can carry a datasheet citation instead of an invented number.

**DAMADICS.** It is a real benchmark, but for a *process control valve* with a pneumatic diaphragm actuator, not a cylinder.
- Contents ([site](https://iair.mchtr.pw.edu.pl/Damadics)): 19 named faults (DABLib.pdf, Table 3), a Simulink library, and 28 days of real data from 2001.
- Close matches:
  - f4: increased valve or bushing friction (C/E).
  - f5, f9, f10: external leakage, housing tightness, diaphragm perforation (A).
  - f13 and f14: rod displacement sensor and pressure sensor faults (B analogue).
  - f16: positioner supply pressure drop (D).
- The definition file says "Analytical model of actuator is not available" to FDI methods. Only abrupt and incipient modes exist, one fault at a time.
- Licence: no terms are stated on the site or in the files we read.

**MetroPT-3.** It is real compressed air, but on the *supply* side.
- Air leaks are visible in compressor, panel and reservoir pressure and in motor current. This is the D side of our cell (compressor and header).
- It has no per-stroke cylinder data. Only 4 labelled windows exist, so any recall figure has wide uncertainty.
- Use it to test early warning on a shared header, not for station-level diagnosis.

**UCI Hydraulic.**
- Strength: it is the only public set where *severity* is graded per cycle across four components at once. That makes it a good test of "confidence ≠ coverage" with multiple faults present together.
- Gaps: it is hydraulic oil, not compressed air. Conditions are held constant within each cycle, so it says nothing about the speed of degradation.

**SKAB.** It is the best source for testing a detector on **sudden vs gradual** onset. The same physical fault, rotor imbalance, is applied with 5 time profiles. Point labels and changepoint labels are separate. The leaderboard gives baselines, from a null detector up to F1 0.78 for Conv-AE ([repo](https://github.com/waico/SKAB)). Its valves are manual flow restrictions, not 5/2 solenoids.

**Genesis demonstrator.** This is the closest *cell type*: a PLC sequence, pneumatic actuation, OPC data at 50 ms, and a slow pressure loss.
- Gaps: the pressure and drive runs are unlabelled, and "only one type of anomaly was simulated" for the labelled run.
- ⚠️ Licence: CC BY-NC-SA 4.0. Benchmarking inside a company may count as commercial use. Check before use.

**Simscape.**
- The gas actuator blocks are physical. Faults can be triggered at a time or on a condition, and can stay latched ([faults](https://www.mathworks.com/help/simscape/ug/about-simscape-faults.html)).
- ❌ The R2026b list of Fluids blocks with built-in faults has only isothermal-liquid and thermal-liquid valves, pumps and motors. It has **no gas blocks** ([list](https://www.mathworks.com/help/hydro/ug/fluids-blocks-that-support-fault-modeling.html)). Pneumatic faults would need parameter changes, such as a varying restriction area.

**Modelica.**
- MSL `ValveCompressible` follows IEC 534/ISA S.75. Its `leakageOpening` only helps the solver; it does not model a leak ([docs](https://doc.modelica.org/Modelica%204.0.0/Resources/helpDymola/Modelica_Fluid_Valves.html)).
- `SweptVolume` neglects losses ([docs](https://doc.modelica.org/Modelica%204.0.0/Resources/helpDymola/Modelica_Fluid_Machines.html)).
- A 2024-era MDPI paper reportedly states there is "no native library for Pneumatics in OpenModelica" ([MDPI](https://www.mdpi.com/2813-4648/3/2/11)). Unverified: the page returned 403, so we saw only the search snippet.

**PLC and scene tools (Factory I/O, OpenPLC, CODESYS).**
- None of them models air physics.
- Their value: real PLC logic for the 104 timeout, and a real OPC UA server address space. A physics model (our own or an FMU) would drive their inputs.
- Factory I/O failure injection ("open circuit": tag forced to 0) is described only in a third-party copy of the user guide. Unverified.

**Not usable or not found.**
- No public labelled dataset from a pneumatic *cylinder* rig. Two papers have rigs but no confirmed data release: parallel-cylinder leak diagnosis ([Electronics 2023](https://doi.org/10.3390/electronics12153261)) and exergy-based diagnosis ([ResearchGate](https://www.researchgate.net/publication/376415520_Low-cost_Fault_Diagnosis_of_Pneumatic_Systems_with_Exergy_and_Machine_Learning_Concept_Verification_and_Interpretation)).
- No dataset with reed/inductive end-sensor faults (B).
- The NASA valve-testbed data is not in the PCoE repository list.
- The "One Year Industrial Component Degradation" set is a packaging machine (OCME shrink-wrapper blade, CC BY-SA 3.0, [Kaggle metadata](https://www.kaggle.com/api/v1/datasets/view/inIT-OWL/one-year-industrial-component-degradation)), but it is not pneumatic.

## Recommendation (a): simulator path

*Recommendation, not fact. The owner decides.*

1. **Write a per-stroke physics model in Python.** Keep it in the existing simulator process, which already uses `asyncua` and `paho-mqtt`. Per station:
   - two cylinder chambers (ideal gas, polytropic);
   - 5/2 valve flow by ISO 6358 (C, b from the valve datasheet);
   - a spool delay;
   - piston motion with viscous plus Coulomb friction;
   - end stops;
   - an end-sensor switch point with hysteresis on piston position.

   For the cell: one header volume, a compressor with pressure-switch control, and line restrictions to each station. Take the equation forms from [Beater & Clauss 2003](https://modelica.org/events/Conference2003/papers/h03_pneumatic_Beater.pdf), [Richer & Hurmuzlu 2000](https://scilit.com/publications/cff8fe53cdf0ad3fc73f7566f8109663) and ProgPy `PneumaticValve`.
2. **Cite a source for every parameter.** Use valve C and b, cylinder bore and stroke, sensor hysteresis and compressor flow from named catalogs. Mark any parameter without a source as assumed.
3. **Make each fault a physical quantity:**
   - A = leak orifice area;
   - B = sensor stuck, or switch-point offset in mm;
   - C = friction coefficient;
   - D = compressor capacity loss, or header leak area;
   - E = spool breakaway force or delay.
4. **Do not hard-code fault speed.** Copy ProgPy's pattern: wear rate is a state drawn per run from a wide distribution that covers step, linear, accelerating and intermittent (SKAB's profiles are a real precedent). Record the drawn rate only in the ground-truth file, never in the observations.
5. **Check the model against known behaviour before trusting it.** Example: does stroke time vs supply pressure match the vendor's published response or sizing data? Unverified that such curves exist for our chosen parts.
6. **Optional, later:** port the same model to OpenModelica, export an FMU and step it with FMPy. Do this only if a second, independent implementation is wanted as a cross-check. Simscape or Modelon would need paid licences.

## Recommendation (b): real-data benchmark path

*Recommendation, not fact.*

1. **MetroPT-3 (CC BY 4.0):** shared-header early warning (D and A, supply side). Baselines: a fixed pressure threshold, rolling z-score, and compressor duty-cycle change. Split by time; the four failures are the only positives.
2. **UCI Hydraulic (CC BY 4.0):** per-cycle diagnosis and severity with several faults present at once. Baselines: per-cycle statistics plus logistic regression or k-NN. Split by time, not by random cycles, so no information leaks across the split.
3. **SKAB (GPL-3.0, data use only):** sudden vs gradual detection and changepoint timing. Use its leaderboard as the baseline bar.
4. **Unknown-fault handling (U):** PHME 2021 held-out classes (needs registration and NC licence approval) or PHMAP 2023 (simulated; check its terms).
5. **Genesis:** only if counsel clears CC BY-NC-SA for internal benchmarking.

Replay each dataset through our OPC UA/MQTT path at its recorded rate. That tests the full pipeline, not only the model.

## What these paths cannot prove

- **No dataset is our packaging cell.** None has per-stroke time from a 5/2-valve cylinder, end-sensor faults (B), or two stations on one header. Good scores show that a method *can* detect the analogous physics. They do not show that it works on our cell.
- **The simulator is still a model.** Datasheet parameters and published equations make it physically grounded, but it is not validated *for our parts*. Seals, tube lengths and real friction vary. ProgPy's own friction and spring paths were never validated on hardware.
- **Fault speed in real plants is unknown to us.** A sampled wear rate avoids one invented ramp, but the distribution itself is an assumption until pilot data exists.
- **Small labelled sets.** MetroPT has 4 or 2 failures, and PHME has 3–4 experiments per class. Confidence intervals will be wide; report them.
- **Unknown faults** in challenge sets are the organisers' unknowns, not the plant's.
- **Real performance needs pilot data** from the target cell: healthy baseline, natural faults, and engineer-confirmed causes.
