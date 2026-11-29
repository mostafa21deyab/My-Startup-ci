# Unlisted faults and usage-driven wear for the packaging cell

Research date: 2026-11-23, for issue #62 Track 1. Sources are primary: vendor operating instructions, trouble-check sheets and catalogs (Festo, SMC, Parker, Metalwork, Freudenberg, Trelleborg), ISO free previews, and peer-reviewed or conference papers. Vendor statements are marked **claim**. **Derived** means our own arithmetic from cited numbers. **Assumed** means no source was found. **Unverified** means we saw the value only in a snippet or secondary copy, or could not open the source. Paywalled clauses are named.

This note goes one level deeper than [the simulator parameters note](2026-11-22-simulator-parameters-and-wear-ranges.md). That note gives the part set, the equations, and the fact that no measured wear growth curve exists. It is not repeated here. This note answers two new questions:

1. Which real faults exist outside A–E?
2. How can wear speed follow from usage and operating conditions, not from a typed-in time ramp?

Known causes today: **A** fitting/tube leak, **B** end sensor dead or shifted, **C** guide friction/wear, **D** compressor or shared-line pressure drop, **E** valve sticking. Terms follow [GLOSSARY.md](../GLOSSARY.md): an *unlisted fault* is an injected fault whose cause is not on the known cause list.

## Summary

- ✅ **Vendor fault tables name several real faults outside A–E.** The clearest are:
  - flow control (speed controller) mis-set or drifting;
  - filter element clogging;
  - wrong end-position cushioning;
  - clogged exhaust silencer;
  - piston-seal bypass (internal leak);
  - regulator drift.

  Sources: Festo DSBC fault table, SMC trouble-check sheets and SMC manuals.
- ✅ **ISO 19973 defines usage-based life.**
  - Life is counted in cycles (or km for cylinders).
  - A unit fails when the 3-point moving average of a measured value first crosses a threshold.
  - B10 comes from a 2-parameter Weibull fit.
  - Test conditions: 6.3 bar, 23 ± 10 °C, 5 µm filtration, **no lubrication**, at least 7 units.
- ⚠️ **Most failure thresholds are paywalled.** Only the valve threshold is open: off-time > **2.5 × catalog**.
  - The cylinder clauses (leakage, minimum working pressure, maximum stroke time) are in ISO 19973-3 §8. They are not in the preview.
  - The often-quoted 12 dm³/h cylinder leak limit stays unverified.
- ✅ **One paper gives usable stress exponents for cylinder life.** Kang et al. 2008 fit Weibull β = 3.37 and a log-linear life model:
  - life ∝ load^−1.70 · pressure^−1.06;
  - B10 = 1.85 × 10⁷ cycles at 1.9 kg and 6.3 bar.

  ⚠️ Stage-1 data only (5 of 9 test cells). The cylinder bore is not stated in the text we read.
- ⚠️ **Temperature, lubrication and air quality have only rules or bounds, not curves.**
  - Temperature: +10 °C doubles the ageing reaction rate (Freudenberg claim). Parker rates elastomer limits as 1,000 h of continuous service.
  - Lubrication and air quality: Festo and SMC state limits, but give no life factor.
- ❌ **No vendor publishes a life derating table** for speed, side load, pressure or temperature. Festo, SMC and Emerson give B10 values only on request or behind bot walls. Metalwork publishes a full B10d table (claim).
- ➡️ **The ISO end-of-life points are small on our signals (derived).**
  - Valve: a valve at the ISO valve limit adds at most ~29 ms to a 300–400 ms stroke.
  - Cylinder leak: a cylinder at the quoted 12 dm³/h limit leaks ~0.3 % of the cell's air use.
  - So "failed by the standard" comes long before today's PLC timeout at 1000 ms.
- ➡️ **Calendar life at our duty (arithmetic, not a source).** At 20–30 strokes/min and 16 h/day:
  - a cylinder at Kang's B10 lasts about 2.6–3.9 years;
  - the same cylinder with a 5 kg load lasts about 0.5–0.7 years;
  - a valve at the ISO 13849 default B10D of 20 M lasts about 2.8–4.2 years;
  - a generic reed at its minimum 2 M operations lasts about 0.3–0.4 years.

  All use 250 working days per year.

## Source keys

