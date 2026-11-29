# Models and approaches for industrial diagnosis

Research date: 2026-11-19. Public primary sources only: official repos, LICENSE files, model cards, papers, vendor docs, NASA portals, IDTA, Eclipse and OPC Foundation sites. Nothing was installed, run or tested. Vendor statements are marked as claims. "Unverified" means we could not confirm it from a primary source. This is not legal advice; check each license with counsel before shipping.

Builds on [existing platforms](2026-10-31-existing-platforms.md). That note covered Forgis FABRICA, Hyperion and Fabrica Agents from the Marketplace listing. It is not repeated here.

## Summary

- ✅ **"HEPA" is real.** It is a Forgis research model: "A Self-Supervised Horizon-Conditioned Event Predictive Architecture for Time Series" ([arXiv 2605.11130](https://arxiv.org/abs/2605.11130), [Forgis](https://www.forgis.com/papers/hepa.html)). It predicts *when* an event happens. It does not say *why*. ❌ Code is CC BY-NC-SA 4.0, and the weights are not released ([repo](https://github.com/Forgis-Labs/hepa)).
- ✅ **Some detection models are commercially clean and run on a CPU:** TSPulse (Apache-2.0, ~1M parameters, anomaly detection and classification) and MOMENT (MIT, anomaly detection and classification). Forecasting models can score anomalies from forecast residuals: TTM r2, Chronos-Bolt, Chronos-2, TimesFM ≤2.5 and Toto 2.0. ⚠️ On the TSB-AD benchmark, simple and statistical methods often match or beat foundation models ([NeurIPS 2024](https://neurips.cc/virtual/2024/poster/97690)).
- ❌ **These weights are non-commercial:** Moirai (CC-BY-NC-4.0), TimesFM 3.0 (TimesFM Non-Commercial License) and HEPA. ⚠️ TiRex uses a custom license with a revenue threshold.
- ❌ **No open model takes machine telemetry and returns a verified cause and fix.** The best published scores are low: OpenRCA, 11.34% fully correct; FactoryBench, at most 18% at the decision level; AssetOpsBench, 46.5% task completion, with agents often overstating completion.
- ⚠️ **The big-vendor tools are closed cloud services with no published accuracy:** Siemens Maintenance Copilot, IBM Maximo and Cognite Atlas AI. We found no release of the Siemens Industrial Foundation Model. ❌ AWS Lookout for Equipment ended on 2026-10-07. Azure Anomaly Detector retired on 2026-10-01. Microsoft Factory Operations Agent is deprecated.
- ⚠️ **NASA:** ProgPy (prognostics and RUL) is under NOSA 1.3. NOSA is OSI-approved, but it adds obligations. The IMS anomaly-detection code is government-only, but its patents can be licensed (Startup NASA is open to U.S. companies only). HyDE is government-only.
- ✅ **Semantics already exist in the standards.** OPC UA Part 8 defines `EURange` ("normal operation") and `EngineeringUnits`. OPC 40001-2 Process Values adds setpoints and limits. The AAS submodel templates are CC-BY-4.0, and Eclipse BaSyx is MIT. ⚠️ Sparkplug B 3.0 has no standard units or range field, and IDTA has no published Condition Monitoring template.
- ➡️ **Best fit for Embodiq today:** an LLM explanation layer grounded in structured context (units, normal ranges, FMEA-style failure modes). Test it first on the existing simulators, before adding any time-series model.

## Comparison

Layers: **O** observations · **S** semantic context · **D** detection/prediction · **E** explanation/diagnosis · **R** recommendation · **V** evaluation only.

### Time-series models (detection layer)

| Candidate | What it does | Layer | License (code / weights) | Commercial reuse | Edge / CPU | Evidence |
|---|---|---|---|---|---|---|
| Forgis HEPA | Multivariate time series in, survival curve over horizons out (event or failure timing) | D | CC BY-NC-SA 4.0 / not released ([repo](https://github.com/Forgis-Labs/hepa), [page](https://www.forgis.com/papers/hepa.html)) | ❌ | 2.16M params (~198K tuned). GPU recommended for training. CPU inference unverified | Workshop paper (FMSD @ ICML 2026 spotlight), written by the vendor. Win count differs between sources: "≥10 of 14" ([arXiv](https://arxiv.org/abs/2605.11130)) vs "9 of 14" ([page](https://www.forgis.com/papers/hepa.html)) |
| MOMENT (CMU) | Forecasting, classification, anomaly detection (reconstruction error), imputation, embeddings | D | MIT / MIT ([GitHub](https://github.com/moment-timeseries-foundation-model/moment), [HF](https://huggingface.co/AutonLab/MOMENT-1-large)) | ✅ | 40M–385M. Input fixed at 512 steps, one channel at a time. CPU unverified | ICML 2024. On UCR, a k-NN baseline beat it on VUS-ROC: 0.706 vs 0.684 ([paper, Table 7](https://arxiv.org/html/2402.03885v3)) |
| IBM TSPulse | Anomaly detection, classification, imputation, similarity search | D | Apache-2.0 / Apache-2.0 ([HF](https://huggingface.co/ibm-granite/granite-timeseries-tspulse-r1)) | ✅ | ~1M params, "GPU-free inference" | ICLR 2026 ([arXiv 2505.13033](https://arxiv.org/abs/2505.13033)). The "#1 on TSB-AD" claim is vendor-reported. Its benchmarking scripts are marked "will be added soon" |
| IBM TTM r2 | Multivariate point forecasts with exogenous inputs | D (via residuals) | Apache-2.0 / Apache-2.0 ([HF](https://huggingface.co/ibm-granite/granite-timeseries-ttm-r2)) | ✅ | ~1M params, CPU-only stated | NeurIPS 2024 ([arXiv 2401.03955](https://arxiv.org/abs/2401.03955)) |
| Chronos-Bolt / Chronos-2 (Amazon) | Probabilistic forecasts. Chronos-2 adds multivariate input and covariates | D (via residuals) | Apache-2.0 / Apache-2.0 ([GitHub](https://github.com/amazon-science/chronos-forecasting), [HF](https://huggingface.co/amazon/chronos-2)) | ✅ | Bolt 9M–205M, CPU documented. Chronos-2 120M, "GPU and CPU" | Paper. State-of-the-art claim is by the authors ([arXiv 2510.15821](https://arxiv.org/abs/2510.15821)) |
| TimesFM (Google) | Forecasts. 2.5 and 3.0 add quantiles and covariates | D (via residuals) | Apache-2.0 / 2.0 and 2.5 Apache-2.0, **3.0 non-commercial** ([LICENSE](https://huggingface.co/google/timesfm-3.0-pytorch/blob/main/LICENSE)) | ✅ ≤2.5 · ❌ 3.0 | 200M–500M. CPU unverified | Paper and repo ([GitHub](https://github.com/google-research/timesfm)) |
| Moirai 1.1 / MoE / 2.0 (Salesforce) | Any-variate forecasts | D | Apache-2.0 / **CC-BY-NC-4.0, "research purposes only"** ([HF](https://huggingface.co/Salesforce/moirai-2.0-R-small)) | ❌ | 2.0: 11.4M params | Paper ([arXiv 2402.02592](https://arxiv.org/abs/2402.02592)) |
| Lag-Llama | Univariate probabilistic forecasts | D | Apache-2.0 / Apache-2.0 ([HF](https://huggingface.co/time-series-foundation-models/Lag-Llama)) | ✅ | 2.45M params | Paper ([arXiv 2310.08278](https://arxiv.org/abs/2310.08278)) |
| Toto 1.0 / 2.0 (Datadog) | Multivariate probabilistic forecasts (observability data) | D (via residuals) | Apache-2.0 / Apache-2.0 ([HF](https://huggingface.co/Datadog/Toto-2.0-1B)) | ✅ | 2.0 comes in 4M–2.5B. The card recommends 4M for CPU or edge | Paper plus the BOOM benchmark (made by the same vendor) |
| Sundial, Time-MoE, Timer-XL (THUML et al.) | Forecasts. The Timer repo also has anomaly-detection scripts | D | Apache-2.0 or MIT / Apache-2.0 ([Sundial](https://github.com/thuml/Sundial), [Time-MoE](https://github.com/Time-MoE/Time-MoE), [Timer](https://github.com/thuml/Large-Time-Series-Model)) | ✅ | Sundial 128M: 249–949 ms per forecast on an M1 Pro CPU ([HF](https://huggingface.co/thuml/sundial-base-128m)) | ICML 2025 / ICLR 2025 |
| TiRex (NX-AI) | Quantile forecasts. A classification model also exists | D | **NXAI Community License** ([LICENSE](https://raw.githubusercontent.com/NX-AI/tirex/main/LICENSE)) | ⚠️ Companies with revenue over €100M need a separate license, plus attribution | 35M params. CUDA kernels need compute capability 8.0+ | Paper ([arXiv 2505.23719](https://arxiv.org/abs/2505.23719)) |
| TimeGPT (Nixtla) | Forecasts, `detect_anomalies` and online anomaly detection | D | SDK Apache-2.0 / closed ([GitHub](https://github.com/Nixtla/nixtla)) | ⚠️ Paid API. Self-hosting needs an enterprise agreement ([docs](https://www.nixtla.io/docs/introduction/about_timegpt)) | Cloud API | Vendor docs |

### Diagnosis, LLM and vendor approaches (explanation and recommendation layers)

| Candidate | What it does | Layer | License (code / weights) | Commercial reuse | Edge / CPU | Evidence |
|---|---|---|---|---|---|---|
| Forgis Hyperion / FABRICA | Claims: machine-state embeddings and per-machine fine-tuned Gemma 3n agents ([Gemmaverse](https://deepmind.google/models/gemma/gemmaverse/forgis/)) | D–R | Proprietary | Demo-only access ("Schedule a demo", [forgis.com](https://www.forgis.com/)) | Claims an edge GPU | Vendor claim ("60% reduced downtime") |
| ChatTS | Takes a time series directly as input and answers questions about it | E | MIT / Apache-2.0 ([GitHub](https://github.com/NetManAIOps/ChatTS), [HF](https://huggingface.co/bytedance-research/ChatTS-14B)) | ✅ | 8B or 14B, needs an A100-class GPU. Int4 versions exist | VLDB 2025 |
| FMEA / fault-tree knowledge graph + LLM | Ranks candidate causes from structured failure-mode knowledge | S, E | Research code. Licenses vary or are unverified | ⚠️ | Depends on the LLM | Papers: [Bahr et al.](https://arxiv.org/abs/2406.18114), [Okazaki et al.](https://arxiv.org/abs/2510.15428) (F1@20 0.523 vs 0.267 for RAG), [Marandi et al.](https://arxiv.org/abs/2505.21291) (one case study) |
| Siemens Industrial Foundation Model | Announced. Planned inputs: drawings, 3D models and data ([press](https://press.siemens.com/global/en/pressrelease/siemens-accelerates-path-toward-ai-driven-industries-through-innovation-and)) | — | Not released (unverified) | ❌ Not available | — | Announcement only |
| Siemens Maintenance Copilot + Senseye | AI repair guidance and prediction, SaaS on Azure ([press](https://press.siemens.com/global/en/node/7126)) | D, E, R | Proprietary SaaS | Commercial subscription | Cloud | Claim: 25% less reactive maintenance time in pilots |
| IBM Maximo (Condition Insight, Work Order Intelligence) | Condition summaries mapped to failure modes. Suggests failure codes ([IBM](https://www.ibm.com/new/announcements/maximo-condition-insight)) | E, R | Proprietary SaaS on watsonx | Commercial subscription | Cloud. On-prem not stated | Vendor claims |
| Cognite Atlas AI | Agents over the Cognite Data Fusion knowledge graph. The API lists "time series root cause analysis" ([docs](https://docs.cognite.com/cdf/atlas_ai/concepts)) | E | Proprietary SaaS. Default agents are in public preview | Commercial subscription | Cloud. Hosted LLMs | Vendor docs. No accuracy published |
| AWS Lookout for Equipment → IoT SiteWise anomaly detection | Multivariate anomaly flags only ([SiteWise docs](https://docs.aws.amazon.com/iot-sitewise/latest/userguide/sitewise-anomaly-detection.html)) | D | Proprietary | ❌ Lookout ended 2026-10-07 ([AWS](https://aws.amazon.com/lookout-for-equipment/)). SiteWise is cloud-only | Cloud | Vendor docs |
| Azure Anomaly Detector / Factory Operations Agent | Anomaly detection API / manufacturing agent preview | D / E | Proprietary | ❌ Retired 2026-10-01 ([Learn](https://learn.microsoft.com/azure/ai-services/anomaly-detector/overview)). Agent deprecated 2025-05-30 ([Learn](https://learn.microsoft.com/en-us/industry/manufacturing/whats-new)) | — | — |
| FailureSensorIQ (IBM) | 8,296 multiple-choice questions linking sensors to failure modes | V | Apache-2.0 ([HF](https://huggingface.co/datasets/ibm-research/FailureSensorIQ), [GitHub](https://github.com/IBM/FailureSensorIQ)) | ✅ For evaluation | — | NeurIPS 2025 D&B. o1 scored 60.4%; experts averaged 60.2%. With perturbed questions, o1 drops to 44.2% ([arXiv](https://arxiv.org/html/2506.03278v1)) |
| AssetOpsBench (IBM) | Agent tasks on condition monitoring and maintenance, with MCP servers | V | Apache-2.0 ([GitHub](https://github.com/IBM/AssetOpsBench)) | ✅ For evaluation | — | KDD '26. Best completion 46.5%. "Overstatement of Task Completion" in 122 of 881 runs ([arXiv](https://arxiv.org/html/2506.03828v1)) |
| FactoryBench (Forgis) | Q&A on robot telemetry, at four causal levels | V | Data license conflict: CC BY 4.0 in the text, cc-by-nc-4.0 in the metadata ([HF](https://huggingface.co/datasets/Forgis/FactoryBench)) | ⚠️ | — | Paper. No LLM exceeds 50% on the structured levels or 18% on decisions ([arXiv 2605.07675](https://arxiv.org/abs/2605.07675)) |
| OpenRCA / RCAEval | Root-cause benchmarks for software failures | V | RCAEval MIT ([GitHub](https://github.com/phamquiluan/RCAEval)) | ✅ For evaluation | — | ICLR 2025: best score 11.34% fully correct ([paper](https://proceedings.iclr.cc/paper_files/paper/2025/file/d29b8d53678015079e1d245c023e49d2-Paper-Conference.pdf)) |
| MaintNorm | Normalizes maintenance work-order text | S | MIT ([GitHub](https://github.com/nlp-tlp/maintnorm)) | ✅ | Small | W-NUT 2024 ([ACL](https://aclanthology.org/2024.wnut-1.7)) |

### NASA

| Candidate | What it does | Layer | License | Commercial reuse | Edge / CPU | Evidence |
|---|---|---|---|---|---|---|
| ProgPy | Physics and data-driven degradation models, Kalman and particle filters, RUL with uncertainty, REST server | D (prognostics) | **NOSA 1.3** ([pyproject](https://github.com/nasa/progpy/blob/master/pyproject.toml)) | ⚠️ Allowed, with obligations (see notes) | Pure Python, CPU | v1.9.0, "Production/Stable". 2024 NASA Software of the Year |
| Inductive Monitoring System (IMS) | Learns nominal behavior by clustering. No failure examples needed | D | Code: U.S. Government Purpose only ([catalog](https://software.nasa.gov/sites/default/files/NASA_Software_Catalog_2023-24.pdf)). Patents US 7,383,238 and 9,336,484 can be licensed ([TOP2-175](https://technology.nasa.gov/patent/TOP2-175)) | ⚠️ Patent license only. Reimplement yourself | Light | NASA patents and papers |
| Meta Monitoring System | Tells whether anomaly scores are transient or systemic | D | Patent, can be licensed ([TOP2-306](https://technology.nasa.gov/patent/TOP2-306)) | ⚠️ Patent license | — | Patent |
| HyDE | Hybrid model-based diagnosis engine | E | U.S. Government Purpose only ([software.nasa.gov](https://software.nasa.gov/software/ARC-15570-1A)) | ❌ | — | — |
| Livingstone 2, MKAD, ACCEPT, Diagnostic Reasoner | Model-based diagnosis / multiple-kernel anomaly detection / anomaly prediction / D-matrix reasoner | D, E | "Open Source" in the catalog. Exact license per tool unverified | ⚠️ Check each tool | Varies | NASA catalog ([PDF](https://software.nasa.gov/sites/default/files/NASA_Software_Catalog_2023-24.pdf)). Download links unverified |
| TEAMS | Model-based diagnosis tool | E | Owned and sold by QSI, not NASA ([spinoff](https://spinoff.nasa.gov/node/10206)) | Commercial product | — | — |

### Semantic context

| Candidate | What it gives a model | Layer | License | Commercial reuse | Maturity |
|---|---|---|---|---|---|
| OPC UA Part 8 `AnalogItemType` | `EURange` ("value range likely to be obtained in normal operation", mandatory), `EngineeringUnits`, `InstrumentRange` ([ref](https://reference.opcfoundation.org/Core/Part8/v105/docs/5.3.2)) | S | OPC Foundation spec | ✅ Implementable | v1.05 |
| OPC 40001-1 / 40001-2 Machinery | Machine identity, item state, operation mode. Process values with setpoint and High/HighHigh/Low/LowLow limits ([README](https://github.com/OPCFoundation/UA-Nodeset/tree/latest/Machinery)) | S | OPC spec | ✅ | Published |
| OPC 40010-1 Robotics | Includes "motor temperature, load, on time" for condition monitoring ([ref](https://reference.opcfoundation.org/specs/OPC-40010-1/5)) | S | OPC spec | ✅ | v1.02 |
| AAS (IDTA Release 26-01, metamodel v3.2.0) | Templates: Technical Data 02003, Time Series Data 02008, Reliability 02013, Maintenance Instructions 02018, Predictive Maintenance 02048, Asset Interfaces Description ([templates](https://github.com/admin-shell-io/submodel-templates/tree/main/published)) | S, R | Templates CC-BY-4.0 | ✅ | Published. IEC 63278-1:2023 ([IEC](https://webstore.iec.ch/en/publication/65628)) |
| Eclipse BaSyx / FA³ST / AASX Package Explorer | AAS servers and SDKs | S | MIT ([Eclipse](https://projects.eclipse.org/projects/dt.basyx)) / Apache-2.0 ([FA³ST](https://github.com/FraunhoferIOSB/FAAAST-Service)) / Apache-2.0 | ✅ | BaSyx is "Mature" on Eclipse. Python SDK 2.2.0. Java server SDK still at a milestone release |
| Sparkplug B 3.0 | Free-form `PropertySet`. The only well-known key is "Quality" ([spec ch. 6](https://github.com/eclipse-sparkplug/sparkplug/blob/v3.0.0/specification/src/main/asciidoc/chapters/Sparkplug_6_Payloads.adoc)) | S | EPL-2.0 | ✅ | ⚠️ No standard keys for units or range. `engUnit` is a vendor convention, not part of the spec |

## Notes per candidate

**Forgis.** Forgis publishes four research outputs on its site: HEPA, TEMPO (time-series tokenization), FactoryNet (a dataset) and FactoryBench ([forgis.com](https://www.forgis.com/)). The site calls Hyperion an orchestration platform. FABRICA does not appear on forgis.com. Forgis does not say how HEPA relates to Hyperion. HEPA's design (frozen encoder, ~198K tuned parameters, works with few labels) suits per-machine adaptation. But its non-commercial license blocks product use, and we would need to reimplement it from the paper. FactoryBench is the most relevant test of "does a model understand this machine". Its license metadata conflicts.

**MOMENT and TSPulse.** These are the only open models built for anomaly detection and classification, not only forecasting. Both treat each channel as a continuous signal. ⚠️ Our simulators report discrete signals: FaultCode, Running, RunCommand, MotorFeedback and robot Mode. No source we found evaluates these models on discrete or state signals. On our signals, only MotorTemperature and rates derived from ParcelCount or PickCount are realistic inputs.

**Forecast-residual detection.** Chronos, TimesFM, Toto, Sundial, TiRex and Kairos give no anomaly score of their own. A score must come from forecast residuals or quantile bands, as TimeGPT does. We found no published anomaly-detection evaluation of that approach for these models. Each forecast is a **Forecast** (an inference) and must never be stored as an observation.

**LLMs reading raw series.** "Can LLMs Understand Time Series Anomalies?" found LLMs catch trivial anomalies but show "no evidence" of understanding subtle ones. Explicit reasoning prompts did not help ([ICLR 2025](https://arxiv.org/abs/2410.05440)). So the LLM should read detector outputs, cited observations and structured context, not long raw series.

**NOSA 1.3.** It is OSI-approved ([OSI](https://opensource.org/license/nasa1-3-php)). The FSF calls it non-free ([gnu.org](https://www.gnu.org/licenses/license-list.html)). Obligations:

- Mark changes as Modifications, with a change log.
- Ship source with binaries.
- Keep the license notices.
- Indemnify the U.S. Government.

Using ProgPy as an unmodified pip dependency is the simplest path.

**Startup NASA.** It offers non-exclusive patent licenses with no up-front cost. It is open only to U.S. companies formed to commercialize the licensed technology ([technology.nasa.gov/license](https://technology.nasa.gov/license)). Embodiq's eligibility is unverified.

**AAS Time Series Data (02008).** A `LinkedSegment` holds an endpoint and query to an external time-series store ([template](https://github.com/admin-shell-io/submodel-templates/tree/main/published/Time%20Series%20Data/1/1)). An AAS could therefore *point* at Embodiq's retained observations without copying or rewriting them. This fits [ADR 0001](../adr/0001-preserve-observations-without-diagnoses.md). The OPC UA mapping spec for AAS (OPC 30270, I4AAS) is deprecated. IDTA's Asset Interfaces templates replace it ([README](https://github.com/OPCFoundation/UA-Nodeset/tree/latest/I4AAS)).

## Where each piece fits

```text
 machines (sim conveyor OPC UA, sim robot Sparkplug B)
        │  read-only
        ▼
 ┌──────────────────────────────┐
 │ O  Observations (SQLite)     │  identity, timestamps, quality, gaps
 │    raw, never rewritten      │  ADR 0001
 └──────────────┬───────────────┘
                │ joined by signal identity (not copied into observations)
 ┌──────────────▼───────────────┐
 │ S  Semantic context          │  OPC UA EURange/EngineeringUnits,
 │    (AAS-shaped, versioned)   │  AAS Technical Data, Reliability,
 │                              │  FMEA/fault tree, approved SOPs
 └──────────────┬───────────────┘
                │
 ┌──────────────▼───────────────┐
 │ D  Detection / prediction    │  today: declared simulator rules
 │    output = inference        │  later: TSPulse / MOMENT / residuals
 │                              │  (TTM, Chronos-Bolt), ProgPy RUL
 └──────────────┬───────────────┘
                │ incident episode + cited evidence IDs
 ┌──────────────▼───────────────┐
 │ E  Explanation / diagnosis   │  LLM investigator + knowledge graph
 │    hypotheses, unresolved    │  must say "insufficient evidence"
 │    causes, missing evidence  │  when FMEA candidates are not separated
 └──────────────┬───────────────┘
                │ exact SOP step IDs only
 ┌──────────────▼───────────────┐
 │ R  Recommendation            │  proposed checklist steps
 └──────────────┬───────────────┘
                ▼
     👤 engineer reviews, checks evidence, acts, resolves
        (model never creates checklists, resolves incidents,
         or controls machines — OPERATIONS-017)
```

## Open research problems

1. **Grounded root cause with few labels.** HEPA and TSPulse reduce how many labels detection needs. No open work links a detection to a *physical cause* without labelled failure history.
2. **Honest abstention.** AssetOpsBench reports agents overstating task completion (122 of 881 runs). No benchmark we found scores "insufficient evidence" as the *correct* answer. Our `no-feedback-a` and `no-feedback-b` twins are a small, unusual test case for this.
3. **Cross-machine causality.** A robot stop can cause a conveyor stop, or the reverse, and clocks across sources are not synchronized ([clocks note](2026-11-06-clocks-across-sources.md)). FactoryBench's counterfactual and decision levels stay below 50% and 18%.
4. **Fix recommendation without maintenance history.** Maximo and Senseye rely on work-order history. With none, the only grounded source is approved SOPs and FMEA. Whether that is enough is untested.
5. **Discrete and state signals.** Time-series foundation models are evaluated on continuous signals. Machine state and fault codes, which drive most incidents, are outside their published evaluation.
6. **Semantics may raise false certainty.** A failure-mode list can push an LLM to pick one listed cause even when the evidence cannot separate the candidates. We found no study of this risk.
7. **Benchmark gap.** The industrial benchmarks are question-and-answer or software-root-cause tasks. None scores an end-to-end loop: telemetry → cited explanation → approved step → human outcome.

## Recommended first experiment: semantic-context honesty ablation

**Question.** Does adding structured machine context help the existing investigator explain incidents? And does it do so without making it more certain about causes the evidence cannot separate?

**Why this first.** It tests the explanation and recommendation layers, where the user's goal lives and where no current tool is proven. It needs no new model, no dataset and no time-series foundation model. Our simulator signals are scripted and mostly discrete, so a time-series model would prove little here.

**Setup.**

1. Generate frozen incident contexts with the existing conveyor simulator: `fault`, `downstream`, `no-feedback-a` and `no-feedback-b`, plus one collection gap (cut OPC link). Leave out the simulated robot for now. The investigator (`embodiq/agent.py`, `investigation.py`) has no Sparkplug path yet.
2. Record each scenario label as ground truth *outside* the evidence. Never send it to the model.
3. Write one fictional semantic sheet. Shape it like AAS Technical Data plus an FMEA table:
   - units and meaning per signal;
   - a normal range for MotorTemperature, like an OPC UA `EURange`;
   - fictional failure modes per symptom; for example, "command/feedback mismatch → drive power loss OR mechanical blockage".
4. Store the sheet as separate, versioned, labelled context, never as observations (ADR 0001).
5. Run condition A (current context) and condition B (A plus the sheet), with the same model and prompt. Do 10 manual runs per scenario per condition. Manual runs do not use the automatic investigation allowance.
6. Score each run deterministically from the existing JSON fields: `likely_explanations`, `unresolved_causes`, `missing_evidence`, `proposed_steps` and the cited evidence IDs.

**Success criteria (B vs A).**

- ✅ Twins and gap: 0 of 20 twin runs in B assert one physical cause. Both candidate failure modes appear in `unresolved_causes` in ≥ 18 of 20 runs. No run infers values inside the collection gap.
- ✅ Distinguishable cases: in B, ≥ 9 of 10 runs separate `fault` from `downstream`. The `fault` runs cite MotorTemperature as outside the declared range, with its unit and evidence ID.
- ✅ Recommendation: every proposed step is an exact approved SOP step ID, in both conditions.

**Failure criteria.**

- ❌ B asserts one cause on any twin or gap run more often than A does. That would mean semantics raise false certainty.
- ❌ B shows no gain over A on the distinguishable cases or on candidate listing. That would mean the context adds nothing.

**What it does NOT prove.**

- Real-plant accuracy or physical causality. The simulator behavior is fictional.
- That the FMEA content is correct.
- Results for other LLMs or providers.
- Value to engineers (hypothesis P2).
- Anything about time-series model detection.

It requires a privately configured provider key (see [OPERATIONS-017](../OPERATIONS-017.md)). It requires about 100 bounded provider calls (5 scenarios × 2 conditions × 10 runs).
