# Training a diagnosis model and choosing its confidence level

Research date: 2026-11-20. Public sources only: papers (arXiv, PHM Society, IEEE, journals), NASA NTRS, FAA, standards preview pages, official library docs and LICENSE files (checked with the GitHub API), and vendor manuals. Nothing was installed, trained or tested. Vendor statements are marked **vendor claim**. "Unverified" means we could not confirm it from a primary source. Not legal advice; check licenses with counsel before shipping.

Builds on [industrial diagnosis models](2026-11-19-industrial-diagnosis-models.md). That note covers open time-series and LLM models. It is not repeated here.

**Planned demo (context).** A simulated packaging cell: conveyor → pneumatic pusher → pneumatic case sealer, on one shared air line. Five faults all end in the same PLC transfer-timeout alarm:

| ID | Fault | Shape | Key symptom |
|---|---|---|---|
| A | Air leak | gradual | pressure falls |
| B | Extended end-position sensor dead | sudden | no "extended" signal |
| C | Guide friction | gradual | slower stroke, pressure OK |
| D | Shared compressor drop | sudden | two stations slow at once |
| E | Valve sticking | intermittent | **never trained**; tests "unfamiliar pattern" |

Plan: train a gradient-boosted tree classifier on ~10k simulated incidents (random severity, noise, sensor dropout). Wrap it with conformal prediction, so it returns a **set** of likely causes at a chosen coverage (80/90/95%).

## Plain-English summary

