# Simulator parameters and wear ranges for the packaging cell

Research date: 2026-11-22/23, for issue #62 Track 1. Sources are primary: vendor catalogs and datasheets, papers, standards (free previews), DOE/CAC, the ProgPy source code (commit `69d625f`), and the dataset files themselves. Vendor statements are marked **claim**. **Derived** means our own arithmetic from cited numbers. **Assumed** means no source was found. **Unverified** means we saw the value only in a snippet or secondary copy, or could not open the source. Paywalled text is marked, and open copies that reproduce it are named.

This note goes one level deeper than [the simulators and datasets note](2026-11-22-pneumatic-simulators-and-datasets.md). That note covers which simulators and datasets exist. This one gives the numbers, equations and wear evidence for writing our own model.

Today `embodiq/packaging.py` uses invented constants: `HEADER_BAR = 6.2`, `MOVE_BAR = 2.6`, `LEAK_BAR = 2.4`, `FRICTION_BAR = 2.4`, `DROP_BAR = 2.6`, `SHIFT_MS = 800`, `STICK_RATE = 6/h`, and a `(ramp)^1.5` growth over `ramp_hours`.

## Summary

- ✅ **A coherent part set exists with vendor numbers for most physics.** It uses a Festo DSBC-32-100 pusher, a Festo DSNU-25-50 sealer, SMC SY5120 5/2 valves (ISO 6358 C and b are published), 8×5.7 mm PU tube, SMC D-A93 reed switches and a Kaeser SX 3 compressor with a 270 L receiver. The air budget closes easily: about 2.05 Nl per pack, or about 1.0 Nl/s at 30 packs/min. That is about 18 % of the compressor's 5.7 l/s (derived).
- ⚠️ **Healthy stroke time is a commissioning setting, not a part property.** With the valve and tube fully open, a 32 mm cylinder runs at about 580 mm/s (SMC speed chart). Our 100 mm in 300–400 ms (0.25–0.33 m/s) needs a meter-out flow control that a technician sets. Its conductance has no source; we must derive it from the target stroke time.
- ✅ **All equation forms have open sources with equation numbers.** These are ISO 6358 (via ISO 6358-3:2014 previews), the Richer & Hurmuzlu chamber ODE (via Carneiro & Almeida 2006 and Trentini et al. 2020), Stribeck and LuGre friction, the ISO 6358-3 tube conductance, and the Atlas Copco and DOE receiver formulas. ⚠️ Richer & Hurmuzlu's own equation numbers are paywalled and unchecked.
- ❌ **No source gives a measured growth curve for friction, leaks, valve stiction or sensor drift.** Only bounds exist:
  - dry friction is up to 5–20× lubricated friction;
  - leaks waste 20–30 % of output in typical plants;
  - a valve has failed when its off-time exceeds 2.5× the catalog value (ISO 19973-2 Amd 1);
  - B10 life is 20–70 M cycles for valves;
  - reed contacts have a minimum life of 2×10⁶ operations at 24 V/10 mA.

  Wear *rates* must stay assumed distributions.
- ✅ **Real evidence on the shape of wear:** NASA fitted a *constant* leak-area growth (3.0×10⁻⁷ m²/cycle) to real valve data, and it produced a *nonlinear* rise in opening time. So the physics creates the curve; we do not need the invented `^1.5`.
- ⚠️ **What the datasets can calibrate:** MetroPT-3 can calibrate compressor duty and the load/unload band, pressure decay while unloaded, and header noise at 0.1 Hz. That is compressed air, but a train unit, not a factory. UCI Hydraulic and SKAB calibrate only fault-profile *shapes* and sensor sampling. They cannot calibrate pneumatic magnitudes.
- ➡️ **Real cells report more than we simulate.** Real cells also report:
  - per-coil switching counters and coil open/short flags (valve terminals);
  - flow and consumption per station;
  - position (IO-Link);
  - compressor load state, loaded hours and starts;
  - PackML state and counters.

  Today's simulator has none of these.

## Parameter table

Status: **claim** = vendor value read in the document · **paper** = peer-reviewed or standard · **derived** · **assumed** · **unverified**.

### Source keys