| Key | Source |
|---|---|
| FD | [Festo DSBC operating instruction 8189606, 2023-11 (RS-hosted copy)](https://docs.rs-online.com/f65d/A700000014065621.pdf) |
| FT | [Festo Technical information, catalog 2009/07, pp. P-1438 to P-1443](https://ftp.festo.com/Public/PNEUMATIC/SOFTWARE_SERVICE/Documentation/2022/EN/TECHINFO_EN.PDF) |
| SB1, SB2, SB3 | SMC Trouble Check Sheets: [b01 "Does not operate"](https://www.smcworld.com/support/faq/en/pdf/guide/b01-en.pdf), [b02 "Unstable speed"](https://www.smcworld.com/support/faq/en/pdf/guide/b02-en.pdf), [b03 "External leakage"](https://www.smcworld.com/support/faq/en/pdf/guide/b03-en.pdf) |
| SAS | [SMC AS speed controller manual AS*-OMA0069](https://smcworld.com/upfiles/manual/en-jp/files/ASx-OMA0069.pdf) |
| SAN | [SMC AN silencer manual AMX-OM-D023](https://smcworld.com/upfiles/manual/en-jp/files/AMX-OM-D023.pdf) |
| SAF | [SMC AFF/AM/AMD filter manual AMX-OMZ0092](https://smcworld.com/upfiles/manual/en-jp/files/AMX-OMZ0092.pdf) |
| SAR | [SMC AR regulator manual AR-OMY0028](https://smcworld.com/upfiles/manual/en-jp/files/ARx-OMY0028.pdf) |
| SSY | [SMC SY3000/5000 instruction manual SY-TFP49](https://www.smcworld.com/upfiles/etc/international/imm/SY-TFP49_SY3000_5000_.pdf) |
| SSW | [SMC auto switch manual D-※S-OMK0010 (D-M9 family, not D-A93)](https://partbuilder.smcpneumatics.com/manuals/D-xS-OMK0010-E.pdf) |
| I1 | [ISO 19973-1:2015 preview](https://cdn.standards.iteh.ai/samples/62570/0e6a63a95c964118b0722e80c53f2ef6/ISO-19973-1-2015.pdf) |
| I2 | [ISO 19973-2:2015 preview](https://cdn.standards.iteh.ai/samples/62571/f144a397bd934e09aabbaec01b27a7f6/ISO-19973-2-2015.pdf) |
| I2A | [ISO 19973-2:2015/Amd 1:2019 preview](https://cdn.standards.iteh.ai/samples/70981/bcf7648f60a94e1c962074f427051047/ISO-19973-2-2015-Amd-1-2019.pdf) |
| I3 | [ISO 19973-3:2015 preview](https://cdn.standards.iteh.ai/samples/62572/e1f43c013c96424da953c66a15f465ce/ISO-19973-3-2015.pdf) |
| I5 | [ISO 19973-5:2015 preview](https://cdn.standards.iteh.ai/samples/54827/13c45670b5f1454fa7635569a345de39/ISO-19973-5-2015.pdf) |
| I10099 | ISO 10099:2001 (French preview, as used in the earlier note), Table 1 and clauses 5–6 |
| KANG | [Kang, Kim, Yoo, "Accelerated life test of pneumatic cylinder using two-way factorial design", KSME Autumn Conf. 2008, pp. 1303–1307](https://koreascience.kr/article/CFKO200810335359651.pdf) (Korean; tables in English units) |
| CZ | [Chen, Zio et al., "Accelerated life test for reliability evaluation of pneumatic cylinders", IEEE Access 6:75062, 2018 (open HAL copy)](https://hal.science/hal-01989189/document) |
| MW | [Metalwork, "Product reliability B10d" page](https://www.metalwork.it/componenti-pneumatici/Product-reliability-b10d-0066032.html) |
| PO | [Parker O-Ring Handbook ORD 5700 (university-hosted copy)](https://mfc.arizona.edu/sites/default/files/2022-02/parker_o-ring_handbook.pdf) |
| FR | [Freudenberg Sealing Technologies press release on lifetime prediction, 2020](https://fst.com/news-stories/press-releases/2020/freudenberg-lifetimepredictions-press) |
| TB | [Castleman (Trelleborg), "Building cylinders for long life", Power & Motion, 2009](https://powermotiontech.com/technologies/cylinders-actuators/article/21883890/building-cylinders-for-long-life) (trade magazine, vendor author) |
| KE | [Kumar & Elen, Polymers 17:3198, 2025 (PMC)](https://pmc.ncbi.nlm.nih.gov/articles/PMC12694298/) |
| AC | [Atlas Copco Compressed Air Manual, 9th ed., p.73](https://atlascopco.com/content/dam/atlas-copco/local-countries/australia/documents/Compressed-Air-Manual-9th-edition_compressed.pdf) |

## Q1. Unlisted faults

### What the vendors list

The "Symptom" column is our engineering reasoning about a meter-out circuit, not vendor text. "Distinct?" compares the fault with A–E on today's signals: stroke time, end sensors, valve command, pusher inlet pressure and header pressure.

| # | Fault | Vendor text (claim) | Symptom on signals (reasoning) | Onset | How it differs from A–E | Distinct? |
|---|---|---|---|---|---|---|
| U1 | **Flow control mis-set or drifting** | Festo: "one-way flow control valves throttle the exhaust air too much" → irregular motion (FD §9 Tab. 7). Commissioning sets them "all the way in … then back one revolution" (FD §7). SMC: "Restrictor is not adjusted properly. [Fully closed]" (SB1). "A loose lock nut may cause speed changes in the actuator" (SAS p.5). | Meter-out: each needle sets one direction only. Travel time of that direction steps up or down. The other direction stays normal. Valve delay, header and inlet pressure stay normal. No flow at standstill. | Step after maintenance. Slow drift if the lock nut is loose. | C (friction) slows both directions and adds breakaway delay. E delays motion start, not travel. D shows in pressure. A shows flow at standstill. | ✅ Yes, if extend and retract times are reported separately |
| U2 | **Filter element clogging** | SMC: replace the element "before 2 years … or pressure drop (difference between the inlet pressure and outlet pressure) reaches 0.1MPa" (SAF p.7). "Clog of the element" is a listed cause (SAF p.19). | Pressure drop grows with flow. Static station pressure stays normal. The inlet pressure sags during strokes, deeper each week, and recovers more slowly. Header stays normal. Both directions slow slightly. A regulator downstream hides it until the upstream headroom is gone (reasoning). | Gradual, driven by air throughput. | D drops the header. A leaks at standstill. U2 sags only under flow, while the static pressure and the header stay normal. | ✅ Yes, if the inlet sensor is downstream of the FRL |
| U3 | **Wrong end-position cushioning** (DSBC-…-PPV, DSNU-…-PPV) | Festo: "cushioning is set too high" → irregular motion and "piston does not move to the end position". "cushioning is too low" → "Hard stops" (FD §9 Tab. 7). Commissioning target: reach the end "without hard impact or rebounding" (FD §7). SMC: "Air cushion is completely closed" → "Does not reach required stroke" (SB1). | One end only. Too high: slow final approach and longer stroke time; the end sensor may never set. Too low: rebound, so the end sensor chatters (several edges within milliseconds). | Step after adjustment. | Affects only the last 17–20 mm (cushion length, earlier note). Sensor chatter is unique. "Never reaches end" can look like B dead. | ◐ Needs millisecond sensor edges |
| U4 | **Clogged exhaust silencer** | SMC: clogging "increases the exhaust resistance and may lead to pneumatic malfunction" (SAN p.7). "Silencer is clogged" → operation trouble caused by back pressure (SB1, SB2). | Back pressure on the exhausting side. On port 3 or 5 it slows one direction, like U1. A shared manifold silencer slows every valve on the manifold. | Gradual. | Like U1, but with a slow monotonic trend. A plugged pilot exhaust (PE) port looks like E. | ◐ Only by trend shape |
| U5 | **Piston-seal bypass** (internal leak across the piston) | SMC: "There is always leakage from the silencer" → "Wear of cylinder piston seal" (SB2, SB3). Kang FMEA: piston and rod seal wear → leakage → higher minimum operating pressure (KANG Table 1). | Flow out of the valve exhaust at *both* end positions. Lower net force and weaker cushioning. | Gradual, usage-driven. | A leaks from one line only, so only while that line is pressurised. U5 leaks in both holding positions. | ◐ Only with a station flow signal |
| U6 | **Regulator drift or creep** | SMC: "Outlet pressure may change if the product is used for a long period of time. Please confirm the set pressure regularly" (SAR p.6). Troubleshooting lists foreign matter or a damaged valve seat (SAR §9). | Static station pressure moves away from the set point while the header stays stable. Both directions change. | Gradual. | D moves the header. U6 moves only the station. | ✅ But trivial: one pressure reading shows it |
| U7 | **Kinked or flattened tube** | SMC: "Bent or flattened" → "Insufficient pressure and flow rates" (SB2). | A kink in one line slows filling one way and exhausting the other way, so both directions slow. No flow at standstill. | Sudden. | Like U1 on both directions at once. No leak flow, unlike A. | ◐ |
| U8 | Coil burnout, overheat or low voltage | SMC: continuous energising heats the coil, which "may cause a decline in solenoid valve performance, reduce service life" (SSY p.3). "Insufficient voltage", "Broken wire" (SB1). No vendor text says "burnout" (unverified). | Burnout: command high, no motion, every cycle. Heating: slower valve response. | Burnout sudden; heating gradual. | Looks like a severe E, unless coil open-circuit diagnostics are reported (earlier note, Q8). | ❌ Without coil diagnostics |
| U9 | Condensate in lines | SMC: if the drain is not emptied, "the bowl will overflow and allow the condensation to enter the compressed air lines. This causes the malfunction of pneumatic equipment" (SAS p.6). | Intermittent sticking and higher friction. | Gradual, then intermittent. | Shows as C or E. | ❌ |
| U10 | Rod-seal wear | SMC: "Scratches on rod surface" → rod seal damage; "Out of grease" → rod seal wear (SB3). | External leak on the rod-side chamber. | Gradual. | A variant of A. | ❌ |
| U11 | Sensor mount loosening, weak magnet | SMC: "Loose set bracket or set screw"; "Insufficient tightening torque can displace the Auto switch"; steel chips "can weaken a magnet" (SSW pp.7, 16–17). | Switch point shifts, or the switch misses. | Sudden or gradual. | This is B. | ❌ |
| U12 | Oil carryover or lubricant washout | SMC: "Once lubricant is used … lubrication must be continued because the original lubricant … will be washed away" (SSY p.2). Festo says the same (FD §10.1; FT p. P-1440). | Lubricator stopped after oiled running → friction rises. Too much oil gums the valve. | Gradual. | Shows as C or E. As a *condition* it matters a lot (Q3). | ❌ as a fault; ✅ as a wear driver |
| U13 | Pilot pressure too low (internal pilot) | SMC: "Minimum operating pressure or more is not supplied" → "Consider external pilot type" (SB1). SY single-solenoid minimum 0.15 MPa (SY catalog; earlier note). | Valve fails to shift or shifts late when the supply falls toward 1.5 bar. | Follows D. | A consequence of D. | ❌ |

**Notes.**
- ISO 19973-5 covers "one-way adjustable flow control valves" and quick-exhaust valves (I5, Foreword). So speed controllers have their own reliability test. Their failure thresholds are not in the preview.
- The SMC switch manual we read is for the D-M9 solid-state family, not the D-A93 reed switch.
- The Festo DSBC instruction is the genuine Festo document, but we read the copy hosted on RS Components.

### Which unlisted faults fit our signals

1. **U1 flow control mis-set.** Both Festo and SMC name it. It is the typical post-maintenance event. Its signature is one direction slower or faster, with normal pressures and no standstill flow. No A–E fault gives that. It needs separate extend and retract stroke times.
2. **U2 filter clogging.** SMC gives a hard end point (0.1 MPa drop). It is gradual and driven by air throughput, so its speed follows from usage, as the owner wants. It separates from D and A on the existing pressure signals.
3. **Third pick, depending on the signals added:**
   - **U5 piston-seal bypass** if station flow is added. It is the main cylinder wear mode in two life-test papers (KANG, CZ).
   - **U3 cushion mis-set** if sensor edges are logged at millisecond resolution.

## Q2. ISO 19973 and published life values

### The five parts

| Part | Title | Edition | What the preview shows |
|---|---|---|---|
| 1 | General procedures | 2015 | Test conditions, statistics, 3PMA rule (below) (I1) |
| 2 | Directional control valves | 2015 + Amd 1:2019 | Outlet must swing below 10 % and above 90 % of supply every cycle; on:off ratio 1:1 (I2 §6.3). Failure clauses: functional (8.2), leakage (8.3), shifting pressures (8.4). Amd 1 Annex B adds B10D (I2A) |
| 3 | Cylinders with piston rod | 2015 | Side loads, strokes, orientation (below). Failure clauses: functional (8.2), leakage (8.3), minimum working pressure (8.4), **maximum test stroke time (8.5)**. Thresholds not in the preview (I3) |
| 4 | Pressure regulators | 2014 | No preview found. Unverified |
| 5 | Non-return, shuttle, dual-pressure, one-way flow control and quick-exhaust valves | 2015 | 10 %/90 % outlet swing; thresholds not in the preview (I5) |

### Part 1: test conditions and statistics (I1, Table 2 and clauses 8–11)

| Item | Value |
|---|---|
| Test pressure | 630 ± 30 kPa (6.3 bar) |
| Ambient and medium temperature | 23 ± 10 °C |
| Filtration | 5 µm nominal |
| Pressure dew point | max +7 °C. Note: below −20 °C "could result in shorter lifetimes" |
| Lubrication | **None** |
| Body heating | If the body temperature changes by more than ±20 °C during run-in, lower the test frequency |
| Measuring interval | 1 week recommended |
| Sample size | at least 7 units; minimum failures 5 of 7 … 70 % of the sample for more than 10 units |
| Failure | first time the **three-point moving average (3PMA)** of a measured characteristic exceeds its threshold, or a catastrophic failure |
| Termination life | last time the 3PMA did not exceed the threshold |
| Statistics | 2-parameter Weibull (η, β), MLE or median-rank regression; report B10 and its one-sided lower 95 % bound |
| Life unit | cycles; for cylinders "cycles or kilometres" (I3 §1) |
| Leakage thresholds | Annex B "Determination of threshold values for leakage rates" (informative, not in the preview) |

### Part 3: cylinder test conditions (I3, verified from preview)

- New units must pass ISO 10099 acceptance, and their leak must not exceed ISO 10099:2001 Table 1 (I3 §6.1–6.2).
- Horizontal mounting (§6.3.1). Single-acting cylinders get no side load.
- Side load masses for double-acting cylinders (Table 1, ±5 %):
  - ø25, Class 2 (ISO 6432, like our DSNU-25): **0.30 kg**;
  - ø32, Class 3 (ISO 15552, like our DSBC-32): **2 kg**;
  - eccentricity H of 1.5 / 3 / 5 mm and LTmin of 20 / 50 mm by size group. The exact row mapping is unclear in the preview layout.
- Test strokes (Table 2): ISO 15552 ø32 → **160 mm**; ISO 6432 ø25 → **50 mm** double-acting.

### Part 2: valve failure for B10D (I2A, Annex B, verified)

- Only **shifting off-time** failures count as dangerous. On-time, leakage and minimum shifting pressure failures do not.
- **Threshold: off-time > 2.5 × the catalog value.**
- Off-time is also measured once after the valve **rests 24 h** shifted ON at 6.3 bar. Only the first shift counts.
- B10D can be estimated as the first failure among 7 units (median rank 9.4 %).
- ISO 13849 fall-backs quoted in the amendment: B10D = 2 × B10, or 20 M cycles by default.

### Published life values

| Component | Value | Type, conditions | Source | Status |
|---|---|---|---|---|
| Cylinder (bore not stated in text read) | B10 **1.85 × 10⁷** cycles (95 % CI 1.42–2.39 × 10⁷); η 3.6 × 10⁷; β 3.37 | Use level 1.9 kg, 6.3 bar; full stroke; failure mode seal-wear leakage | KANG Tables 6–7 | paper (conference, stage 1) |
| Cylinder, raw lives at 1.9 kg / 6.3 bar | 22.3–39.8 × 10⁶ cycles (8 units) | same | KANG Table 4 | paper |
| Cylinder ø50, 250 mm stroke | no failure after 36 M cycles ≈ 18,000 km | 2 kg side load, 1 m/s, 0.5 Hz, 2 and 10 bar | TB | claim |
| ISO 15552 cylinders, PU seals | B10d **30,000 km** (= 75 M cycles at 200 mm stroke) | Air class 3-4-3; no pressure, speed or lubrication stated | MW | claim |
| ISO 15552, NBR/FKM seals | B10d 15,000 km | same | MW | claim |
| ISO 6432 / compact, PU seals | B10d 60 M cycles | same | MW | claim |
| Solenoid valves | B10d 50 M cycles | same | MW | claim |
| Pressure regulators | B10d 10 M cycles (cycle = 6.3 → 0 bar) | same | MW | claim |
| Pneumatic valves, ISO 13849 default | B10D 20 M cycles | when no data exists | I2A Annex B | standard (quoted) |
| Aventics 503 safety valves | B10d 20 M (single) / 30 M (double solenoid) | – | earlier note | unverified (snippet) |
| SMC SY valve | "70 M cycles" rubber seal | not stated as B10 | earlier note | unverified (snippet) |
| SMC (all products) | B10(d)/MTTF "provided" on request; "SMC internal test conditions, not guaranteed" | – | [SMC ISO 13849 guide p.13](https://smccatalogv4.partbuilder.smcpneumatics.com/assets/overseas/international/en-jp/iso/pdf/ISO13849-1en.pdf) | claim; no numbers |
| Festo valves, cylinders | per-part "reliability datasheet" pages exist; return HTTP 403 to scripts | – | festo.com | ❌ not read |
| Reed switch (Standex GR100) | **minimum** 2 × 10⁶ operations at 24 V/10 mA; 10⁸ at 5 V/2 mA | end of life = contact resistance > 1 Ω or no operation | earlier note | claim; not B10; not the SMC D-A93 |

**Cross-check (derived).**
- Kang's B10 (18.5 M cycles) sits close to the ISO 13849 valve default (20 M).
- Metalwork's cylinder figures are 3–8× higher than Kang's B10: 150 M cycles for our 100 mm stroke, from 30,000 km ÷ 0.2 m per cycle. Metalwork does not state test conditions.
- Metalwork's figures are B10**d**, dangerous failures only. For cylinders "dangerous" is not defined on the page.

## Q3. How wear speed depends on operating conditions

### What sources say, driver by driver

| Driver | Quantitative relation | Source | Status |
|---|---|---|---|
| **Cycles / distance** | ISO counts cylinder life in cycles or km. Sliding distance per cycle = 2 × stroke (derived). Metalwork converts km to cycles this way. | I3 §1; MW | standard; claim |
| **Supply pressure** | Characteristic life ∝ P^−1.06 (95 % CI on the exponent 0.59–1.52). Acceleration vs 6.3 bar: 8 bar 1.29×, 12 bar 1.97×. | KANG Table 7, §5.2.4 | paper |
| **Load on the rod** | Life ∝ W^−1.70 (CI 1.48–1.92). Acceleration vs 1.9 kg: 5 kg 5.17×, 10 kg 16.79×. "Load accelerates more than pressure." ⚠️ The text says a weight is attached on the rod side. Whether this is a side load like ISO 19973-3 is not stated. | KANG §5.1, Table 7 | paper |
| **Side load** | "Lateral forces increase friction." | FT p. P-1442 | claim; no number |
| **Side load** | DSBC has a max lateral force vs stroke chart. | Festo DSBC catalog | claim; graphic only, not read |
| **Speed / frequency** | Unlubricated drives: max frequency "based on an average speed of 1 m/s". At max speed, add a pause between strokes. | FT p. P-1442 | claim |
| **Speed / frequency** | Chen–Zio fit life = A · V^−B · exp(C/T), an inverse power law in frequency times Arrhenius in temperature. Fit on 95 cylinders at 50–125 cpm and 45–75 °C. ⚠️ The fitted A, B, C sit in image tables we could not read. | CZ §IV | paper |
| **Speed / frequency** | Trelleborg seal design target: up to 0.5 m/s, short peaks to 2 m/s. | TB | claim |
| **Lubrication** | Dry friction is 5–20× lubricated friction (earlier note). | earlier note | paper |
| **Lubrication** | Festo: once oiled air is used it "will always be required". Oil ≤ 25 mg/m³ when lubricating. Residual oil in unlubricated air ≤ 0.1 mg/m³ (bio-oils) or ≤ 5 mg/m³ (mineral/PAO), else the factory grease "would be flushed out over time". | FT pp. P-1439 to P-1441; FD §10.1 | claim |
| **Lubrication** | Parker: most premature pneumatic failures come from inadequate lubrication. | PO p. 5-16 | claim |
| **Temperature** | "An increase in temperature by 10 °C leads to a doubling of the reaction rate" (elastomer ageing). Halving of ageing life per +10 °C is our inference. | FR | claim |
| **Temperature** | Parker: a published high-temperature limit means 1,000 h of continuous service; less time at max temperature extends life. | PO pp. 2-24 to 2-26 | claim |
| **Temperature** | ISO 19973-1 runs at 23 ± 10 °C. | I1 | standard |
| **Temperature** | DSBC standard range −20 to +80 °C. | FD §10.1 | claim |
| **Air quality** | Festo cylinders specify ISO 8573-1:2010 class [7:4:4]. Classes 4:4 = pressure dew point ≤ +3 °C and oil ≤ 5 mg/m³. | FD §10.1; AC p.73 table | claim; standard via AC copy |
| **Air quality** | Class 7 particle limits are not in the AC table copy. | – | ❌ unverified |
| **Air quality** | "Contamination accelerates wear on sliding surfaces and sealing elements." | FT p. P-1438 | claim; no number |
| **Air quality** | Metalwork B10d values hold only for class 3-4-3. | MW | claim |
| **Air quality** | Oil-injected screw compressors leave < 3 mg/m³ oil at 20 °C. That is above Festo's 0.1 mg/m³ limit for bio-oils and below its 5 mg/m³ limit for mineral oil. | AC p.73 | claim |
| **Rest time (valves)** | ISO tests valve off-time after a 24 h rest, so standstill matters, not only cycles. SMC asks to switch valves at least once per 30 days (earlier note). | I2A B.3.4 | standard; claim |
| **Coil heat (valves)** | Continuous energising heats the coil and "may … reduce service life". Insulation life halving per +10 °C is a common rule. | SSY p.3 | claim; the halving rule is unverified (no primary source opened) |
| **Electrical load (reed)** | Minimum life falls from 10⁸ (5 V/2 mA) to 2 × 10⁶ (24 V/10 mA). | earlier note | claim |
| **Air throughput (filter)** | Replace at 0.1 MPa drop or 2 years, whichever comes first. | SAF p.7 | claim; no clogging-rate curve |

### Published wear and life models

1. **Weibull life with a stress model (KANG).** The general log-linear (GLL) fit is:

   η(W, P) = exp(20.433) · W^−1.6986 · P^−1.0559 cycles, W in kg, P in bar, β = 3.3654.

   Check (derived): at W = 1.9 kg and P = 6.3 bar this gives η ≈ 3.6 × 10⁷ cycles, matching the paper.
   - It is a *life* model. It does not say how leak or friction grows inside one life.
   - All 5 test cells share one β (equality test p = 0.58). Wear mechanism is the same across stress levels.
2. **Arrhenius + inverse power law (CZ).** Life η = A · V^−B · exp(C/T) with a common Weibull shape.
   - Failure thresholds used: internal leak 5 cm³/min, external leak 10 cm³/min, minimum actuating pressure 0.12 MPa.
   - The paper cites these to ISO 19973-2, the valve part. That looks like a citation slip.
   - Grease-lubricated NBR seals, horizontal, fixed load.
3. **Archard wear for seal materials (KE).** V = k · F · s.
   - Dry ball-on-flat (ASTM G133), 3–10 N, 10–30 mm/s.
   - PU k ≈ 1.9–2.3 × 10⁻⁴ mm³/(N·m); EPDM 1.45–2.88 × 10⁻⁴.
   - ⚠️ Hydraulic seal materials, dry, not a lubricated pneumatic lip seal. Treat k as a dry upper bound.
   - Another agent recomputed the paper's lifetime table and found it ~10× off its own equation. We did not repeat that check (unverified).
4. **Archard-type rates for a valve (NASA, earlier note).** Friction and internal leak grow with |F·v|. A constant damage rate gives an accelerating symptom.
5. **ISO/TR 16194** (accelerated life testing of pneumatic components) lists Arrhenius, Eyring and inverse power law models. Scope page only; paywalled (unverified).

### What is still missing

- ❌ Life vs ISO 8573-1 class (no number anywhere).
- ❌ Friction growth vs km for a real pneumatic seal.
- ❌ A measured Archard k for a lubricated pneumatic lip seal.
- ❌ Valve life vs frequency.
- ❌ Filter clogging rate vs particle load.
- ❌ A verified reed derating curve beyond two points.

## Q4. How failure criteria map to signals

| Component | Failure criterion | Number | Status | What our signals would show at that point (derived) |
|---|---|---|---|---|
| Valve SY5120 | Off-time > 2.5 × catalog | 2.5 × ≤19 ms = **≤ 47.5 ms** | standard (I2A); catalog value is an upper bound (earlier note) | The return stroke starts ≤ 28.5 ms late: ≈ 7–10 % of a 300–400 ms stroke. Far below the 1000 ms PLC timeout. A single-solenoid valve returns on its spring, so the delay hits the retract stroke. |
| Valve, after 24 h rest | same threshold, first shift only | 47.5 ms | standard | The first stroke after a weekend or long stop is the one to watch. |
| Cylinder, new | ISO 10099 acceptance leak per chamber | ø25: **0.8**, ø32: **1.2 dm³/h ANR**; must run smoothly at 150 kPa | standard (I10099 Table 1, §5) | ≈ 0.02 Nl/min. Invisible. |
| Cylinder, end of life (leak) | ISO 19973-3 §8.3 | **12 dm³/h** quoted for 32–50 mm. This equals 10 × the ISO 10099 value (derived observation). | ❌ unverified (snippet and secondary) | 0.2 Nl/min = 0.0033 Nl/s. That is ≈ 0.3 % of the cell's ≈ 1.0 Nl/s at 30 packs/min. It is ~1/50 of the smallest DOE leak hole (1/64″, 0.17 Nl/s). Invisible on header pressure and stroke time; only a standstill decay test or a sensitive flow meter could see it. |
| Cylinder (CZ test) | internal leak / external leak / min actuating pressure | 5 cm³/min (0.3 dm³/h) / 10 cm³/min (0.6 dm³/h) / **0.12 MPa** | paper | The leak limits are stricter than ISO 10099's new-cylinder limit for ø32. The bore is unknown, so the units may not compare. 0.12 MPa × 804 mm² ≈ **97 N** breakaway on P1 (ø32) and ≈ 59 N on S1 (ø25). Healthy breakaway is 10–18 N (earlier note), so failure ≈ 5–10× healthy friction. That matches the 5–20× dry/lubricated bound. |
| Cylinder | ISO 19973-3 §8.4 min working pressure; §8.5 max test stroke time | not in preview | ❌ paywalled | Stroke time *is* an ISO failure criterion. That maps directly onto our StrokeTime signal, but we do not know the limit. |
| Filter | Δp inlet–outlet | **0.1 MPa** (1 bar), or 2 years | claim (SAF) | At the station inlet: a 1 bar sag under flow while the static pressure is normal. A regulator downstream masks it until the supply headroom is used up (reasoning). |
| Reed switch | contact resistance > 1 Ω or no operation; release time > 1–2.5 ms (Comus) | – | claim (earlier note) | A missing edge (B dead) or a late release. |
| Regulator | ISO 19973-4 thresholds | – | ❌ no preview | – |

**What this means for the simulator (derived).** The standards call a part "failed" well before our PLC stops the line. So a realistic cell runs for a long time with parts that are already past their ISO limit. An early warning should aim at the PLC stop, which is a later event than ISO failure.

## Q5. Example arithmetic for our cell (arithmetic, not a source)

**Assumptions.**
- One pack = one cycle per cylinder, one on/off per valve, one operation per end switch.
- 16 h/day; 250 working days/year (assumed; 365-day values are 1.46× shorter).
- At 20 packs/min: 19,200 cycles/day. At 30 packs/min: 28,800 cycles/day.
- Pusher sliding distance: 0.2 m/cycle → 3.8–5.8 km/day.

| Component, life figure | Cycles | Days at 20/min | Days at 30/min | Years (250 d), 20 → 30/min |
|---|---|---|---|---|
| Cylinder, KANG B10 (1.9 kg, 6.3 bar) | 18.5 M | 964 | 642 | 3.9 → 2.6 |
| Same, 8 bar (÷ 1.29) | 14.3 M | 747 | 498 | 3.0 → 2.0 |
| Same, 5 kg load (÷ 5.17) | 3.6 M | 186 | 124 | 0.7 → 0.5 |
| Same, 10 kg load (÷ 16.79) | 1.1 M | 57 | 38 | 0.2 → 0.2 |
| Pusher, MW 30,000 km ÷ 0.2 m (B10d claim) | 150 M | 7,812 | 5,208 | 31 → 21 |
| Sealer, MW ISO 6432 PU (B10d claim) | 60 M | 3,125 | 2,083 | 12.5 → 8.3 |
| Cylinder, TB no failure (lower bound) | 36 M | 1,875 | 1,250 | 7.5 → 5.0 |
| Valve, ISO 13849 default B10D | 20 M | 1,042 | 694 | 4.2 → 2.8 |
| Valve, B10 = B10D / 2 | 10 M | 521 | 347 | 2.1 → 1.4 |
| Valve, MW B10d claim | 50 M | 2,604 | 1,736 | 10.4 → 6.9 |
| Reed, GR100 minimum at 24 V/10 mA | 2 M | 104 | 69 | 0.4 → 0.3 |
| Reed, GR100 minimum at 5 V/2 mA | 100 M | 5,208 | 3,472 | 20.8 → 13.9 |

**Reading the table.**
- B10 means 10 % of units have failed by then. Using Kang's β = 3.37, 1 % of cylinders fail by about 0.5 × B10, and 50 % by about 1.8 × B10 (derived from the Weibull form).
- A cell with 8 such units (2 cylinders, 2 valves, 4 switches) has a 1 − 0.9⁸ ≈ 57 % chance that at least one unit has failed by the B10 time, if all units had the same B10 (derived).
- Load matters more than pressure. The pack load is assumed at 1–5 kg (earlier note), which spans a 5× range in cylinder life.
- Vendor figures and the one paper differ by up to 8×. This is the honest spread, not noise to remove.

## Recommendation (not fact; owner decides)

1. **Add U1 (flow control mis-set) and U2 (filter clogging) as unlisted faults.** Add U5 (piston-seal bypass) only if station flow is added; else U3 (cushion mis-set) if sensor edges are logged at millisecond resolution.
   - U1 is a step event after maintenance. It has no wear speed at all, which tests the warning gate honestly.
   - U2 is usage-driven: its rate follows air throughput.
2. **Drive wear from a damage state, not from time.** For each wearing part:
   - keep a damage D from 0 to 1;
   - each cycle, add 1/η(stress), using KANG's model for pressure and load;
   - multiply by a temperature factor of 2^(ΔT/10) (FR rule);
   - multiply by a lubrication factor: lubricated, dry, or "lubricated then stopped", which behaves as dry (FT, SSY);
   - draw each unit's life from Weibull β ≈ 3.4 (KANG) at the start of a run.

   The sum of 1/η per cycle is Palmgren–Miner linear damage. That is standard engineering practice, but no source here validates it for seals (assumed).
3. **Map D to physical quantities with sourced end points.**
   - Leak C: from the ISO 10099 new value to the ISO 19973-3 limit (once verified).
   - Friction: from healthy (earlier note) to ≈ 5–10× (CZ minimum pressure, derived).
   - Valve off-time: from catalog to 2.5× (I2A).

   The curve between the end points stays assumed. Use Archard |F·v| (NASA form) so friction and speed feed back into wear.
4. **Let components couple through the physics.**
   - Filter clogging lowers station pressure, which changes speed.
   - A U1 change changes piston speed and so seal wear.
   - Leaks raise compressor duty.
   - Valve stiction grows with *rest time* (ISO 24 h test), not only cycles.
5. **Keep U-faults off the known cause list** so they score "unfamiliar pattern" behaviour (glossary).
6. **Report extend and retract stroke times separately,** plus valve delay if possible. Without them U1, U4 and E blur together.
7. **Try once more for the paywalled numbers** in a real browser: ISO 19973-3 §8, ISO 19973-4, Festo reliability datasheets, Emerson B10 declaration. The Chen–Zio fitted coefficients are in image tables; read them by eye from the HAL PDF.

## What this cannot prove

- **Stress exponents come from one conference paper.** KANG is stage 1 only (5 of 9 cells, 40 units), not peer-reviewed in a journal, and the cylinder bore and load direction are not stated in the text we read. Our DSBC/DSNU may differ.
- **ISO cylinder thresholds are unknown.** The 12 dm³/h value is unverified. CZ's thresholds cite the wrong part and may use a different bore.
- **Vendor life figures are claims with unstated conditions.** Metalwork does not say pressure, speed, load or lubrication. Trelleborg reports one condition with no failures.
- **Temperature and coil rules are rules of thumb.** The 10 °C doubling is a reaction-rate statement, not a measured seal life. The coil halving rule is unverified.
- **No curve links ISO 8573-1 class to life,** and no filter clogging rate was found. Any contamination factor is assumed.
- **Symptom columns are reasoning about a meter-out circuit,** not measured data. The simulator must compute them; a pneumatics engineer should review them.
- **Calendar arithmetic is not a forecast.** It uses 250 days/year and one cycle per pack, and treats B10d and B10 values from different definitions side by side.
- **Real performance still needs pilot data** from the target cell.

## Addendum 2026-11-23: failure limits from secondary sources, and leak-down testing

This addendum follows recommendation 7. Primary pages were tried first. ANSI preview pages and Festo reliability datasheets return HTTP 403 to scripts; Springer full texts need a login; docplayer and the Emerson CDN did not resolve. So many numbers below come from search-engine snippets or secondary copies. No ISO full text was downloaded.

**Labels used here.**
- **secondary source, unverified**: a paper, forum, vendor blog or catalog summary that states the number; we did not see the standard clause.
- **primary, snippet only**: the page is the vendor's or standard body's own, but we saw only the search-engine snippet, not the page.
- **corroborated**: 2 or more independent sources state the same number.
- **arithmetic**: our own calculation from cited numbers.

Forum search (Reddit r/PLC, r/IndustrialMaintenance, PLCtalk, Eng-Tips, Control.com, LinkedIn, X) returned no post that states any ISO 19973 threshold or any Festo/SMC/Emerson B10 value. All finds below come from papers, catalog pages and vendor documents.

### A1. ISO 19973-3 §8 cylinder limits

| Criterion | Number | Source and exact quote | Status |
|---|---|---|---|
| Leakage (§8.3) | **12 dm³/h (ANR)** | Chang, Lee, Choi, Kang, J. Mech. Sci. Technol. 31:2739–2745, 2017, [doi 10.1007/s12206-017-0517-2](https://link.springer.com/article/10.1007/s12206-017-0517-2): "The pneumatic cylinders were considered to have failed the ALTs if the leakage rate exceeded 12 dm3/h according to ISO 19973-3" (search snippet; full text paywalled). | secondary source, unverified |
| Leakage (§8.3), same number | **12 dm³/h (ANR)** for one bore interval | iTeh catalog page for [ISO 19973-1:2015](https://standards.iteh.ai/catalog/standards/iso/440650c1-65ba-4fe0-b512-1d8e3cd128bb/iso-19973-1-2015), Annex B text in the search snippet: "the threshold level for leakage of this bore size is 12 dm /h (ANR)"; "The critical component size, S_c, for all types of cylinders was set to S = 16 mm"; thresholds are grouped into "six intervals of cylinder bore sizes". The page renders by script; we could not read it directly. | primary, snippet only |
| → combined | **12 dm³/h is corroborated** (2 independent sources). **Which bore row it belongs to is not.** It equals 10 × the ISO 10099 new-cylinder value for ø32–50 (1.2 dm³/h), so ø32–50 is likely (arithmetic, inference). Whether the limit is per chamber or per cylinder is not stated. | – | corroborated number; bore mapping unverified |
| Minimum working pressure (§8.4) | **not found** | Woo 2018, [J. US-China Public Admin. 15(5):221–238](https://www.davidpublisher.com/Public/uploads/Contribute/5c3465f825c7e.pdf) (read in full): tested ø32 × 160 mm "In accordance with ISO 19973-3" at 0.63 MPa, 23 °C; failed units "exceeded the minimum operation pressure and stroke time". No threshold value is given. Only CZ gives a number (0.12 MPa, cited to the valve part; main note). | ❌ no number; criterion confirmed |
| Maximum test stroke time (§8.5) | **not found** | A Chinese vendor summary of GB/T 38206.3-2019 (the Chinese adoption of ISO 19973-3, [ivscn.com](https://www.ivscn.com/news/3756.cshtml)) quotes the stroke-time *test* rule: "被测气缸应在半测试周期时间内在任一方向上到达末端位置" ("the cylinder under test shall reach the end position in either direction within half the test cycle time"). This is the test set-up rule (§7.2.4), not necessarily the §8.5 threshold. One source only. | secondary source, unverified |

**Side result (paper, read in full).** Woo 2018 gives Weibull fits for ø32 × 160 mm cylinders at 0.63 MPa: company A η = 2.35 × 10⁷ cycles, β = 1.97 (7 of 9 failed); company B η = 2.92 × 10⁷, β = 1.89. B10 from these fits ≈ 7.5 × 10⁶ and 8.9 × 10⁶ cycles (arithmetic: B10 = η·(−ln 0.9)^(1/β)). That is about 0.4–0.5× Kang's B10 of 1.85 × 10⁷ (main note). β ≈ 2 here vs Kang's 3.37. The journal is not an engineering journal, so treat it as weak.

### A2. ISO 19973-4 regulators

- Clause titles only: 8.2 functional failure, 8.3 failure due to leakage, 8.4 failure due to pressure characteristics ([ISO 54826 page](https://www.iso.org/standard/54826.html); BSI and CSA store pages, via search snippet). Scope excludes regulators with a permanent bleed (same page).
- **No threshold value was found** in any primary or secondary source. The Chinese adoption GB/T 38206.4-2021 ([chinesestandard.net listing](https://www.chinesestandard.net/PDF/English.aspx/GBT38206.4-2021)) is also paywalled.
- Life values (vendor claims, not thresholds): Festo regulator plate VMPA1-B8-R1C2-C-06, [reliability datasheet 549052](https://www.festo.com/us/en/a/download-document/reliability-datasheet/549052): B10 = 10 M cycles (primary, snippet only). Metalwork: regulators B10d 10 M cycles (main note, MW). Two vendors, same order of magnitude; different products and B10 vs B10d.

### A3. ISO 19973-2 valves (confirmed)

- ✅ Re-read in the [Amd 1:2019 preview](https://cdn.standards.iteh.ai/samples/70981/bcf7648f60a94e1c962074f427051047/ISO-19973-2-2015-Amd-1-2019.pdf), Annex B: "The threshold level for shifting off-time is 2,5 times the catalogue rated value." This is for **B10D (dangerous failures)** only. The same annex says Clause 8 criteria "shall be disregarded for the analysis of dangerous failures."
- ❌ The Clause 8 limits for ordinary B10 (8.3 leakage, 8.4 shifting pressures) are not in the [2015 preview](https://cdn.standards.iteh.ai/samples/62571/f144a397bd934e09aabbaec01b27a7f6/ISO-19973-2-2015.pdf).
- ISO 19973-1 Annex B (iTeh catalog snippet, primary, snippet only) says valve leak thresholds in Parts 2 and 5 "were calculated from sonic conductance" at a test pressure of 0.73 MPa absolute, with one class for soft seals and one for metal seals. The numbers sit in a figure we did not see.

### A4. Vendor B10 values

| Product | Value | Source | Status |
|---|---|---|---|
| Festo, method | B10 = "Statistically expected value for the number of cycles at which 10% of the components have exceeded the limit values defined for the test (switching time, leakage, switching pressure etc.)"; "The service life test is carried out only at 23 °C and 6 bar"; at least 7 test objects; B10d = 2 × B10 | [Festo, Product Service Life at Festo, 135502 EN 09/2013](https://www.festo.com/net/en-us_us/SupportPortal/Downloads/321969/293239/Product_Service_Life_at_Festo_135502_EN_09_2013.pdf) | primary, snippet only (403 to scripts) |
| Festo VUVG-S14 (573468) | B10 **33 M** cycles; max switching frequency 3 Hz | [reliability datasheet 573468](https://www.festo.com/us/en/a/download-document/reliability-datasheet/573468) | primary, snippet only |
| Festo VUVG-L10 (8164356) | B10 **43 M** cycles | [reliability datasheet 8164356](https://www.festo.com/us/en/a/download-document/reliability-datasheet/8164356) | primary, snippet only |
| Festo VUVG-L14 variants, VMPA14 (MPA) | B10 **10 M** (VUVG-L14-P53E-T-G18-1R8L; VMPA14-M1HF-N-PI), **27 M** (a 2× VUVG-L14 sheet, variant not confirmed) | Festo reliability datasheets found by search (e.g. [8187063](https://www.festo.com/us/en/a/download-document/reliability-datasheet/8187063)); part-to-value mapping came from a search summary | primary, snippet only; mapping unverified |
| Festo DSBC, DSNU | **not found** | No cylinder reliability datasheet surfaced. Festo's 5,000 km figure is for roller bearings and is "not a B10 value" (Festo service-life deck, [Scribd copy](https://www.scribd.com/document/448666575/Festo-Vida-util-de-produtos), search snippet) | ❌ |
| SMC SY3000/5000/7000/9000 | B10 **47 M** (single/double solenoid), **27 M** (3-position); B10D 94 M / 54 M. "SMC test conditions"; B10D derived from B10 by ISO 13849-1 Annex C | SMC instruction manual, [manuals.plus copy](https://manuals.plus/m/9ff48440fbaba8376fdac92da64e5c2382fa7591ff6c5ed45e1752ead7049e05) (403 to fetch; search snippet) | secondary copy, unverified; single source |
| SMC SY, our local manual | "Service life B10 … Refer for rubber seal valves to SY3000V-SMP0007 and metal seal valves to SY3000V-SMP0008" | SSY (SY-TFP49), read locally | primary; points to sheets we did not find |
| SMC SY, product page | "70 million cycles" rubber seal, 200 M metal seal; **not stated as B10** | [smcworld SY3000 page](https://www.smcworld.com/webcatalog/s3s/en-jp/detail/?partNumber=SY3000) (search summary) | primary, snippet only |
| Emerson/Aventics Series 503 | B10d **20 M** (R503A2B60MA00F1, R503A2B10M11MF1), **60 M** (L12PA452O000000) | [Emerson catalog 8830132](https://s1-live.emerson.com/documents/automation/catalog-series-503-zoned-safety-valve-system-aventics-americas-en-8830132.pdf) (host did not resolve; search summary) | primary, snippet only. The main note's "30 M double solenoid" is not confirmed |

**Cross-check (arithmetic).**
- Festo valve B10 10–43 M and SMC SY 47 M bracket the ISO 13849 default B10D 20 M (= B10 10 M). With SY B10 = 47 M, the Q5 valve rows (10–20 M) are conservative by 2.3–4.7×.
- SMC's B10D/B10 = 94/47 = 2, and Festo states B10d = 2 × B10. Two vendors use the same ISO 13849 rule. That is a convention, not a measurement.

### A5. K12: measuring total leakage with production idle

**Sources (primary, read).**
- DOE/CAC Sourcebook v3, Fact Sheet 3, pp. 28–29 ([DOE](https://www.energy.gov/sites/prod/files/2016/03/f30/Improving%20Compressed%20Air%20Sourcebook%20version%203.pdf)).
- CAC Fact Sheet #7, May 2026 Rev. 1 ([CAC](https://www.compressedairchallenge.org/data/sites/1/media/library/factsheets2026/fact-sheet-7-compressed-air-system-leaks_updated2026.pdf)). The text is the same as the Sourcebook, but the target is "< 10%" and testing is "quarterly".
- ⚠️ DOE Compressed Air Tip Sheet #3 (August 2004, [DOE/GO-102004-1964](https://www.energy.gov/sites/prod/files/2014/05/f16/compressed_air3.pdf)) gives the leak-rate-by-orifice table and the cost formula. **It does not contain either test formula.** The formulas are in the Sourcebook and the CAC sheet.
- No CAGI document with a different method was found.

**Method 1: load/unload timing** (start/stop or load/unload compressors only).
1. Turn off all air-using equipment ("when there are no demands on the system").
2. Run the compressor. Leaks alone make it load and unload.
3. Time several on-load periods T and off-load periods t, in minutes.
4. Compute Leakage (%) = (T × 100)/(T + t), as a share of compressor capacity.

DOE note: "this method may not account for idle end use equipment where the compressed air has been turned off."

**Method 2: pressure decay (leak-down) with known volume.**
1. Estimate total volume V (ft³): receivers, mains and piping.
2. Bring the system to normal pressure P1 (psig). Stop the supply.
3. Time T (minutes) until pressure falls to P2 ≈ one-half of P1.
4. Compute Leakage (cfm free air) = (V × (P1 − P2)/T × 14.7) × 1.25.

The 1.25 "corrects leakage to normal system pressure, allowing for reduced leakage with falling system pressure." In SI (arithmetic): Q (Nl/min) = 1.25 × V(L) × ΔP(bar) / (1.013 × T(min)).

### A6. Would a cylinder at its leak limit show in these tests? (arithmetic)

**Inputs.**
- Leak L = 12 dm³/h = 0.2 Nl/min = 0.0033 Nl/s (A1; bore row unverified).
- Kaeser SX 3: 5.7 l/s; 270 L receiver; load/unload band 0.5 bar (**assumed**, earlier note).
- Cell air use ≈ 1.0 Nl/s at 30 packs/min (earlier note).

**Load/unload test, whole system, only this leak (arithmetic).**
1. Free air in one band: 270 L × 0.5 bar / 1.013 bar ≈ **133 Nl**.
2. Off-load time t = 133 / 0.0033 ≈ 40,000 s ≈ **11 h**.
3. On-load time T = 133 / (5.7 − 0.0033) ≈ **23 s**.
4. Leakage % = 100 × 23 / (23 + 40,000) ≈ **0.06 %**.

So one off-load period lasts 11 h. A test cannot time it during a normal production break.

**Same test, with a typical background leak of 5 % (0.285 Nl/s) (arithmetic).**

| | Off-load t | On-load T | Leakage % |
|---|---|---|---|
| Background only | 133 / 0.285 = 467 s | 133 / 5.415 = 24.6 s | 5.00 % |
| Background + cylinder | 133 / 0.288 = 461 s | 24.6 s | 5.06 % |

The cylinder shortens t by about 6 s (1.2 %). Normal drift in ambient temperature and in the pressure switch band is likely larger (assumed; no source gives the run-to-run spread). ❌ Not reliably visible.

**Pressure decay test, whole system (arithmetic).**
- Start decay rate: 0.2 Nl/min × 1.013 / 270 L ≈ **0.00075 bar/min** (0.045 bar/h).
- DOE formula, P1 7.5 → P2 3.75 bar(g): T = 1.25 × 270 × 3.75 / (1.013 × 0.2) ≈ **6,250 min ≈ 104 h**.
- A 1 K temperature change in the receiver moves pressure by ≈ 8.5 bar abs / 293 K ≈ **0.03 bar**. That equals about 40 min of this leak's decay.
- ❌ Not visible.

**Pressure decay test, isolated cell or single station (arithmetic, volumes assumed).**
- Isolated volume: pusher cap chamber 804 mm² × 100 mm ≈ 0.08 L, plus 1 m tube ≈ 0.026 L → **≈ 0.11 L**. A whole-cell isolation, with both cylinders and 4 tubes, is **≈ 0.5 L** (assumed; port and valve volumes not sourced).

  | Volume | New cylinder (ISO 10099, 1.2 dm³/h) | At limit (12 dm³/h) |
  |---|---|---|
  | 0.11 L | 0.18 bar/min | **1.8 bar/min** |
  | 0.5 L | 0.04 bar/min | **0.4 bar/min** |

- Gas temperature settles in a few seconds. Heat time constant ≈ (ρ·V·c_v)/k0 ≈ (8.2 kg/m³ × 1.1 × 10⁻⁴ m³ × 718 J/(kg·K)) / 0.40 W/K ≈ 1.6 s, using k0 for ø32 × 150 (CA07, earlier note).
- So a 30–60 s hold after a 10 s settle shows a clear 10× difference between new and at-limit.
- ✅ Visible, but only at station level. Valve and fitting leaks inside the isolated volume add to the reading. The SY5120's own internal leak is not sourced.

**What this means (reasoning, not a source).**
- The DOE/CAC tests are plant-level tools. They size total leakage as a share of compressor capacity.
- A single cylinder at its ISO end-of-life leak is 0.06 % of the SX 3. That is far below the 5–10 % background the same sources call "well maintained".
- Only a per-station decay hold, in the style of ISO 10099, can see it.
- For the simulator, a "leak-down test" event should exist at station level, with its own isolated volume. The receiver-level test should stay blind to component leaks below ~1 % of compressor capacity.

### A7. Still missing after this pass

- ❌ ISO 19973-3 §8.4 minimum working pressure limit, and §8.5 maximum stroke time limit.
- ❌ The ISO 19973-3 leak table row for each bore. Only the 12 dm³/h value is corroborated.
- ❌ ISO 19973-4 regulator thresholds (any of 8.2–8.4).
- ❌ ISO 19973-2 Clause 8 leak and shifting-pressure limits (non-dangerous B10).
- ❌ Festo DSBC and DSNU reliability datasheets (B10 in cycles or km).
- ⚠️ SMC SY B10 47 M has one source only. The SMP0007/SMP0008 sheets were not found.
- ⚠️ Festo valve and Emerson 503 values were seen only in snippets. They need a browser read.
- ⚠️ Run-to-run spread of the load/unload test is unknown, so the "not reliably visible" verdict for the 5 % background case is a judgement.

## Addendum 2026-11-24: wear parameters used by the simulator (#70)

Committed with the code (`embodiq/physics_faults.py`, `WEAR`) before any model ran on the physics cell's fault scenarios (#62 rule 1). How they are used: [docs/physics-cell.md](../physics-cell.md) §9-11. A test keeps this table, the one in docs/physics-cell.md §10 and the code equal. Labels as in `physics_cell.PARAMETERS`: claim, paper (paper or standard), derived, assumed, unverified. Source keys are this note's (KANG, I1, I2A, I10099, FR, SAF, CZ, A4-A6) and the parameters note's (ISC review, TIP3).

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

**Choices that are not in a source (assumed), listed so they can be challenged:** the position of the D = 2 points and the log-linear curve between the end points; Miner's linear sum for seals; the reed's minimum life used as B10; the filter's 2-year replacement used as its life at nominal flow; the lubrication factor 10 for washed-out seals (from the 5-20× dry/lubricated friction ratio through Archard's law); the Dieterich log law for spool stiction after rest; the 3× healthy-scatter detection rule; one 30 min break per shift.