- ✅ **Training our own model is justified.** No open pretrained model classifies causes for pneumatic actuators or packaging machines. Open fault-diagnosis foundation models (UniFault, RmGPT) target bearings and rotating machinery ([UniFault](https://arxiv.org/abs/2504.01373v2), [RmGPT](https://arxiv.org/abs/2409.17604)).
- ⚠️ **Simulation-only models lose a lot on real machines.** Reported drops: 96.8% → 70.0% (robot rig) and 0–54% vs 66–100% (hydraulic pump, uncalibrated vs calibrated twin) ([Chen et al.](https://arxiv.org/html/2505.21046v1), [Dong et al.](https://arxiv.org/html/2512.19280v1)). Calibrating the simulator on healthy real data is the biggest single fix.
- ⚠️ **Real labelled faults are rare, and work orders are noisy labels.** CMMS failure-mode fields are often missing or wrong ([Hodkiewicz & Ho 2016](https://www.emerald.com/insight/content/doi/10.1108/JQME-04-2015-0013/full/html)). Expert taggers agree only moderately on classification (κ = 0.66) ([NIST, Hastings et al.](https://www.nist.gov/publications/agreement-behavior-isolated-annotators-maintenance-work-order-data-mining)).
- ✅ **Conformal prediction fits this plan, and one paper does nearly the same thing.** ONERA/ArianeGroup used simulated valve-actuator data, gradient boosting, an out-of-distribution filter and 90% diagnosis coverage ([Basora et al., PHME 2026](https://papers.phmsociety.org/index.php/phme/article/view/4894)).
- ⚠️ **The guarantee only holds when real data look like the calibration data.** Under a regime shift, coverage fell from 95% to 83% ([Bui 2026](https://engrxiv.org/preprint/view/7905)). A coverage level measured on simulation is **not** a real-plant guarantee.
- ✅ **"Ambiguity group" is the established industry analogue of a prediction set.** NASA defines it as the set of failure modes that diagnostics "cannot further isolate". NASA SLS states targets as set size vs % of cases: 1 item ≥95%, ≤2 items ≥97%, ≤4 items 99% ([NASA NTRS 20160006984](https://ntrs.nasa.gov/api/citations/20160006984/downloads/20160006984.pdf)). The analogy is our inference; no source compares the two.
- ✅ **Our 5 faults are all listed in vendor troubleshooting tables.** Common faults missing from the demo: clogged filter or silencer, mis-set flow control, kinked tubing, solenoid coil failure, shifted sensor ([Festo DSBC](https://docs.rs-online.com/f65d/A700000014065621.pdf), [SMC](https://www.smcworld.com/support/faq/en/pdf/guide/b02-en.pdf); vendor).
- ✅ **Gradient-boosted trees are the right first choice at ~10k rows.** Trees beat neural nets on medium tabular data (~10k samples) ([Grinsztajn et al., NeurIPS 2022](https://papers.nips.cc/paper_files/paper/2022/file/0378c7692da36807bdec87ab043cdadc-Paper-Datasets_and_Benchmarks.pdf)). LightGBM is MIT, XGBoost and CatBoost Apache-2.0. All handle missing sensors natively.

## 1. Why train our own model

- No open model we found takes pneumatic or packaging-machine signals and returns a fault cause. The prior note reached the same result for general industrial diagnosis ([2026-11-19 note](2026-11-19-industrial-diagnosis-models.md)).
- **UniFault** is a "fault diagnosis foundation model from bearing data", pretrained on over 6.9 million samples ([arXiv 2504.01373](https://arxiv.org/abs/2504.01373v2)). Code is MIT ([GitHub](https://github.com/emadeldeen24/UniFault)). A "Tiny" checkpoint is linked through a short URL; its license is unverified.
- **RmGPT** targets rotating machinery. It reports 82% accuracy in 16-class one-shot tests ([arXiv 2409.17604](https://arxiv.org/abs/2409.17604)). Code is MIT ([GitHub](https://github.com/Pandalin98/RmGPT)). Released weights: unverified.
- A **bleed-air-system** model (aircraft pneumatics) transfers between aircraft types. The abstract gives no numbers. Weight release is unverified ([arXiv 2504.09090](https://arxiv.org/abs/2504.09090)).
- ⚠️ These models read high-rate vibration-type signals. Our cell reports a few low-rate tabular features per incident (stroke time, pressure, sensor states). They do not match our input.

## 2. Does simulation-trained diagnosis transfer to real machines?

**Quantitative results (sim → real).**

| Study | System | Simulation only, on real data | With mitigation | Mitigation |
|---|---|---|---|---|
| [Chen, Fu, Zeng, ICCAD 2025](https://arxiv.org/html/2505.21046v1) | Robot fault rig. 3,600 sim / 90 real sequences | CNN 96.78% sim → 70.00% real. LSTM 92.22% → 56.00% | CNN 80.22% | Domain adaptation (DANN, unlabelled real data). Training on 90 real only gave 14–18% |
| [Dong, Tao, Liu 2025](https://arxiv.org/html/2512.19280v1) | Hydraulic piston pump. 3 real fault classes, 480 real samples | 0–54% (uncalibrated twin) | 66–100% | Twin calibrated on **healthy** real data only |
| [Wang, Taal, Fink](https://arxiv.org/abs/2107.01849) | CWRU bearings; wind turbine | 59.6%; 60.9% (balanced acc.) | 82.3%; 70.8% | Unsupervised domain adaptation. Authors: "a domain gap is still inevitable" |
| [Karhinen et al., EAAI 2026](https://research.aalto.fi/en/publications/data-driven-torsional-vibration-based-fault-diagnosis-of-large-in/) | 20-cylinder gas engine (Wärtsilä) | — | 100% detection, 95.7% classification | Domain randomization + feature alignment + semi-supervised. ⚠️ Only one real fault condition |
| [Xia et al. 2026](https://arxiv.org/html/2603.07054v1) | Induction motor | no baseline given | 75–82% (1 real sample/class); 86–88% (10) | Twin + few real labels. Authors: direct fine-tuning on a few samples "may fail to ensure stable performance" |

- ➡️ Our synthesis, not a measured benchmark: sim-only lands around 45–70% on real data. Calibration or adaptation brings it to roughly 70–95%.
- **Domain randomization** comes from robotics vision: randomize simulator parameters so the real world looks like one more variation ([Tobin et al. 2017, arXiv 1703.06907](https://arxiv.org/abs/1703.06907)). Our randomized severity, noise and dropout are this idea. Only the gas-engine study above tests it on machine faults.

**Pneumatics specifically.**

- Physically injected leaks on an SMC pick-and-place platform (17 actuators, 132 leak faults) were classified at 96.84% from flow, 89.47% from pressure ([Yu et al., Int. J. Fluid Power 2026](https://journals.riverpublishers.com/index.php/IJFP/article/download/28543/23790?inline=1)). These were real faults, not simulated.
- Closest packaging evidence: tea packaging machines, piston stroke speed from Hall-effect sensors. An ensemble reached 88.4% on air-leak detection "based on the limited data collected" ([Barakat et al., JQME 2024](https://emerald.com/insight/content/doi/10.1108/JQME-02-2023-0016/full/html)).
- NASA's pneumatic valve testbed could inject only leaks. Friction and spring faults "cannot easily be injected". NASA states "leaks are the most common faults found in pneumatic valves" ([Kulkarni et al., IJPHM 2018](https://pmc.ncbi.nlm.nih.gov/articles/PMC7398137/)).
- DAMADICS is a pneumatic control-valve actuator benchmark. It has a Simulink fault simulator (about 19 faults, including friction, leakage and supply pressure drop) and real sugar-factory data from 2001 ([DAMADICS site](https://iair.mchtr.pw.edu.pl/Damadics), [summary](https://arxiv.org/pdf/2010.07014)). Exact fault list and real-event count: unverified.
- ❌ We found no study that validates a simulation-trained model on **real friction** faults in pneumatics. Fault C will be the hardest to validate on hardware.

## 3. How scarce are labelled faults in real plants?

- "Faults are, however, rare in real-world complex and safety critical systems." Recordings "are often unlabeled", because naming the fault "can be difficult even for experienced domain experts" ([Wang, Taal, Fink](https://ar5iv.labs.arxiv.org/html/2107.01849)).
- Labelled fault data are "often impractical to obtain" ([Dong et al.](https://arxiv.org/abs/2512.19280); also [Yu et al.](https://journals.riverpublishers.com/index.php/IJFP/article/download/28543/23790?inline=1)). No source gave a per-machine count of labelled faults per year (unverified).

**CMMS work orders as labels.**

- Work orders "frequently contain missing or incorrect functional location, failure mode, maintenance action and WO status fields" ([Hodkiewicz & Ho, JQME 2016](https://www.emerald.com/insight/content/doi/10.1108/JQME-04-2015-0013/full/html)).
- Labelling choices change the numbers a lot. For one asset, MTBF ranged from 97 to 226 days depending on how work-order text was mapped. Data: 14,508 and 89,259 work orders ([Bikaun & Hodkiewicz, PHME 2021](https://papers.phmsociety.org/index.php/phme/article/view/2950)).
- Six experts agreed well on word aliases (Fleiss κ = 0.85) but less on concept classification (κ = 0.66). Classification is the step that becomes the label ([Hastings, Sexton, Brundage, Hodkiewicz, PHM 2019](https://www.nist.gov/publications/agreement-behavior-isolated-annotators-maintenance-work-order-data-mining)).
- Offshore FPSO data: "many reports do not have any failures codes entered, since they were not known at the time". Text was 58.7% Norwegian, 22.6% English, 13.2% mixed ([Özgöbek et al.](https://ceur-ws.org/Vol-2316/paper5.pdf)).
- Vendor claim: technicians under time pressure skip optional failure codes ([Tractian glossary](https://tractian.com/en/glossary/failure-code)).
- ➡️ Recommendation: use work orders to **find** candidate incidents. Confirm the cause with the technician before using it as a label.

## 4. Conformal prediction for fault diagnosis

**What it guarantees.** Split conformal prediction guarantees 1−α ≤ P(true cause ∈ set) ≤ 1−α + 1/(n+1) ([Angelopoulos & Bates, arXiv 2107.07511](https://arxiv.org/abs/2107.07511), eq. 1).

- It needs calibration data that are **exchangeable** with live data.
- Coverage is **marginal**: averaged over all incidents, not per fault class.
- α is "user-chosen". The tutorial gives no rule for picking it; all its examples use α = 0.1.
- Calibration size: ~1,000 points give realized coverage of typically 0.88–0.92 at a 90% target. Holding the slack to ±0.05 needs n = 102; ±0.01 needs n = 2,491 (same tutorial, Sec. 3.2).

**Fault-diagnosis papers.**

| Paper | System | Coverage used | Set size | Notes |
|---|---|---|---|---|
| [Basora et al., PHME 2026](https://papers.phmsociety.org/index.php/phme/article/view/4894) | Space-launcher electric valve actuators, **physics-based simulation**, gradient boosting | 90% (plus FDR 0.2, OOD false alarm 0.1) | larger for "near-nominal" faults | Achieved 0.99 coverage on test and shifted test2. Near-nominal faults stay ambiguous; authors call it "structural". No rationale for 90% |
| [Chen & Zeng, PHME 2026](https://papers.phmsociety.org/index.php/phme/article/view/4988) | Welding defects | **α tuned to minimize cost** | non-singleton sets go to a human | Costs: missed fault 3000, false alarm 30, human check 20/41. Marginal CP let defect recall fall to 6.87%; class-conditional kept 86.89% |
| [Mei et al., arXiv 2508.01208](https://arxiv.org/html/2508.01208v1) | Bearings, cross-domain, 4 classes | swept 10–90% | 3.0–3.8 of 4 at 90% | Nearly useless sets at 90% under domain shift |
| [Alstom, arXiv 2508.09054](https://arxiv.org/html/2508.09054) | Railway track circuits, 10 classes | 99% | mean 1.06 | Empty set read as "new unknown anomaly". No rationale for 99% |
| [Bui, engrXiv 2026](https://engrxiv.org/preprint/view/7905) | Hydraulic rig (UCI) | 95% | 13.7 (RF) vs 103.9 (LR) of 144 | Regime shift cut coverage to 0.83 |

- ➡️ 90% is the common default. 95% and 99% also appear. **No paper justifies its level** except the welding paper, which picks α by expected cost.
- Set size depends heavily on the model and on shift (13.7 vs 103.9 above). Check set-size histograms, not only averages ([tutorial Sec. 3.1](https://arxiv.org/abs/2107.07511)).

**Per-class coverage.** Mondrian (class-conditional) CP calibrates each class separately ([Vovk, ACML 2012](https://proceedings.mlr.press/v25/vovk12.html)). It protects rare faults (see welding result). It needs enough calibration data per class. Clustered CP pools similar classes when data are thin ([Ding et al., NeurIPS 2023](https://arxiv.org/abs/2306.09335)).

**Distribution shift.**

- Weighted CP handles covariate shift only when the likelihood ratio is known ([Tibshirani et al. 2019](https://arxiv.org/abs/1904.06019); tutorial calls it "somewhat restricted").
- "Beyond exchangeability" methods give "substantially less loss of coverage" under drift ([Barber et al., arXiv 2202.13415](https://arxiv.org/abs/2202.13415)).
- Adaptive conformal inference hits the target coverage "over long-time intervals", not per incident ([Gibbs & Candès, arXiv 2106.00170](https://arxiv.org/abs/2106.00170)). It needs confirmed causes to update, so it fits a later stage with real feedback.
- In the papers above, cross-domain coverage held only with target-domain calibration labels or mild shift.

**Unfamiliar patterns (fault E).**

- Standard CP under-covers when unseen causes appear, roughly in proportion to how often they appear ([Xie et al., arXiv 2510.13037](https://arxiv.org/abs/2510.13037); read from summary only, unverified).
- An empty set is not a calibrated novelty test. Basora and a related space-launcher paper use a **separate** out-of-distribution stage before diagnosis ([arXiv 2507.13022](https://arxiv.org/abs/2507.13022)).
- Conformal outlier p-values control the false-alarm rate at α, and allow FDR control across many tests ([Bates et al., Ann. Stat. 2023](https://arxiv.org/abs/2104.08279)).

**Libraries (LICENSE checked via GitHub API).**

| Library | License | Latest | Fit |
|---|---|---|---|
| [MAPIE](https://github.com/scikit-learn-contrib/MAPIE) | BSD-3-Clause ✅ | v1.6.0 (2026-10-19) | Split conformal classifier (LAC, top-k, APS, RAPS). Group-conditional coverage on user-defined groups. Risk control. Class-wise Mondrian for classification: unverified |
| [crepes](https://github.com/henrikbostrom/crepes) | BSD-3-Clause ✅ | v0.9.1 (2026-06-12) | "standard and Mondrian conformal classifiers", p-values, wraps any sklearn-style model |
| [TorchCP](https://github.com/ml-stat-Sustech/TorchCP) | **LGPL-3.0** ⚠️ | 1.2.1 (PyPI) | PyTorch-first. Class-conditional, clustered, weighted CP. LGPL adds obligations if modified or redistributed |

## 5. How to choose coverage in practice

**Ambiguity groups: the industry analogue.**

- NASA: an ambiguity group is "a collection of functions or failure modes for which diagnostics can detect a fault and can isolate the fault to that collection, yet cannot further isolate the fault to any subset". "An optimal ambiguity group is estimated to be four to five LRUs" ([NASA NTRS 20160006984](https://ntrs.nasa.gov/api/citations/20160006984/downloads/20160006984.pdf), verified).
- NASA SLS targets, same source: isolate to 1 item ≥95% of the time, to ≤2 items ≥97%, to 3–4 items 99%. False isolation ≤1%. Detection ≥99% of FMEA failure modes. Documented "ambiguity resolution procedures" finish the job by hand.
- A "typical" flight-line built-in-test spec: 1 LRU in 90% of cases, ≤2 in 95%, ≤3 in 100% ([Ilarslan & Ungar, IEEE I&M Mag. 2016](https://www.corrosion-protect.com/wp-content/uploads/2018/07/Mitigating-the-Impact-of-False-Alarms-in-Military-System-Final-Proof-R1.pdf), third-party copy). The authors say "typical"; it is not a standard.
- NASA TEAMS-RT reports each failure mode as "good", "bad", "suspect" ("by definition an ambiguity group") or "unknown" (no test result) ([Ferrell, NASA KSC](https://ntrs.nasa.gov/api/citations/20100036468/downloads/20100036468.pdf)). "Unknown" matches our missing-sensor case.
- ➡️ Our inference: an ambiguity group is deterministic (faults consistent with pass/fail tests). A conformal set is statistical (covers the true cause in ≥1−α of cases). Industry specs fix **set size vs %**. So report our sets the same way: "X% single cause, Y% ≤2 causes, misses ≤Z%".

**Cost of a wrong or over-wide diagnosis.**

- Avionics removals were "on the average, twice the number of confirmed failures" ([FAA DOT/FAA/CT-82/129, 1982](https://rosap.ntl.bts.gov/view/dot/92282/dot_92282_DS1.pdf)). "Improper diagnosis" is listed as a cause.
- F-16 avionics no-fault-found (NFF) rates were 30–63% by unit type. If isolation to one LRU is 90%, about 15% extra NFF follows; at 80%, over 20% ([Ilarslan & Ungar](https://www.corrosion-protect.com/wp-content/uploads/2018/07/Mitigating-the-Impact-of-False-Alarms-in-Military-System-Final-Proof-R1.pdf)).
- ➡️ Lesson: if technicians **replace** every part in the set, a wide set costs parts and NFF. If they **check** each item (look, listen, swap a sensor), a wide set costs minutes. The right coverage depends on which one happens.
- Share of repair time spent on diagnosis: no primary source found (unverified).

**Decision theory.**

- Chow's reject rule is optimal only when class probabilities are known exactly (Chow 1970, IEEE Trans. Inf. Theory 16(1):41–46, [doi](https://doi.org/10.1109/TIT.1970.1054406)).
- Cost-sensitive learning: decide by minimum expected cost from a cost matrix; the best threshold depends on the costs ([Elkan, IJCAI 2001](https://ijcai.org/proceedings/2001/133)).
- Conformal risk control bounds any monotone loss, not only "miss" ([Angelopoulos et al., arXiv 2208.02814](https://arxiv.org/abs/2208.02814)). So a missed compressor drop (D) can cost more than a missed sensor (B).
- Conformal decision theory calibrates decisions directly for risk ([Lekeufack et al., arXiv 2310.05921](https://arxiv.org/abs/2310.05921)).
- Human study, 600 participants: conformal sets beat fixed top-3 lists at equal coverage (~92–98%). Larger sets lowered accuracy (56.9% vs 59.1% at mean size 2.77 vs 2.49), mainly through fewer single-cause sets ([Cresswell et al., ICML 2024](https://arxiv.org/abs/2401.13744)).

**Standards.**

- ISO 13379-1:2012 rates "diagnosis confidence" on a 1–5 verbal scale, from "remote likelihood" to "virtually certain". It flags failure modes whose symptoms "are not distinguishable" ([preview](https://cdn.standards.iteh.ai/samples/39836/30bb973655944d23881a0f819e01416e/ISO-13379-1-2012.pdf)). The 2025 draft adds a "confidence factor determination" clause and annex; contents unverified ([TOC](https://cdn.standards.iteh.ai/samples/iso/iso-fdis-13379-1/361f0418966546118a58f5924cadb419/redline-iso-fdis-13379-1.pdf)). No numeric coverage is prescribed in what we saw.
- ISO 13374-1 health assessment "diagnoses any faults". "Previous health assessments should be audited for accuracy, and root cause information added upon its discovery" ([preview](https://cdn.standards.iteh.ai/samples/21832/4f282cf6f5594b73be0bbca7590719f1/ISO-13374-1-2003.pdf)). This supports measuring coverage against confirmed causes.
- ISO 17359:2018 covers setting up a condition monitoring programme, including cost-benefit analysis ([preview](https://webstore.ansi.org/preview-pages/ISO/preview_ISO+17359-2018.pdf)). No uncertainty-presentation guidance found (unverified).
- IEEE 1232 (AI-ESTATE) is an interface standard for diagnostic reasoners. No coverage level found. Status "inactive-reserved" is from a search snippet (unverified).
- MIL-HDBK-2165 thresholds and aircraft Fault Isolation Manual (ATA iSpec 2200) cause-ordering practice: no primary text found (unverified).

## 6. Pneumatic failure modes: are our 5 faults realistic?

**Vendor troubleshooting tables (vendor claims).**

- Festo DSBC: irregular motion from over-throttled exhaust, high cushioning, dirty rod, low supply pressure, low lubricant, guide not parallel. Position sensing fails from a defective or wrong switch, temperature, or nearby magnetic parts ([Festo DSBC manual](https://docs.rs-online.com/f65d/A700000014065621.pdf); same in [DSBG](https://docs.rs-online.com/fbae/A700000014065665.pdf)).
- SMC trouble check sheet: clogged filter, pressure fluctuation, clogged silencer (back pressure), "foreign matter caught in solenoid valve", piston-seal wear (constant leak at the silencer), bent tubing, mis-set speed control, side load from off-centre guides ([SMC](https://www.smcworld.com/support/faq/en/pdf/guide/b02-en.pdf)).
- SMC inspection: minimum operating pressure must not rise (friction indicator). Cycle time must not change. Check rod-seal leaks and that switch position "does not deviate" ([SMC](https://www.smcworld.com/upfiles/maint/other/M-E21-1-act-inspection-E.pdf)).
- SMC valves: operate "at least once every 30 days to prevent malfunction". Causes: foreign matter in the armature, swollen poppet (wrong oil), condensate, broken lead wire ([SY100](https://www.smcworld.com/upfiles/manual/en-jp/files/SY100-OME0003.pdf), [VX](https://static.smc.eu/binaries/content/assets/smc_global/product-documentation/installationmaintenance-manuals/en/im_vx3_tf2z306en.pdf)).

**Frequency.**

- Leaks waste "20-30% of a compressor's output" in poorly maintained plants; target <10%. Most common sites: "couplings, hoses, tubes, and fittings", regulators, traps and joints. Leaks also drop system pressure ([Compressed Air Challenge Fact Sheet 7, 2026](https://www.compressedairchallenge.org/data/sites/1/media/library/factsheets2026/fact-sheet-7-compressed-air-system-leaks_updated2026.pdf)).
- NASA: leaks are the most common pneumatic valve fault ([Kulkarni et al.](https://pmc.ncbi.nlm.nih.gov/articles/PMC7398137/)).
- FMD-2016 sample: one source gives "seal failure" as 72% of a generic actuator's failures (48 parts) ([Quanterion sample](https://www.quanterion.com/wp-content/uploads/2015/12/FMD-2016-1.pdf)). Pneumatic-specific shares are paywalled (unverified). We found no failure-rate ranking across all five of our faults.

**Realism check (our judgement from the tables).**

| Fault | Realistic? | Note |
|---|---|---|
| A air leak | ✅ common | Pick a location. Fitting/tube leak lowers pressure. Piston-seal leak shows as constant exhaust. |
| B sensor dead | ✅ | Docs list "shifted / misaligned / magnetic interference" more than "dead". |
| C friction | ✅ | Real symptom: higher minimum pressure, slower stroke. Hardest to validate on hardware. |
| D supply drop | ✅ | Plausible on a shared line. |
| E valve sticking | ✅ | Foreign matter, swollen poppet, long idle. |

**Common faults missing from the demo:** clogged filter or regulator drift; clogged exhaust silencer; flow control mis-set after maintenance; cushioning mis-set; kinked tubing; solenoid coil or wiring failure (sudden, electrical); water in the air; loose mounting; shifted sensor.

## 7. Gradient-boosted trees vs neural nets

- Trees stay state-of-the-art on medium tabular data (~10k samples), across 45 datasets ([Grinsztajn et al., NeurIPS 2022](https://papers.nips.cc/paper_files/paper/2022/file/0378c7692da36807bdec87ab043cdadc-Paper-Datasets_and_Benchmarks.pdf)).
- Across 176 datasets, the gap is often negligible; light GBDT tuning matters more than model family. GBDTs handle skewed and irregular features better. TabPFN did best on average for small sets ([McElfresh et al., NeurIPS 2023](https://arxiv.org/abs/2305.02997)).
- GBDTs "are still strong contenders"; deep learning catches up with large budgets and ensembling; foundation models "excel on smaller datasets" ([TabArena, NeurIPS 2025](https://arxiv.org/abs/2506.16791)).
- ❌ TabPFN code is Apache-2.0, but TabPFN-2.5 to 3.5 weights are **non-commercial**. TabPFN-2 weights use the Prior Labs License (Apache-2.0 plus attribution) ([README](https://github.com/PriorLabs/TabPFN)).
- **Missing sensors.** LightGBM handles NaN by default ([docs](https://lightgbm.readthedocs.io/en/latest/Advanced-Topics.html)). XGBoost learns branch directions for missing values ([FAQ](https://xgboost.readthedocs.io/en/stable/faq.html)). scikit-learn HistGradientBoosting has built-in NaN support ([docs](https://scikit-learn.org/stable/modules/ensemble.html)). ⚠️ This only helps for dropout patterns seen in training.

| Library | License | Latest |
|---|---|---|
| [LightGBM](https://github.com/lightgbm-org/LightGBM) (repo moved from microsoft/) | MIT | v4.7.0 (2026-07-18) |
| [XGBoost](https://github.com/dmlc/xgboost) | Apache-2.0 | v3.4.2 (2026-09-15) |
| [CatBoost](https://github.com/catboost/catboost) | Apache-2.0 | v1.2.10 (2026-02-19) |
| [scikit-learn](https://github.com/scikit-learn/scikit-learn) | BSD-3-Clause | 1.9.1 (2026-09-11) |

## What this means for the coverage decision

**The idea in one picture.** Each incident gets a set of causes. Higher coverage = fewer misses, but bigger sets.

```text
coverage   misses per 100   typical set        technician does
80%        ~20              {A}                1 check, often wrong
90%        ~10              {A} or {A, C}      1–2 checks
95%        ~5               {A, C} or {A,C,D}  2–3 checks
```

Set sizes above are illustrative, not measured.

**Worked example (hypothetical costs).** Say one extra check costs 5 min. A miss costs 45 min (full manual troubleshooting). Expected cost per incident = miss rate × 45 + mean set size × 5.

| Coverage | Mean set size (assumed) | Cost |
|---|---|---|
| 80% | 1.2 | 0.20 × 45 + 1.2 × 5 = **15.0 min** |
| 90% | 1.6 | 0.10 × 45 + 1.6 × 5 = **12.5 min** |
| 95% | 2.3 | 0.05 × 45 + 2.3 × 5 = **13.75 min** |

If a miss costs 120 min instead, 95% wins (17.5 vs 20 min at 90%). So the real costs decide. This is the method the welding paper used ([Chen & Zeng](https://papers.phmsociety.org/index.php/phme/article/view/4988)).

**Recommended default (recommendation, not a finding).**

1. Start at **90% coverage** (α = 0.1). It is the literature default, used by the closest analogue ([Basora et al.](https://papers.phmsociety.org/index.php/phme/article/view/4894)). It sits between the BIT "typical" 90% single-LRU target and NASA's 95–99% tiers.
2. Use **class-conditional (Mondrian) calibration**, so rare faults like D keep their coverage. Also consider grouping by sensor configuration (MAPIE group-conditional), so machines without pressure sensors get honestly larger sets.
3. Add a **separate unfamiliar-pattern check** before the set (conformal outlier p-value). Do not rely on empty sets to catch fault E.
4. Report results the industry way: "% single cause, % ≤2, % ≤3, miss rate", per fault and per sensor setup.
5. Show 80/90/95 side by side in the demo. Let technicians pick.
6. Label every number "measured on simulation". It is not a real-plant guarantee.
7. Store prediction sets as inferences, separate from observations ([ADR 0001](../adr/0001-preserve-observations-without-diagnoses.md)).

**How to validate with practitioners.**

1. Ask 3–5 technicians for the two costs: minutes per extra check, minutes and parts per miss (questions below).
2. Plug their numbers into the cost formula with measured set sizes from the simulator.
3. Show them 10 sample incidents at 80/90/95. Ask which list they would act on.
4. Pick the level with the lowest cost that they accept.
5. In any pilot, log the confirmed cause per incident. Re-measure real coverage after ~100 confirmed incidents (tutorial: ±0.05 needs n ≈ 100).

## Practitioner questions to ask

1. When a transfer-timeout alarm fires, what do you check first, second, third? How long does each take?
2. If the screen shows "air leak or guide friction", would you check both, or replace a part?
3. How long does a wrong first guess cost you, in minutes and parts?
4. Would you rather see one confident cause that is wrong 1 in 10 times, or two causes that are wrong 1 in 20?
5. How many causes can a list show before you ignore it?
6. Which pneumatic faults do you see most on pushers and sealers? Leaks, sensors, valves, filters, something else?
7. After a repair, do you record the real cause? Where, and how often is it left blank?
8. Do your machines have pressure sensors on each station, or only position switches?

## Open questions

1. Real sim-to-real gap for our cell is unknown. No pneumatic friction study exists to borrow from.
2. How to calibrate the simulator without real healthy data from a partner plant.
3. Real fault frequencies for pushers and sealers. Needed for priors and realistic class balance; no free source.
4. Whether class-conditional calibration has enough data per class once split by sensor configuration.
5. Whether an empty set, an OOD flag, or both should show "unfamiliar pattern". No study compares them for technicians.
6. Whether technicians "check" or "replace" set members. This decides the cost model.
7. Glossary gap: "prediction set", "coverage" and "ambiguity group" are not in [GLOSSARY.md](../GLOSSARY.md). Capture via the domain-modeling skill before building.