| Key | Source |
|---|---|
| F1 | [Festo DSBC catalog 2013/12](https://ftp.festo.com/Public/PNEUMATIC/SOFTWARE_SERVICE/Documentation/2014/EN/DSBC_EN.PDF) |
| F2 | [Festo DSBC-32-320-PPVA-N3 datasheet](https://ftp.festo.com/public/pneumatic/SOFTWARE_SERVICE/DataSheet/EN_US/1376431.pdf) |
| F3 | [Festo DSBC-32-150-PPSA-N3 datasheet](https://ftp.festo.com/public/PNEUMATIC/SOFTWARE_SERVICE/DataSheet/EN_GB/2123089.pdf) |
| F4 | [Festo DSNU catalog 2021/07](https://ftp.festo.com/public/PNEUMATIC/SOFTWARE_SERVICE/Documentation/2022/EN/DSNU_EN.PDF) |
| F8 | [Festo PUN-H-F-8x1,25 datasheet](https://ftp.festo.com/public/PNEUMATIC/SOFTWARE_SERVICE/DataSheet/EN_GB/8153395.pdf) |
| F9 | [Festo QS-G1/8-8-I datasheet](https://ftp.festo.com/public/PNEUMATIC/SOFTWARE_SERVICE/DataSheet/EN_GB/186109.pdf) |
| S1 | [SMC CP96 ISO cylinders](https://ca01.smcworld.com/catalog/ISO/mpv/p-e10-2-isocy-p126-156/data/p-e10-2-isocy-p126-156.pdf) |
| S2 | [SMC SY catalog CAT.EUS11-83Bb (RS copy)](https://docs.rs-online.com/06b9/A700000013449402.pdf) |
| S3 | [SMC auto switch common specifications](https://smccatalog.partbuilder.smcpneumatics.com/catalog/en/rotary_airchuck/D-E/6-3-p0798-0850-sw3_en/data/6-3-p0798-0850-sw3_en.pdf) |
| K1 | [Kaeser SX brochure P-651/0ED (dealer copy)](https://vamvacas.gr/media/pdf/kaeser-sx.pdf) |
| AC | [Atlas Copco Compressed Air Manual, 9th ed.](https://atlascopco.com/content/dam/atlas-copco/local-countries/australia/documents/Compressed-Air-Manual-9th-edition_compressed.pdf) |
| I3 | [ISO 6358-3:2014 preview](https://cdn.standards.iteh.ai/samples/56616/21f0d545a09447a2962dcc414057a899/ISO-6358-3-2014.pdf) |
| CA06 | [Carneiro & Almeida 2006, Proc IMechE I 220:301 (open)](https://repositorio-aberto.up.pt/bitstream/10216/67420/2/54190.pdf) |
| CA07 | [Carneiro & Almeida 2007, Proc IMechE I 221:119 (open)](https://repositorio-aberto.up.pt/bitstream/10216/67409/2/67735.pdf) |
| AN05 | [Andrighetto, Valdiero, Carlotto, COBEM 2005 (open)](https://abcm.org.br/symposium-series/SSM_Vol2/Section_VI_Sensor_Actuators/SSM2_VI_01.pdf) |
| TR19 | [Tran et al. 2019, Mech. Sci. 10:517 (CC BY)](https://ms.copernicus.org/articles/10/517/2019/ms-10-517-2019.pdf) |
| DOE | [DOE/CAC Sourcebook v3](https://www.energy.gov/sites/prod/files/2016/03/f30/Improving%20Compressed%20Air%20Sourcebook%20version%203.pdf) |
| TIP3 | [DOE Compressed Air Tip Sheet #3, 2004 (Wayback)](https://web.archive.org/web/2012id_/http://www1.eere.energy.gov/manufacturing/tech_deployment/pdfs/compressed_air3.pdf) |

### Pusher P1: Festo DSBC-32-100-PPVA-N3 (ISO 15552)

| Parameter | Value | Unit | Source | Status |
|---|---|---|---|---|
| Bore / rod diameter | 32 / 12 | mm | F1 | claim |
| Stroke | 100 (our pick; range 1–2800) | mm | F1 | claim / assumed pick |
| Piston area extend / retract | 804 / 691 | mm² | S1 (same ISO bore and rod); matches 483 N / 415 N at 6 bar | claim |
| Theoretical force at 6 bar, extend / retract | 483 / 415 | N | F1, F2 | claim |
| Moving mass | 110 + 9 per 10 mm → 200 g at 100 mm | g | F1, F2 | claim; 200 g derived |
| Cushioning | PPV adjustable pneumatic | – | F1 | claim |
| Cushion length | 20 (2013 catalog) vs 17 (current datasheets) | mm | F1 vs F2, F3 | ⚠️ sources conflict |
| Max impact energy at ends | 0.4 | J | F1 | claim |
| Operating pressure | 0.6–12 | bar | F1, F2 | claim. Implies breakaway ≤ ~48 N unloaded (derived) |
| Speed range (proxy) | 50–1000 | mm/s | S1 (SMC CP96-32) | claim (SMC, not Festo) |
| Internal dead volume per chamber | none published | cm³ | – | **assumed** (see note 1) |
| Static / Coulomb friction, extend / retract (proxy: Festo DNGU-32) | Fs 10 / 5, Fc 8.8 / 3.7 | N | AN05 Table 3 | paper; proxy cylinder |
| Viscous coefficient / Stribeck velocity (proxy) | 44 / 40 N·s/m; 10 / 13 mm/s | – | AN05 Table 3 | paper; proxy |
| Pack load mass | 1–5 | kg | – | **assumed**. ⚠️ At 5 kg, 0.4 J limits peak speed to ≈0.39 m/s (derived from F1 formula) |

### Sealer S1: Festo DSNU-25-50-PPV

| Parameter | Value | Unit | Source | Status |
|---|---|---|---|---|
| Bore / rod | 25 / 10 | mm | F4 | claim |
| Piston area extend / retract | 491 / 412 | mm² | derived from bore and rod | derived |
| Force at 6 bar, extend / retract | 295 / 247 | N | F4 | claim |
| Moving mass | 71 + 6 per 10 mm → 101 g at 50 mm | g | F4 | claim; 101 g derived |
| Cushion length | 17 | mm | F4 | claim |
| Impact energy | 0.30 | J | F4 | claim |
| Friction, extend / retract (proxy: SMC CM2L25-300) | Fs 15 / 18 N, Fc 6.0 / 5.8 N, vs 14 / 12 mm/s, n 2.5 / 1.2, σ2 30 / 25 N·s/m | – | TR19 | paper; proxy cylinder |
| LuGre bristle σ0, σ1 | 1.5×10⁴ N/m, 0.1 N·s/m | – | TR19 | paper; proxy |
| Internal dead volume | none published | cm³ | – | **assumed** |

### Valves: SMC SY5120-01 (single solenoid, 5/2, body ported), one per station

| Parameter | Value | Unit | Source | Status |
|---|---|---|---|---|
| C, b, Cv, Q (P→A) | 1.9, 0.35, 0.49, 499 | dm³/(s·bar), –, –, l/min ANR | S2 flow table | claim (checked in our copy) |
| C, b, Cv, Q (A→EA) | 2.4, 0.39, 0.61, 648 | same | S2 | claim |
| Subsonic index m | not published; ISO default ≈ 0.5 | – | I3 | **assumed** (standard default) |
| Response time, 2-position single, at 0.5 MPa | ≤ 19 | ms | S2 | claim (upper bound) |
| Pressure range / max frequency / coil | 0.15–0.7 MPa / 5 Hz / 0.35 W | – | S2 | claim |
| Life | "long service life", no number | – | S2 | ❌ no number; see Q5 |
| Alternative: Festo VUVG-L14-M52 switching on/off | 14 / 22 (datasheet) vs 14 / 28 (2010 catalog) | ms | [F5](https://ftp.festo.com/public/pneumatic/SOFTWARE_SERVICE/DataSheet/EN_GB/574229.pdf), [F6](https://ftp.festo.com/public/PNEUMATIC/SOFTWARE_SERVICE/Documentation/2020/EN/VUVG_EN.PDF) | claim; C and b not published, so not chosen |

### Speed control, tubes and fittings

| Parameter | Value | Unit | Source | Status |
|---|---|---|---|---|
| Meter-out flow control C (e.g. SMC AS3001F-08) | ≈ 0.2 for 0.3 m/s on P1 | dm³/(s·bar) | v·A_B/p0 = 0.3 × 691e-6 / 1e5 | **derived** from target speed; commissioning setting |
| Tube OD / ID (Festo PUN-H 8×1.25) | 8 / 5.7 | mm | F8 | claim |
| Tube pressure rating over full temperature range | −0.95 to 6 | bar | F8 | claim. ⚠️ 6 bar header is at the limit |
| Tube length valve→cylinder, each line | 1 | m | – | **assumed** (SMC speed chart uses 1 m) |
| Tube C, b, m (resin, d 5.7 mm, L 1 m) | ≈ 2.9, ≈ 0.40, ≈ 0.54 | dm³/(s·bar), –, – | I3 Formulae (13)–(17) | derived (±15 % per I3) |
| Fitting QS-G1/8-8 nominal bore | 5.3 | mm | F9 | claim; no C published |
| Header pipe volume and length to stations | none | – | – | **assumed** |

### End sensors: SMC D-A93 reed (alternative D-M9 solid state)

| Parameter | Value | Unit | Source | Status |
|---|---|---|---|---|
| Hysteresis, reed / solid state | ≤ 2 / ≤ 1 | mm | S3 | claim |
| Operate time, reed / solid state | 1.2 / ≤ 1 | ms | S3 | claim |
| Operating range on ø32, D-A9 / D-M9 | 7 / 4 (guideline, ±30 %) | mm | S1 | claim |
| Festo SMT-8M-A repeatability / switch on / off | 0.2 mm / 1.3 / 7.3 ms (datasheet) vs ≤1.3 / ≤1.4 ms (catalog) | – | [F10](https://ftp.festo.com/public/PNEUMATIC/SOFTWARE_SERVICE/DataSheet/EN_GB/574334.pdf), [F11](https://ftp.festo.com/public/PNEUMATIC/SOFTWARE_SERVICE/Documentation/2022/EN/SMT-8M-A_EN.PDF) | ⚠️ sources conflict |
| Inductive (Festo SIEN-M12 flush) sn / sa / hysteresis / repeatability | 2 / 1.62 / ≤ 0.18 / 0.1 | mm | [F13](https://ftp.festo.com/public/PNEUMATIC/SOFTWARE_SERVICE/Documentation/2022/EN/SIEN_EN.PDF) | claim |
| Switch position along stroke | none | mm | – | **assumed** (installation choice) |

### Air supply: Kaeser SX 3 with AIRCENTER

| Parameter | Value | Unit | Source | Status |
|---|---|---|---|---|
| Free air delivery at 7.5 bar (ISO 1217) | 0.34 m³/min = 5.7 l/s | – | K1 | claim (dealer-hosted brochure) |
| Max pressure / motor | 8 bar / 2.2 kW | – | K1 | claim |
| Receiver | 270 | L | K1 | claim |
| Minimum receiver (load/unload) | ≈ 86 L for 0.5 bar band | L | AC §3.6.1.1: V = 0.25·qC·p1·T0/(fmax·Δp·T1), fmax = 1/30 s | derived |
| Pressure-switch band (load/unload) | 0.5 (AC worked example) | bar | AC p.118 example | **assumed**; no vendor band for SX 3 found |
| Regulator set point at cell header | 6 | bar(g) | – | **assumed** (task spec) |
| Alternative: Atlas Copco G2 FAD / motor | 4.50 l/s / 2.2 kW | – | [A1](https://www.atlascopco.com/content/dam/atlas-copco/local-countries/australia/documents/Atlas-Copco-Australia-G2-22_2021_digital.pdf) | claim |

### Gas, heat transfer and line

| Parameter | Value | Unit | Source | Status |
|---|---|---|---|---|
| T0, p0 (ISO reference) | 293.15 K, 100 kPa | – | [ISO 6358:1989 preview](https://cdn.standards.iteh.ai/samples/12666/7293e1c72ee24a5d8b863a2f0f801114/ISO-6358-1989.pdf) | paper |
| ρ0 | 1.185 | kg/m³ | not in open text; ideal gas gives 1.182–1.188 | unverified |
| Chamber heat conductance k0, DSNU20-100 / Ø32×150 | 0.21–0.23 / 0.40 | W/K | CA07 | paper |
| Line speed | 20–30 | packs/min | task spec | given |
| PLC stroke timeout | 1000 | ms | task spec | given |

**Air check (derived).**
1. P1: (804 + 691) mm² × 100 mm = 0.150 L, at 7.0 bar abs → 1.05 Nl per cycle.
2. P1 tubes: 2 × 1 m × 25.5 cm³ → 0.36 Nl per cycle.
3. S1: (491 + 412) mm² × 50 mm → 0.32 Nl per cycle.
4. S1 tubes: 0.36 Nl per cycle.
5. Total: ≈ 2.05 Nl/pack. At 30 packs/min: ≈ 1.0 Nl/s, or ≈ 18 % of the SX 3.

**Note 1, dead volume.** The tube volume (25.5 cm³ per metre) is larger than any plausible port/cushion volume of a 32 mm cylinder. So the unsourced internal dead volume matters less than the assumed tube length.

**Validation target (claim).** SMC's [SY catalog](https://docs.rs-online.com/06b9/A700000013449402.pdf) "Cylinder Speed Chart" (front matter p.1) gives a test case. Conditions:
- SY5120-01 valve, CM2 cylinder, 300 mm stroke, 0.5 MPa, 50 % load;
- T0806 × 1 m tube;
- AS3001F-08 meter-out control, fully open.

Results:
- ø32 horizontal: average **≈ 580 mm/s** (read from the bar chart, ±25 mm/s);
- ø25 horizontal: ≈ 580 mm/s;
- ø32 upward: ≈ 360 mm/s.

The simulator should reproduce these numbers before we trust it.

## Q1. A coherent part set

1. **Why this set.**
   - SMC is the only vendor found that publishes ISO 6358 C and b per valve variant.
   - Festo publishes the cylinder masses, forces and cushion lengths.
   - Mixed-vendor machines are common, so mixing is realistic.
   - The SMC speed chart uses the same valve. That gives one real check.
2. **What stroke time is made of.** The PLC stroke time is the sum of:
   - valve shift (≤19 ms);
   - pressure build-up until force exceeds breakaway;
   - travel, limited by meter-out flow;
   - cushioning in the last 17–20 mm;
   - sensor operate time (1.2 ms).

   The end sensor can switch before full stroke, depending on where it is mounted.
3. **Why the throttle matters (derived).**
   - Unthrottled, the SY5120 exhaust (C = 2.4) and the 1 m tube (C ≈ 2.9) pass about 2.4 dm³/s at chamber conditions.
   - That would drive the P1 rod side at over 1 m/s.
   - The SMC chart confirms about 0.58 m/s average with the speed controller fully open.
   - Our 300–400 ms healthy stroke therefore implies a meter-out restriction of about 0.2 dm³/(s·bar).
   - Real consequence: the healthy baseline differs per machine and changes when someone turns the needle. That is a realistic "unknown" event.
4. **Gaps.** No primary source gives:
   - internal dead volume;
   - fitting C;
   - a flow-control C curve against needle turns;
   - a compressor switch band.

## Q2. Equations

All forms below are the source forms. Symbols: p = absolute pressure, V = chamber volume, T = temperature, R = 287 J/(kg·K), x = piston position, A = piston area.

1. **ISO 6358-1:2013 valve flow.** Source: I3, Formulae (1)–(3). ISO 6358-3:2014 restates 6358-1. The full text is paywalled; the formula pages are in the free preview.
   - Choked, p2/p1 ≤ b: q_m = C·ρ0·p1·√(T0/T1)  (2)
   - Subsonic, b < p2/p1 ≤ 1 − Δpc/p1: q_m = C·ρ0·p1·√(T0/T1)·[1 − ((p2/p1 − b)/(1 − Δpc/p1 − b))²]^m  (1)
   - Zero flow above the cracking ratio  (3). Δpc = 0 for valves and tubes.
   - Units: 1 dm³/(s·bar) = 10⁻⁸ m³/(s·Pa).
   - The 1989 form has m = 0.5 and no Δpc (the ellipse). An open reproduction is [Beater & Clauss 2003](https://modelica.org/events/Conference2003/papers/h03_pneumatic_Beater.pdf) Eq. (2).
   - SMC's practical form is Q[l/min ANR] = 600·C·(P1 + 0.1)·√(293/(273 + t)) ([SMC](https://ca01.smcworld.com/catalog/BEST-5-7-en/7-p0101-0151-newvxd_en/spdfdata/7-p0101-0151-newvxd_en_43sp.htm)).
   - **Series combination** (valve + tube + fitting): ISO 6358-3 §6 gives no closed form. It uses a numerical march, Formulae (19)–(29): find C_min, then lower the trial flow until each element's downstream pressure (27) is valid. Easier route: model each element as its own ISO 6358 restriction between small volumes.
2. **Tube conductance.** Source: I3, empirical Formulae (13)–(17), ±15 %.
   - C = π·d²/(2×10³·√(k·L/d + 1))  (13)
   - b = 4.8×10²·C/d²  (14)
   - m = 0.58 − 0.1·b  (15)
   - k = 2.35×10⁻³·d^−0.31 for resin tube  (17)
   - SI units throughout. The theoretical forms are Formulae (4)–(12).
3. **Chamber pressure.** Richer & Hurmuzlu 2000 (paywalled, [DOI 10.1115/1.1286336](https://doi.org/10.1115/1.1286336)). The form and coefficients are confirmed through CA06 p.302 ("Model M4"):
   - dp/dt = (R·T_s/V)·(α_in·ṁ_in − α_out·ṁ_out) − α·(p/V)·dV/dt
   - α_in = 1.4 (charging is adiabatic), α_out = 1.0 (discharging is isothermal), α = 1.2 (the dV/dt term).
   - Volumes: V_A = V_A0 + A_A·x and V_B = V_B0 + A_B·(L − x). [Trentini et al. 2020](https://arxiv.org/pdf/2011.06659) Eq. (4) writes the same form about mid-stroke.
   - Simpler alternative: the polytropic form, CA06 Eq. (10), with n between 1.0 and 1.4.
   - With heat transfer: the full energy form, CA06 Eqs. (4)–(5) and (7)–(8), or Beater & Clauss Eq. (1). Measured k0 values are in CA07.
4. **Piston motion.** Trentini Eq. (15):
   - M·ẍ = p_A·A_A − p_B·A_B − p_atm·A_rod − F_f − F_load − F_stop
   - F_stop is the end-stop force, Eq. (16).
   - Cushioning: model it as a smaller exhaust conductance over the last 17–20 mm. This is assumed; no source gives the cushion C.
5. **Friction.**
   - Static Stribeck map, [Assad et al. 2014](https://abcm.org.br/upload/files/PI_VI_01(1).pdf) Eq. (12): F = [F_C + (F_S − F_C)·e^(−(v/v_s)²)]·sgn(v) + σ2·v
   - TR19 uses exponent n in place of 2: n = 2.5 extend, 1.2 retract.
   - LuGre, [Canudas de Wit et al. 1995](https://lup.lub.lu.se/search/files/6363840/8498924.pdf) Eqs. (1)–(4):
     - dz/dt = v − (|v|/g(v))·z
     - F = σ0·z + σ1·dz/dt + σ2·v
     - σ0·g(v) = F_C + (F_S − F_C)·e^(−(v/v_s)²)
   - Use LuGre only if we want stick-slip at low speed. The static map is enough for stroke time.
6. **Valve spool delay.**
   - [ISO 12238:2023](https://cdn.standards.iteh.ai/samples/77084/8882513e71314b55bcb9c665cabc95cb/ISO-12238-2023.pdf) §3.1–3.2 defines shifting time as the time to a 10 % change in outlet pressure (exhausting t_E, filling t_F).
   - No source prescribes a model form. Our choice: a pure delay t_d, then a first-order opening with t_d + 2.3·τ ≈ the catalog response time (≤ 19 ms). This is a recommendation, not a fact.
   - Richer & Hurmuzlu's second-order spool model (Trentini Eq. 25) is for proportional valves; we do not need it.
7. **Long lines.** Richer & Hurmuzlu give a delay-plus-attenuation model (Trentini Eqs. 17–20). Valid to about 50 Hz for tubes ≤ 15 m. Tubes of 1 m do not need it: use a lumped volume plus ISO 6358 conductance.
8. **Header and compressor.**
   - Receiver/header: dp/dt = (R·T/V)·(ṁ_comp − Σṁ_station − ṁ_leak). This is CA06 Eq. (10) with n = 1 and V̇ = 0.
   - Load/unload with hysteresis: load at p ≤ p_L, unload at p ≥ p_U.
   - Receiver sizing: AC §3.6.1.1 (p.91), and DOE Sourcebook p.42: V = T·C·Pa/(P1 − P2).
   - ⚠️ AC's worked example (p.118) prints "6.895 L"; the arithmetic gives ≈ 6,973 L. The printed unit looks like a typo.
9. **Leak orifice.** Two options:
   - an ISO 6358 element with C_leak and b ≈ 0.5 (assumed);
   - the DOE MEASUR choked-orifice formula: ṁ = ρ*·A·V*·Cd, with Cd = 0.61 (sharp edge) to 0.97 (rounded) ([ORNL MEASUR](https://industrialresources.ornl.gov/measur/suite/docs/group__orifice__method__calculator.html), TIP3 footnote).
10. **ProgPy `PneumaticValve` for comparison** ([source](https://raw.githubusercontent.com/nasa/progpy/master/src/progpy/models/pneumatic_valve.py), commit `69d625f`):
    - Gas: nitrogen. Flow uses the Perry orifice formula `gas_flow()`, choked when pIn/pOut ≥ ((k+1)/2)^(k/(k−1)) ≈ 1.893.
    - Integration: explicit Euler.
    - Friction is viscous only: `friction = v·r`, with r0 = 6000 N·s/m.
    - Not ISO 6358.

## Q3. Friction

1. **Measured values (paper).**

   | Cylinder | Source | Fs (N) | Fc (N) | Viscous (N·s/m) | vs |
   |---|---|---|---|---|---|
   | Festo DNGU-32, extend / retract | AN05 Table 3 | 10 / 5 | 8.8 / 3.7 | 44 / 40 | 10 / 13 mm/s |
   | Eight industrial cylinders, 32–50 mm (range) | AN05 Table 3 | 5–35 | – | 40–667 | – |
   | SMC CM2L25 at 0.5 MPa | TR19 | 15–18 | 6 | – | – |
   | 16 mm cylinder | Assad 2014 | 8–10 | 0.5–5 | 5–7 | – |

   - CM2L25 derived shares: Fs ≈ 6–7 % and Fc ≈ 2.4 % of the 245 N theoretical force.
   - Friction differs by direction and by maker by up to 7× for the same bore.
2. **Vendor rules of thumb.** Cited inside AN05 (secondary citation of vendor catalogs):
   - Festo 1996: μ = 0.10 of theoretical force;
   - Parker 1998: ≈ 0.20.
3. **Vendor minimum pressures (claim).** These cap unloaded breakaway:
   - SMC CM2: 0.05 MPa ([manual](https://www.smcworld.com/upfiles/manual/en-jp/files/CM2x-OM0300Q.pdf)) → ≤ 24.5 N at ø25;
   - Festo DSBC: 0.6 bar → ≤ 48 N at ø32;
   - ISO 10099 test: a cylinder must start and run smoothly at 150 kPa.
4. **Growth with wear or lubrication loss.** [ISC 2024 review](https://sealing-conference.com/publications/isc/2024/A13.pdf):
   - Dry friction is up to 10× lubricated (Pichon). Lubrication cuts friction 5–20× (Heipl).
   - Model μ: 0.3–0.6 dry, 0.05–0.2 lubricated.
   - The grease film on an O-ring fell from 1.2 to 0.2 µm within the first 5 strokes.
   - Belforte: dry friction rose > 100 % from 0 to 100 mm/s; lubricated rose < 20 %.
   - SMC (claim): once you lubricate, you must keep lubricating. Low-dew-point air degrades the internal grease.
5. **❌ Gap.** No open measured curve of friction against km or cycles to end of life. The Belforte/Mazza wear papers are on the PoliTo repository, which blocks automated fetches (manual download needed).
   - Seal life tests disagree by orders of magnitude, so lab life does not transfer:
     - [Bui & Tran 2025](https://www.tribology.rs/journals/2025/2025-1/15-1831.pdf): 13,250 to > 220,000 cycles;
     - Trelleborg (claim): 36 M cycles with no failure.
   - Usable bound: friction can grow from the lubricated value toward the dry value, about 5–20×. The *rate* is assumed.

## Q4. Leaks

1. **Plant-level share** (DOE Fact Sheet 3, p.28–29):
   - leaks waste 20–30 % of output;
   - a typical poorly maintained plant loses ≈ 20 % of capacity;
   - good practice reaches < 5–10 %.

   [CAC Fact Sheet 7 (2026)](https://www.compressedairchallenge.org/data/sites/1/media/library/factsheets2026/fact-sheet-7-compressed-air-system-leaks_updated2026.pdf) sets the target at < 10 % and recommends quarterly testing.
2. **Tests that our model can reproduce:**
   - load/unload test: Leakage % = 100·T/(T + t), with no production demand;
   - decay test: cfm = V·(P1 − P2)/(T·14.7)·1.25 (DOE p.29).
3. **Leak flow by orifice** (TIP3, cfm, rounded orifice factor 1.0):

   | psig | 1/64″ (0.40 mm) | 1/32″ (0.79 mm) | 1/16″ (1.59 mm) | 1/8″ (3.18 mm) |
   |---|---|---|---|---|
   | 80 | 0.32 | 1.26 | 5.24 | 20.76 |
   | 90 | 0.36 | 1.46 | 5.72 | 23.10 |

   - TIP3 footnote: multiply by 0.97 for rounded orifices and 0.61 for sharp-edged ones.
   - In our units (6 bar ≈ 87 psig), derived:
     - 1/64″ ≈ 10 Nl/min (0.17 Nl/s), 3 % of the SX 3;
     - 1/32″ ≈ 41 Nl/min (0.69 Nl/s), 12 %;
     - 1/16″ ≈ 2.7 Nl/s, 47 %.
   - Equivalent ISO 6358 C of a 1/32″ leak ≈ 0.1 dm³/(s·bar) (derived from 0.69 Nl/s ÷ 7.2 bar abs).
4. **Component acceptance and end-of-life leaks.**
   - ISO 10099: max 1.2 dm³/h (ANR) per chamber for bores 32–50 mm.
   - End-of-life threshold for cylinders: 12 dm³/h. This value is quoted for ISO 19973-3 (Chang 2017, secondary; unverified).
5. **Where leaks are.**
   - DOE: couplings, hoses, tubes, fittings, regulators.
   - Fraunhofer ISI ([Radgen](https://publica-rest.fraunhofer.de/server/api/core/bitstreams/fa7b1829-811c-455a-8986-a978aa611b4e/content)): most leaks sit in the last third of the network, inside machines.
   - [Swagelok case study](https://swagelok.com/-/media/distributor-media/o-s/safst/pdf/ea-compressed-air-survey-final.ashx) (claim): 5.4 % of > 15,000 fittings leaked. Six months after repair, 279 leaks (1.8 % of fittings) were found again.
6. **❌ Growth.** No source gives a quantitative leak-growth curve. Only qualitative claims:
   - Swiss BFE: new leaks occur all the time; inspect yearly.
   - DOE: "fixing leaks once is not enough".
   - Usable derived *onset* rate: about 1.8 % of fittings start leaking per 6 months (from the Swagelok case). That is a Poisson onset rate, not a growth rate.

## Q5. Valve sticking and sensor drift or failure

1. **Valve test standard.** [ISO 19973-1:2015 preview](https://cdn.standards.iteh.ai/samples/62570/0e6a63a95c964118b0722e80c53f2ef6/ISO-19973-1-2015.pdf):
   - conditions: 6.3 bar, 5 µm filtration, **no lubrication**, at least 7 units;
   - a unit fails when the 3-point moving average of a measurement crosses its threshold;
   - results are B10 from a Weibull fit.
2. **Valve failure thresholds.** [ISO 19973-2 Amd 1:2019](https://cdn.standards.iteh.ai/samples/70981/bcf7648f60a94e1c962074f427051047/ISO-19973-2-2015-Amd-1-2019.pdf):
   - dangerous failure = **off-time > 2.5 × catalog value**;
   - off-time is also tested after a **24 h rest** at 6.3 bar (stiction after standstill);
   - B10D = 2 × B10, with 20 M cycles as the default when no data exists.

   The other numeric thresholds in parts 2 and 3 are paywalled.
3. **Vendor valve life (claim):**
   - Aventics 503: B10d 30 M cycles (double solenoid), 20 M (single) ([datasheet](https://emerson.com/documents/automation/european-datasheet-series-503-zoned-safety-manifold-reliability-data-en-5215482.pdf), snippet);
   - SMC SY: 70 M cycles with rubber seal (snippet, not stated as B10);
   - Festo VUVG: B10 40 M (snippet; the PDF returned 403).
4. **What that means for our cell (derived).** At 30 packs/min, each valve makes 1,800 cycles/h. That is 3.6 M per year on one shift or ≈ 10.8 M on three shifts. A B10 of 20 M therefore means 10 % of valves fail within ≈ 1.9–5.6 years.
5. **Sticking mechanisms.**
   - SMC SY100 manual: operate valves at least once every 30 days to prevent malfunction ([manual](https://www.smcworld.com/upfiles/manual/en-jp/files/SY100-OME0003.pdf)).
   - A preprint ([PreMa 2022](https://arxiv.org/pdf/2211.12326), not peer-reviewed) shows gradual coil-current drift in three phases, then an abrupt stick.
   - ❌ No rates split by mode (stiction vs coil vs seal swelling) were found.
6. **Reed switch life (claim).**
   - Standex-Meder GR100 ([datasheet](https://mm.digikey.com/Volume0/opasdata/d220001/medias/docus/8888/GR100SME11799341.pdf)): minimum life 2×10⁶ operations at 24 V/10 mA and 10⁸ at 5 V/2 mA. End of life = contact resistance > 1 Ω or failure to operate.
   - Comus RI-70 ([datasheet](https://www.farnell.com/datasheets/1526746.pdf)): end of life also when release time > 1–2.5 ms (sticking).
   - ⚠️ Derived: 2×10⁶ operations is under one year at 1,800 ops/h on one shift. These are generic reeds, not SMC D-A93. SMC publishes no D-A93 life figure.
7. **Switch-point shift.**
   - Magnet strength (NdFeB N35) changes −0.12 %/°C ([Arnold](https://www.arnoldmagnetics.com/wp-content/uploads/2017/11/N35-151021.pdf)).
   - Reed pull-in sensitivity spread ±10 % ([Standex white paper](https://www.newark.com/site/binaries/content/assets/common/storefront-pdfs/standexmeder/whitepaper-industrial-an-essential-design-decision.pdf)).
   - Inductive sensors ([IEC 60947-5-2:2007 open copy](https://law.resource.org/pub/in/bis/S05/is.iec.60947.5.2.2007.pdf)): ±10 % of sr over temperature and supply; hysteresis ≤ 20 % of sr; 8 h repeatability ≤ 10 % of sr. ⚠️ The 2019/2020 edition is paywalled.
   - ❌ No quantitative data on switches slipping on their mounting rail. Yet slipping is the likeliest cause of our "B shifted" fault.

## Q6. Wear-rate shapes

1. **NASA valve, Daigle & Goebel 2011** ([NTRS](https://ntrs.nasa.gov/api/citations/20120002692/downloads/20120002692.pdf)). Archard-type wear laws:
   - friction: ṙ = w_r·|F_f·v|;
   - spring: k̇ = −w_k·|F_s·v|;
   - internal leak: Ȧ_i = w_i·|F_f·v|;
   - external leak: Ȧ_e = w_e, constant (the authors call this an assumption).
2. **The one real fit.** w_e,b = 3.0×10⁻⁷ m²/cycle, fitted to 7 real cycles of a refuelling valve, with end of life at 38 cycles.
   - The authors: opening time "appears linear over the first 10 to 15 cycles, the overall trend is clearly nonlinear". A linear projection "would produce a severe overestimate" of remaining life.
   - ➡️ A constant damage rate gives an accelerating symptom through the physics.
3. **Kulkarni et al., NASA follow-up** ([NTRS](https://ntrs.nasa.gov/api/citations/20180001209/downloads/20180001209.pdf)):
   - corrosion leaks depend on time; wear depends on cycles;
   - their linear leak growth "does not represent real corrosion well";
   - friction and spring faults could not be injected.
4. **Shapes in benchmarks.**
   - DAMADICS defines incipient (friction, leaks, erosion) and abrupt (spring, sensors, clogging) faults (secondary list, [arXiv 2010.07014](https://arxiv.org/pdf/2010.07014)).
   - SKAB applies one fault with sharp, linear, step, Dirac (impulse) and exponential profiles ([data README](https://raw.githubusercontent.com/waico/SKAB/master/data/README.md)).
5. **Cylinder life tests.**
   - [Chen, Zio et al. 2018](https://hal.science/hal-01989189/document): 95 samples. Seal-ring wear is the main failure mechanism; temperature and frequency drive it.
   - Belforte/Mazza piston seals: mostly gradual lip smoothing ending in leakage (secondary; unverified).
6. **ProgPy `PneumaticValve` defaults** (source above, commit `69d625f`):
   - All wear rates `wb, wi, wk, wr, wt` = 0 in both `Base` and `WithWear`. `WithWear` only moves them into the state, with initial value 0.
   - Wear equations as in item 1: `kdot = −wk·|v·springForce|`, `rdot = wr·|v·friction|`, `Aidot = wi·|v·friction|`, `Aeb += wb·dt`, `Aet += wt·dt`.
   - Failure limits: AbMax = AtMax = 4×10⁻⁵ m², AiMax = 1.7×10⁻⁶ m², kMin = 3.95×10⁴ N/m, rMax = 4×10⁶ N·s/m.
   - Initial values: k = 48,000 N/m, r = 6,000 N·s/m, Aeb = Aet = 1×10⁻⁵ m², Ai = 0.
   - **Process and measurement noise default to 0.0** (`prognostics_model.py` line 110).
   - The example `examples/sim_valve.py` sets `wk = 1` or `wr = 1`. These are demo values, not physical ones.
   - ➡️ ProgPy gives a *structure*, not wear ranges.

## Q7. What the dataset training splits can calibrate

We measured MetroPT-3 and SKAB directly from the files. The MetroPT-3 training split is before 2020-04-01; its first failure is 2020-04-18, so no failure window was used.

| Dataset | Channels (verified) | Real rate | Can calibrate | Cannot calibrate |
|---|---|---|---|---|
| **MetroPT-3** ([UCI](https://archive.ics.uci.edu/dataset/791/metropt+3+dataset)) | 7 analog: TP2 compressor, TP3 panel, H1, DV_pressure, Reservoirs (bar), Motor_current (A), Oil_temperature (°C). 8 digital: COMP, DV_eletric, Towers, MPG, LPS, Pressure_switch, Oil_level, Caudal_impulses | ⚠️ Docs say 1 Hz with 15,169,480 points. The CSV has 1,516,948 rows, median spacing **10 s** (p1–p99: 9–12 s). The index column steps by 10, so the data is decimated | Compressor duty, load/unload band, unloaded pressure decay, header noise, motor current by state (values in the next table) | Station-level physics; stroke time; leak magnitude in our units (a train unit, a different network). 4 failures only. Decay mixes consumption and leak |
| **UCI Hydraulic** ([UCI](https://archive.ics.uci.edu/dataset/447/condition+monitoring+of+hydraulic+systems)) | PS1–6 (bar) and EPS1 (W) at 100 Hz; FS1–2 (l/min) at 10 Hz; TS1–4, VS1, CE, CP, SE at 1 Hz. 2,205 cycles × 60 s | 100/10/1 Hz | Per-cycle feature noise; how graded severity maps to signal shifts. Valve lag levels: 100/90/80/73 % | Any wear *rate* (severity is constant per cycle, in a designed order); any pneumatic magnitude (oil) |
| **SKAB** ([repo](https://github.com/waico/SKAB)) | Accelerometer1/2RMS (g), Current (A), Pressure (bar), Temperature, Thermocouple (°C), Voltage (V), Volume Flow RateRMS (l/min) | **1 s** (from timestamps; not stated in the docs) | Onset *shape* mixture (sharp, linear, step, impulse, exponential, slow vs sudden) | Pressure noise: the anomaly-free `Pressure` channel has only **9 distinct values** in 9,405 rows (sd 0.25 bar), i.e. it is quantised. Valve faults are manual closures, not solenoid stiction |

**MetroPT-3 values from the training split:**
- **Duty:** COMP = 1 means no intake (off or unloaded). The compressor was loaded **11.8 %** of rows. Daily median 7 % loaded.
- **Load/unload band:** loaded segments last a median **109 s** (p10 89 s, p90 158 s). Unloaded segments last a median 1,388 s. During loading, TP3 rises from a median **8.06 to 10.08 bar**. This matches the documented MPG start at 8.2 bar.
- **Unloaded decay:** TP3 slope median **−0.076 bar/min** (p10 −0.158, p90 −0.049).
- **Header noise:** median absolute step between 10 s samples is 0.01 bar.
- **Motor current:** median 5.9 A loaded vs 0.04 A off. ⚠️ The docs say about 7 A loaded and 4 A unloaded; the file disagrees.

**Verdict.**
1. Only MetroPT-3 can calibrate air-supply behaviour: duty, band shape, decay, noise.
2. No dataset can calibrate station wear rates, friction, valve delay or sensor drift.
3. The 10 s decimation hides fast events. Pressure dips from a single stroke (< 1 s) are invisible.

## Q7 addendum 2026-11-24: the bridge (#71), what MetroPT-3 sets on the simulated air supply

Written before any model ran on the calibrated simulator (#62 rule 1). Code: `embodiq/air_bridge.py`; command
`python -m embodiq calibrate-air-supply`. Every value below is measured on MetroPT-3's **training split only** (rows
before 2020-04-01, 445,298 rows, 2020-02-01 to 2020-03-31; no held-out row and no failure report is read; a test
proves it). The train's air unit is not a packaging cell's compressor, so each value is **transferred** by a stated
rule: **kept** (the same quantity in the same unit) or **scaled** (a ratio carried over to the cell's own end
points). Label of every train number: real analogue.

**Method** (on TP3, panel pressure, and COMP; a silence > 60 s between rows ends a stretch; a run of one COMP state
inside a stretch is "complete" when it has a neighbour run on both sides):

| Statistic | Method | Train value (N) |
|---|---|---|
| Load point | TP3 on the last unloaded row before each complete loaded run, median | 8.09 bar (2,850) |
| Unload point | TP3 on the last loaded row of each complete loaded run, median | 10.078 bar (2,850) |
| Loaded run | first loaded row to first unloaded row | median 119 s (p10 99, p90 168; 2,850) |
| Unloaded run | first unloaded row to next loaded row | median 1,397 s (p10 447, p90 2,061; 2,819) |
| Loaded share of rows | COMP inactive | 11.83 % (445,298 rows) |
| Per-cycle loaded share | loaded run / (it + the unloaded run after it) | median 8.2 %, p10 4.7 % (2,796 cycles) |
| Unloaded decay | straight-line slope over unloaded runs ≥ 30 rows, first 3 rows (≈ 30 s settle) left out | median −0.075 bar/min (p10 −0.154, p90 −0.049; 2,624) |
| Pressure noise | 1.4826 × median \|second difference of TP3\| / √6 inside unloaded runs (robust: air-use events left out) | 0.00121 bar (378,234 differences) |

⚠️ TP3 resolves 0.002 bar and the median |second difference| is exactly one step, so the noise value sits at the
sensor's resolution: an upper bound of the real noise. The non-robust sd is 0.0084 bar (the train's own air-use
events; not transferred).

**Transfer to the cell** (status "calibrated" in `embodiq.physics_cell.PARAMETERS` and docs/physics-cell.md §8):

| Name | Value | Unit | Rule | Why |
|---|---|---|---|---|
| `air_line_pressure_noise` | 0.0012 | bar (sd) | kept | the same quantity (a transmitter on a compressed-air supply line); used for HeaderPressure, ReceiverPressure and the whole-cell decay reading |
| `load_pressure` | 6.72 | bar(g) | scaled | f = (8.09 − LPS 7) / (10.078 − 7) = 0.354 of the way from the consumers' limit to the unload point; cell: 6.3 (header set point 6 + regulator headroom 0.3) + 0.354 × (7.5 − 6.3). The train band (8-10 bar) is set for its brakes: copied, or scaled by pressure alone (0.20 × 7.5 = 1.5 bar band), the load point falls below the 6.3 bar the regulator needs |
| `network_leak` | 4.7 | % of delivery | kept as a share | DOE load/unload test (Q4: leak % = 100·T/(T + t) with no demand) on the train's lowest-demand cycles (10th percentile of the per-cycle loaded share). A train always uses some air, so it is an upper bound. Replaces the assumed 5 % |

**Measured, not transferred** (shown side by side): the full duty (11.8 % of rows) and the unloaded decay in bar/min
follow from each system's own consumption and storage volume. The cell's come from its physics, its 5.7 l/s
compressor and its 270 L receiver (K1).

**Why duty and unloaded decay are not transferred** (code review of #62, finding S8, 2026-11-24; the spec asked the
MetroPT-3 training split to set them; owner decides):

1. Duty (loaded share) = air the system uses ÷ what its compressor delivers. Both sides belong to the machine, not
   to the air supply's character: the train's brakes, doors and suspension draw on a compressor sized for them; the
   cell's two cylinders draw on a 5.7 l/s SX 3. The cell's duty (15.8-16.7 %) follows from its physics (strokes ×
   air per stroke + leaks). To make it read 11.8 % we would have to change the cell's consumption or its compressor
   to match a train: tuning the simulator to a number, not transferring a property. The only demand-free part of the
   duty, the leak share at no demand (DOE load/unload test), is transferred (`network_leak` 4.7 %).
2. Unloaded decay (bar/min) = (leak flow + use) × p_atm ÷ the system's air volume (ideal gas, DOE decay test). The
   train's volume is not published, so its −0.075 bar/min cannot be turned into a flow, nor into a cell value,
   without a guessed volume. The cell's own decay at no demand (whole-cell test, 0.059 bar/min) already follows
   from its 270 L receiver, pipe volume and the transferred 4.7 % leak share. The sampled stream also cannot show it:
   unloaded runs last 2-4 min, under one 0.2 h sample.
3. A transfer rule that would be honest: none found. A dimensionless form (decay × volume ÷ delivery, or the
   loaded/unloaded time ratio) needs the train's volume or reduces to the duty again.

Options for the owner: (a) keep as is (recommended: values follow from the cell's physics, labelled "not
transferred" beside the train's); (b) set the cell's demand so its duty reads 11.8 %, labelled "tuned to the train,
not physical"; (c) assume a train volume (e.g. its reservoirs) and transfer the decay as a leak flow, labelled
"assumed volume".

**Not calibrated** (stay as the parameter table says, with why): unload pressure 7.5 bar (assumed, the SX 3 rating;
the train's is its own compressor's), compressor delivery and receiver (claims, K1: the cell's parts), pipe volume,
header set point, regulator droop, headroom and ripple (assumed: no regulator or strokes in the train data), station
pressure sensors (assumed: other devices), receiver temperature drift in a hold (assumed: the train data has no
stopped-compressor hold). Wear ranges stay assumed until pilot data exists; UCI Hydraulic and SKAB inform fault
shapes only.

**Check on the simulator's sample stream** (healthy physics runs, tolerances stated here before the check ran):

| Tolerance | Value | Check |
|---|---|---|
| `band_bar` | 0.05 | lowest / highest ReceiverPressure sample (compressor not stopped) within this of 6.72 / 7.5 bar |
| `leak_share_pp` | 1 | loaded share (CompressorLoadedHours / CompressorRunHours over a 240 h run) − consumption share (AirUsed / 5.7 l/s) within the counter's resolution (1 h / 240 h) + this of 4.7 % |
| `decay_bar_min` | 0.006 | each whole-cell decay at a break within this of (4.7 % × 5.7 l/s + the stations' idle AirFlow) × 1.013 bar / 280 L (≈ 3 × the assumed 0.5 K drift's sd) |
| `scatter_rel` | 0.25 | HeaderPressure scatter within a shift, relative to √(0.003² ripple + 0.0012²) |

Change to the check, logged (2026-11-24, before any model ran on the calibrated cell): the leak-share check was
first stated on the sampled `CompressorState` with 3 binomial standard errors. Samples come every 720 s and the
compressor cycles with a near-fixed period, so the sampled state aliases: on seeds 301-303 (48 h) the sampled leak
share read 1.6, 1.1 and 4.9 % while the compressor's own loaded time gave 4.5 % each time. The check now reads the
published loaded-hours counter over 240 h runs. No calibrated value changed.

**Side by side** (`calibrate-air-supply`, healthy physics seeds 301-302, 240 machine hours each, 2,342 samples;
simulated numbers measured after the values above were committed; no model ran):

| Statistic | Train (real analogue) | Cell set | Simulated (healthy cell) | Within tolerance |
|---|---|---|---|---|
| Air-line pressure noise | 0.00121 bar | 0.0012 bar | header scatter 0.00322 bar (expected √(0.003² + 0.0012²) = 0.00323; ripple assumed) | ✅ |
| Load / unload point | 8.09 / 10.078 bar | 6.72 / 7.5 (assumed) bar | lowest / highest ReceiverPressure 6.721 / 7.501 bar | ✅ |
| Leak share of delivery | 4.7 % (upper bound) | 4.7 % | 4.32 / 4.34 % (counter counts whole hours; 10 min compressor holds per shift) | ✅ |
| No-demand decay | – (train volume unknown) | – | whole-cell decay median 0.059 bar/min, 59 tests, largest gap to expected 0.0045 | ✅ |
| Duty (loaded share) | 11.8 % of rows | not set | 15.8 / 16.7 % | not transferred: the cell uses more of its compressor than the train does |
| Unloaded decay | median −0.075 bar/min | not set | not published at 0.2 h samples (≈ 2-4 min unloaded runs) | not transferred |

⚠️ The calibrated values sit close to the assumed ones they replace (0.5 → 0.78 bar band, 5 → 4.7 % leak,
0.002 → 0.0012 bar noise): the checks above catch gross errors, not the difference between old and new. The header
scatter in samples is mostly the assumed regulator ripple, so the calibrated noise is hard to see in it.

## Q8. Signals a real cell exposes

The owner allows the simulator to drop today's signals. Today's set per pneumatic station: `Running`, `FaultCode`, `StrokeTime`, `ValveCommand`, `ExtendedSensor`, `RetractedSensor`, `InletPressure` (pusher only), `LineSpeed`, `CycleCount`. The air line has `Running`, `FaultCode`, `HeaderPressure`.

"In sim" column: ✅ = today's simulator has it, ❌ = it does not.

### Valve terminals and station sensors

| Signal | Unit | Update rate | Device | Source | Status | In sim |
|---|---|---|---|---|---|---|
| Switching counter per coil, plus limit and "maintenance required" event | count | Acyclic (ISDU 68/76/77); saved hourly and at power-off | SMC EX260-SIL1 IO-Link | [manual p.18–21](https://static.smc.eu/binaries/content/assets/smc_global/product-documentation/operation-manuals/en/om_ex260-io-link_en-c.pdf) | claim; does not count while a fault is active | ❌ (only CycleCount) |
| Valve ON/OFF counter limit exceeded (count saved every 30 s) | flag | Cyclic diagnostic bit | SMC EX600 PROFINET | [manual p.36–37, 66–68](https://static.smc.eu/binaries/content/assets/smc_global/product-documentation/operation-manuals/en/om_ex600-spn1-2_profinet_en.pdf) | claim | ❌ |
| Coil open circuit / short circuit, per output | bit | Event / cyclic diagnostic | EX260, EX600 | same | claim | ❌ |
| Valve supply over/undervoltage, over-temperature | flag | Event | EX260, EX600, Festo CPX-AP-I | same; [CPX-AP-I](https://ftp.festo.com/Public/PNEUMATIC/SOFTWARE_SERVICE/Documentation/2020/EN/CPX-AP-I_EN.PDF) | claim | ❌ |
| Coil current; measured valve switching time | A; ms | – | none found | – | ❌ no vendor exposes them | ❌ |
| Per-valve port pressure, temperature (VTEM only) | bar, °C | unverified | Festo VTEM | [catalog](https://ftp.festo.com/public/pneumatic/SOFTWARE_SERVICE/Documentation/2019/EN/VTEM_EN.PDF) | claim | ❌ |
| Station flow, pressure, temperature | l/min, bar, °C | 1.5 ms minimum IO-Link cycle (unverified) | Festo SFAM | [datasheet](https://ftp.festo.com/Public/PNEUMATIC/SOFTWARE_SERVICE/Datasheet/EN_US/563796.pdf) | claim | ❌ |
| Totalised air consumption | l | Acyclic | Festo SFAM | same | claim | ❌ |
| Flow + totaliser (+ pressure and temperature on PF3A8) | l/min, L | 3.3 ms cycle; switch-output response 1–5 s | SMC PF3A | [catalog](https://static.smc.eu/pdf/PF3A7_H-E_EU.pdf) | claim | ❌ |
| Station pressure (14 bit) | bar | 3 ms cycle, 3 ms rise | Festo SPAU | [datasheet](https://ftp.festo.com/Public/PNEUMATIC/SOFTWARE_SERVICE/Datasheet/EN_US/8001211.pdf) | claim | ◐ pusher inlet only |
| Station pressure | MPa | 2.3 ms cycle, ≤ 1.5 ms delay | SMC ISE20B-L | [manual](https://static.smc.eu/binaries/content/assets/smc_global/product-documentation/installationmaintenance-manuals/en/im_z_ise20b-l_tf2z063en-a.pdf) | claim | ◐ |
| Piston position (12 bit, 0.05 mm resolution) + 4 switch points | mm | 1 ms | Festo SDAT-MHS | [datasheet](https://ftp.festo.com/public/PNEUMATIC/SOFTWARE_SERVICE/DataSheet/EN_GB/1531267.pdf) | claim | ❌ (only end bits) |
| Piston position + OUT1–4 | mm | 1 ms | SMC D-MP | [catalog](https://ca01.smcworld.com/catalog/New-products-en/mpv/es20-257-d-mp/data/es20-257-d-mp.pdf) | claim | ❌ |
| End position, reed or solid state | bit | Switch: 1.2 ms operate | SMC D-A93 / D-M9 | S3 | claim | ✅ |
| Flow, consumption, pressure; standby pressure-drop leak test; auto shut-off | l/min, l, bar | unverified | Festo MSE6-E2M | [datasheet](https://ftp.festo.com/Public/PNEUMATIC/SOFTWARE_SERVICE/Datasheet/EN_US/3990296.pdf) | claim | ❌ |
| Flow, accumulated flow, pressure, temperature; standby pressure | L/min, L, kPa, °C | OPC UA history ≥ 100 ms | SMC AMS20/30/40/60 | [manual](https://static.smc.eu/binaries/content/assets/smc_global/product-documentation/operation-manuals/en/om_ams_20-30-40-60_oma1007en-e.pdf) | claim | ❌ |

### PLC, compressor and packaging line

| Signal | Unit | Update rate | Device | Source | Status | In sim |
|---|---|---|---|---|---|---|
| Cylinder reach/leave timeout alarm (default T#5s); errors 16#8400–8409 | – | PLC scan | Siemens LBC `LBC_TwoWayActuator` | [library manual](https://cache.industry.siemens.com/dl/files/175/109792175/att_1108212/v1/109792175_LibraryOfBasicControls_LBC_V1_1_0_en.pdf) | confirmed; outputs no measured time | ✅ (FaultCode 104) |
| Measured move time to base / work | LREAL | PLC scan | Beckhoff TF8560 `FB_ActuatorBase` | [Infosys](https://infosys.beckhoff.com/content/1033/tf8560_plastic_technology_functions/16231718027.html) | confirmed | ✅ (StrokeTime) |
| Compressor net pressure; element outlet temperature | bar, °C | unverified | Atlas Copco Elektronikon Mk5 | [brochure](https://www.atlascopco.com/content/dam/atlas-copco/local-countries/romania/documents/ct-brochures-/Elektronikon_Mk5_Touch_Controller.pdf) | claim | ◐ (HeaderPressure only) |
| Running h, loaded h, motor starts, load-relay count | h, count | unverified | Elektronikon | secondary host | unverified | ❌ |
| Airend discharge temperature, service h, load h, last 200 events | °C, h | unverified | Kaeser SIGMA CONTROL 2 | [Kaeser](https://www.kaeser.com/int-en/products/controller/compressor-controller) | claim | ❌ |
| Flow, pressure, dew point upload | – | every 5 min (Uptime tier) | Atlas Copco SMARTLINK | [page](https://www.atlascopco.com/en-us/compressors/service/efficiency/compressor-monitoring) | claim | ❌ |
| Compressor state: Stopped / Starting / Stopping / Unloaded / Loading / Unloading / Loaded | enum | – | OPC 40250-1 Compressed Air Systems | [spec](https://reference.opcfoundation.org/specs/OPC-40250-1/6) | paper (spec) | ❌ |
| Station-level compressed air: RunningTime, LoadedTime, UnloadedTime, GaugePressure, VolumeFlowRate, DewPoint, Power, Energy, Current | – | – | OPC 40250-1 | same | paper (spec) | ❌ |
| PackML state (Idle, Starting, Execute, Held, Suspended, Stopped, Aborted …) and mode (Produce, Maintenance, Manual) | enum | – | OPC 30050 PackML | [spec](https://reference.opcfoundation.org/specs/OPC-30050/full) | paper (spec) | ❌ (Running bool only) |
| PackML Admin: ProdProcessedCount, ProdDefectiveCount, StopReason, Warning, StateCumulativeTime; Status: CurMachSpeed, EquipmentBlocked/Starved | count, s, packs/min | – | OPC 30050 | same | paper (spec) | ◐ (LineSpeed, CycleCount) |
| MachineryItemState (NotAvailable, OutOfService, NotExecuting, Executing); OperationCycleCounter, PowerOnDuration | enum, count, s | – | OPC 40001-1 Machinery | [spec](https://reference.opcfoundation.org/specs/OPC-40001-1/full) | paper (spec) | ❌ |

**Notes.**
- OPC 40223 (pumps) does not cover compressors; OPC 40250-1 does, at station level.
- IO-Link devices map to OPC UA through OPC 30120.
- No OPC or VDMA spec standardises cylinder travel time. It lives only in vendor PLC blocks.
- Real terminals report *flags and counters*, not coil current or measured shift time. Counters are often acyclic and saved slowly, so they can roll back after a power loss.
- Pressure and position update every 1–3 ms. Flow outputs are filtered over 0.05–5 s.
- Not opened: Emerson/Aventics AES diagnostics (login wall), compressor Modbus register maps (Elektronikon MkIV guide 9820 3582 02, Kaeser SC2 map) and all Modbus poll rates.

## Recommendation (not fact; owner decides)

1. **Use the part set above** and the SMC speed chart (≈ 580 mm/s for ø32, 0.5 MPa, 50 % load) as the first validation test. Only then set the meter-out C to reach 300–400 ms.
2. **Model the header behind a regulator.** The compressor cycles in its own band; the regulator holds the cell at 6 bar. A supply-side fault (D) then shows at the cell only once the receiver falls below the set point. This is engineering reasoning, not a sourced fact.
3. **Make each fault a physical quantity, with a damage law taken from the evidence:**
   - **A, leak:** leak C or area. Onset as a Poisson event (≈ 1.8 %/fitting per 6 months, derived); growth constant per hour or per cycle (NASA form). Size range 1/64″–1/16″ (DOE table).
   - **B, sensor:** a switch-point offset in mm (random walk or step for mount slip; assumed). Dead contacts: reed life is load-dependent, minimum 2×10⁶ operations at 24 V/10 mA.
   - **C, friction:** Fs, Fc and the viscous term multiplied by a factor that grows with friction work (ṙ = w·|F·v|). Upper bound about 5–20× (dry vs lubricated).
   - **D, supply:** compressor FAD loss, or a header leak C.
   - **E, valve:** extra delay that grows. Failure at off-time > 2.5× catalog (ISO 19973-2 Amd 1), with a higher stick chance after long rest (the 24 h test).
4. **Draw every wear rate per run from a wide, log-uniform range.** Record it only in ground truth. Mix in shapes from SKAB's set (step, linear, impulse, exponential). The physics will bend linear damage into nonlinear stroke time, as NASA showed.
5. **Calibrate air-supply noise, duty and decay against MetroPT-3 training data.** Do not tune station wear on any public dataset.
6. **Add the real signals that matter most for diagnosis:**
   - per-coil switching counter;
   - station flow and totalised consumption (it separates A from C and E);
   - compressor load state and loaded hours (OPC 40250-1 enum);
   - PackML state and stop reason.

   Optional: an IO-Link position sensor on P1.

## What this cannot prove

- **Proxy friction.** Friction values come from other cylinders (DNGU-32, CM2L25). Spread between makers is up to 7×. Our DSBC and DSNU values are unknown.
- **No growth curves.** No source gives measured growth of friction, leaks, stiction or sensor drift. All wear-rate ranges are assumptions, even when their structure is published.
- **Vendor values are claims.** Several values conflict between datasheet and catalog: cushion 17 vs 20 mm, VUVG timing, SMT-8M timing. Some valve life values were seen only as snippets.
- **The validation target is coarse.** The SMC speed chart is a bar chart read by eye (±25 mm/s). It covers one pressure and one load.
- **MetroPT-3 is a train air unit.** Its band (8–10 bar), duty and decay describe that machine, not a packaging plant.
- **Equations are validated in their papers, not with our parameters.** Richer & Hurmuzlu's equation numbers are unchecked (paywalled). Cushioning, meter-out C, dead volumes and the regulator are assumed.
- **Real performance still needs pilot data** from the target cell.
