# Early-warning gate and model fairness

Research date: 2026-11-22. Sources are public and primary: standards bodies, original papers, model cards, source repos and official docs. Some standards (ISA-18.2, EEMUA 191, ISO 13381-1, IEEE 1856) are paywalled. For those we cite the owner's own public text: a preview, a contents list, or a regulator's sheet. Vendor statements are marked as claims. "Unverified" means we could not confirm it from a primary source. Nothing was installed or run. One exception: we downloaded the published Chronos benchmark result CSVs from the `autogluon/fev` repo and averaged them ourselves (method stated below).

The simulators and datasets are covered in [the pneumatic simulators note](2026-11-22-pneumatic-simulators-and-datasets.md) and are not repeated here. Context: issue #62, register items A1/G4/I1 (gate), B3–B6, J7 and C23.

**What the code does today** (from `embodiq/early_warning.py`, `embodiq/tspulse.py`, `embodiq/known_causes.py`, `embodiq/fault_scenarios.py`):

- **Grid.** Stroke time goes on a 0.2 h grid. The series restarts at every stop or fault code.
- **Start.** Both methods start after `MIN_POINTS = 10` steps, which is 2 h.
- **Straight line.** A Theil-Sen line runs through the last 4 h. It warns when it reaches 1000 ms within 8 h. It gives no uncertainty.
- **Chronos.** `amazon/chronos-bolt-tiny` gets up to `CONTEXT = 512` steps since the last restart and forecasts 40 steps (8 h).
  - The chance is the *largest per-step* chance of a stroke above 1000 ms. It is clamped to 10–90 %.
  - It warns at chance ≥ 0.5.
- **Cause gate.** A warning is hidden when the likely causes are all "sudden" or "random" in `KNOWN_CAUSES`, or when the pattern is unfamiliar. `fault_scenarios.development()` maps a D ramp to "gradual" or "sudden" by its `ramp_hours`.
- **TSPulse.** It uses the `main` revision with context 512.
  - Scoring starts after 16 samples. Shorter windows are left-padded and masked.
  - Each score is the squared error on the newest 8 points (one patch). It is divided by the highest healthy error over seeds 1–12, and the score takes the maximum over the time, FFT and forecast heads.
  - Fingerprints are backbone register tokens, compared by cosine similarity.

## Summary

- ✅ **A signal-only gate is standard practice.** Weather services act when a *calibrated* event probability passes a threshold, and the best threshold is the user's cost/loss ratio C/L ([ECMWF, Richardson](https://www.ecmwf.int/sites/default/files/elibrary/2003/11922-predictability-and-economic-value.pdf)). NASA ProgPy scores a prediction as the probability that the event happens before a set time ([ProgPy guide](https://nasa.github.io/progpy/prog_algs_guide.html)). None of these needs a per-fault speed table.
- ⚠️ **But prognostics standards do assume rates.** ISO 13381-1 says prognosis works to "the degree to which faults and failure modes have known ... progressive deterioration characteristics", and that "monitoring data on its own is insufficient" ([ISO 13381-1:2015 preview](https://cdn.standards.iteh.ai/samples/51436/8246d96c8ff54347ae65f3aba73f2e88/ISO-13381-1-2015.pdf)). It asks to "determine *or estimate*" the rate. Estimating the rate from the signal is within the standard; a hand-written gradual/sudden lookup is not required by it.
- ❌ **Today's chance is not a calibrated probability.** It also is not the probability of a stop within 8 h. The code takes the maximum of per-step marginal chances. That is only a *lower bound* on the chance that any step exceeds the limit (Fréchet bound). Chronos-Bolt returns per-step quantiles, not sample paths ([chronos_bolt.py](https://github.com/amazon-science/chronos-forecasting/blob/main/src/chronos/chronos_bolt.py)). No Chronos paper reports interval coverage ([Chronos TMLR](https://arxiv.org/abs/2403.07815), [Chronos-2](https://arxiv.org/abs/2510.15821)).
- ⚠️ **Our Chronos setup is short of its docs.**
  - Context: Chronos-Bolt was configured with a context of 2048 and a 64-step horizon ([config.json](https://huggingface.co/amazon/chronos-bolt-tiny/resolve/a0e552de83495b5c28c14c71c374f3e33280b340/config.json)). Our forecasts start at 10 points. That is less than one 16-point input patch.
  - Trends: the Chronos paper says its models "tend to underestimate the trend when the context is not sufficiently long" ([paper §5.7](https://arxiv.org/abs/2403.07815)).
  - Size: tiny is the weakest Bolt. On the vendor's benchmark it trails base by about 7 % WQL (our average of [fev results](https://github.com/autogluon/fev/tree/main/benchmarks/chronos_zeroshot/results)).
  - Horizon: our 40 steps are within the 64 limit ✅.
- ⚠️ **Our TSPulse setup is off its docs.**
  - Anomaly detection: the model card asks for about 1536–2048 points; we start at 16.
  - Similarity search: the card recommends a different revision (`tspulse-hybrid-dualhead-512-p8-r1`) and at least 512 points.
  - Embeddings: the vendor helper takes them from the *decoder* by default; we take them from the backbone ([model card](https://huggingface.co/ibm-granite/granite-timeseries-tspulse-r1), [helpers.py](https://github.com/ibm-granite/granite-tsfm/blob/main/tsfm_public/models/tspulse/utils/helpers.py)). This may explain part of B6/H6. Unverified until re-run.
- ✅ **Measure warnings fairly.** Use lead time per stop, false warnings per healthy hour, missed stops, and one hit per stop (no point adjustment). Compare methods at the *same* false-warning rate ([Saxena 2010](https://papers.phmsociety.org/index.php/ijphm/article/view/1336), [NAB](https://arxiv.org/abs/1510.03336), [Kim 2022](https://arxiv.org/abs/2109.05257)).
- ⚠️ **Alarm norms are for operator alarms, not maintenance warnings.** ISA-18.2 gives *example* targets: ~6 alarms/h per console "very likely acceptable", ~12/h "maximum manageable", under 1 % of time in flood ([ISA InTech](https://www.isa.org/intech-home/2016/may-june/features/getting-the-most-from-your-safety-alarms)). Use them as an upper bound on nuisance, not as a target.
- ⚠️ **We do not have enough data to calibrate yet.** To check one 70 % bin within ±10 points takes about 81 independent outcomes (arithmetic). Conformal at 90 % ±5 points needs about 100 calibration points ([Angelopoulos & Bates](https://arxiv.org/abs/2107.07511)). Today's runs have tens of stops.

## 1. How PHM practice gates a warning without assuming fault speed

| Method | What triggers it | Needs per-fault speed? | What it does assume | Source |
|---|---|---|---|---|
| **Probability threshold on a forecast event** ("act when P(event) ≥ p_t") | Forecast probability of the event passes p_t | ❌ No | The probability is *reliable* (calibrated). Best p_t = C/L. | [Richardson, ECMWF](https://www.ecmwf.int/sites/default/files/elibrary/2003/11922-predictability-and-economic-value.pdf): "for reliable probability forecasts ... the optimal choice is pt = C / L" |
| **Time to threshold with uncertainty** (ETTF / RUL distribution, then P(ToE ≤ now + H)) | Probability of failure before the horizon passes a level | ❌ No lookup; the rate is *estimated* from data | A degradation model, physics-based or data-driven, plus the failure threshold and future loading | [ISO 13381-1:2015 preview](https://cdn.standards.iteh.ai/samples/51436/8246d96c8ff54347ae65f3aba73f2e88/ISO-13381-1-2015.pdf) (ETTF, confidence level); [ProgPy guide](https://nasa.github.io/progpy/prog_algs_guide.html) (ToE, Probability of Success); ProgPy data-driven models ([DataModel](https://nasa.github.io/progpy/api_ref/progpy/DataModel.html)) |
| **Straight-line time to threshold** (our Theil-Sen) | Line reaches the limit within H | ❌ No lookup; slope from the last 4 h | That the trend continues linearly. No uncertainty unless one is added (e.g. a slope confidence interval) | [Sen 1968, JASA](https://doi.org/10.1080/01621459.1968.10480934) (Theil-Sen slope); publisher page blocked our fetch |
| **CUSUM** | Cumulative sum of deviations from the healthy mean passes h | ❌ No speed; but k is set from the *shift size* to detect (k = δσ/2) | A known healthy mean and σ. It detects that a change has happened; it does not forecast a stop | [NIST e-Handbook 6.3.2.3](https://www.itl.nist.gov/div898/handbook/pmc/section3/pmc323.htm) |
| **EWMA chart** | Smoothed value leaves control limits | ❌ No | Healthy mean and σ; a smoothing weight λ | [NIST e-Handbook 6.3.2.4](https://www.itl.nist.gov/div898/handbook/pmc/section3/pmc324.htm) |
| **SPRT** (e.g. MSET-SPRT in nuclear sensor monitoring) | Log-likelihood ratio passes a bound set by chosen false- and missed-alarm probabilities α, β | ❌ No | Residuals are i.i.d. with a known distribution (usually Gaussian). Serial correlation inflates the real error rates | [Wald 1945](https://doi.org/10.1214/aoms/1177731118); [OSTI report on SPRT with serially correlated data](https://www.osti.gov/servlets/purl/7172256) (text partly garbled; unverified detail) |
| **Hand-written cause-speed gate** (today) | Warn only if the likely cause is in a "gradual" list | ✅ **Yes** | That each cause has one speed, and that the likely-causes model is right before the stop (A1/G4: it was never calibrated before a stop) | Our code |

Notes:

- **Detection vs forecast.** CUSUM, EWMA and SPRT answer "has the signal left healthy?". That is a *deviation*, which we already have from bands and TSPulse. Only the first three rows answer "a stop is likely within H". A signal-only gate for *early warning* therefore needs a forecast row.
- **Sudden faults get no lead time from any method.** A step change (B, fast D) gives no trend to extrapolate. That is physics, not a gate choice. A signal-only gate simply does not fire early on them. Count them as misses, and report them separately in evaluation, using the *ground-truth* development type (see §2). The gate never sees it.
- **ISO 13381-1 status.** The iTeh catalogue lists a 2025 edition (ISO 13381-1:2025). We could not open iso.org (403), so whether the 2015 edition is withdrawn is unverified.

## 2. How to measure warning quality fairly

| Metric | Definition | Source |
|---|---|---|
| **Lead time / prognostic horizon** | Time from the first *correct and kept* warning to the stop. Saxena: PH is "the difference between the time index i when the predictions first meet the specified performance criteria ... and the time index for EoL" | [Saxena et al. 2010, IJPHM](https://papers.phmsociety.org/index.php/ijphm/article/view/1336) ([NTRS PDF](https://ntrs.nasa.gov/api/citations/20100039169/downloads/20100039169.pdf)) |
| **α-λ accuracy, relative accuracy** | Whether the predicted time to stop falls within ±α of the truth at a set fraction λ of the way to the stop | Same |
| **False warnings per healthy hour** | Warnings that open with no stop within H, divided by hours the machine ran healthy. Provost: "should normalize false alarms (per unit time)" | [Provost 2001 slides](https://web.engr.oregonstate.edu/~tgd/ml2001-workshop/provost.pdf). The AMOC curve (time to alarm vs false-alarm rate) of [Fawcett & Provost 1999](https://doi.org/10.1145/312129.312195) was not read in full (unverified) |
| **Average run length** | Mean samples before a signal: in control (false-alarm spacing) and after a shift (detection delay). NIST example: CUSUM k = 0.5, h = 5 gives ARL 930 in control and 10.4 at a 1σ shift | [NIST 6.3.2.3.1](https://www.itl.nist.gov/div898/handbook/pmc/section3/pmc3231.htm) |
| **Missed stops** | Stops with no warning at least X min before. Report by ground-truth development type (sudden / gradual / random) | Our framing; the event-window idea is NAB's |
| **One hit per stop, early reward** | NAB counts "only the earliest TP" in each window, rewards earlier hits, and penalises detections outside windows. Standard profile: FP weight 0.11, FN weight 1.0 | [Lavin & Ahmad 2015](https://arxiv.org/abs/1510.03336); [profiles.json](https://raw.githubusercontent.com/numenta/NAB/master/config/profiles.json) |
| **No point adjustment** | "even a random anomaly score can easily turn into a state-of-the-art TAD method" under point adjustment | [Kim et al. 2022, AAAI](https://arxiv.org/abs/2109.05257) |
| **Value at a cost/loss ratio** | V(C/L) from hit rate H and false-alarm rate F at a chosen p_t. It shows which methods help *this* user | [Richardson, ECMWF](https://www.ecmwf.int/sites/default/files/elibrary/2003/11922-predictability-and-economic-value.pdf) |
| **Lead time at a fixed false-warning rate** | Tune each method's threshold on held-out healthy runs to the same false warnings per healthy hour, then compare lead time and misses. This is the AMOC idea used as one operating point | Our recommendation, built on the rows above |

**Alarm-rate norms (exact figures and where they come from):**

- **ANSI/ISA-18.2-2016**, quoted by ISA in its own magazine:
  - Annunciated alarms per hour per operator console: "~6 (average)" is "very likely to be acceptable" and "~12 (average)" is "maximum manageable".
  - Percentage of time in flood: "~<1%". Flood means "more than 10 alarms in 10 minutes".
  - The figures are "based upon at least 30 days of data". The caption reads "Example alarm performance metrics", so they are guidance, not binding limits ([ISA InTech 2016](https://www.isa.org/intech-home/2016/may-june/features/getting-the-most-from-your-safety-alarms)).
  - The 150/300 per day figures, chattering and stale-alarm targets, and the ISA "alert" definition are unverified (secondary sources only).
- **EEMUA 191**, via the UK regulator:
  - The long-term average alarm rate in normal operation "should be no more than one every ten minutes".
  - No more than ten alarms should be displayed in the first ten minutes after a major upset.
  - Suggested priority split: 5 % high, 15 % medium, 80 % low.
  - HSE calls these "notes on good practice which are not compulsory". The sheet cites the 1999 first edition ([HSE CHIS6](https://www.hse.gov.uk/pubns/chis6.pdf)).
  - EEMUA's 4th edition (Nov 2024) keeps these tables (Table 15 priority, Table 16 long-term average rate, Table 17 upset). It treats "Alerts" as a separate "non-alarm function" (§2.3.1) ([contents PDF](https://eemua.org/getattachment/9d3f8071-55c3-49bf-a74a-3bf6ad4a2e0f/Contents-EEMUA-Publication-191-Edition4-November-2024.pdf)).
  - The five-band rate table (">1/min unacceptable ... <1/10 min acceptable") is unverified; we could not open it.
- **IEC 62682:2022** covers "all alarms to be presented to the operator through the control system" in continuous, batch and discrete processes ([IEC webstore](https://webstore.iec.ch/publication/65543)). ISA lists a companion report, ISA-TR18.2.6, for batch and discrete processes ([TR18.2.5 preview](https://www.isa.org/getmedia/3b68ebbf-eff7-476a-ad57-7b60072c7e8a/TR_18-2-5_Preview.pdf)).
- **Scope.** An 8 h "stop likely" warning needs no response within minutes, so it is closer to EEMUA's *alert* than to an alarm. Treat 1 per 10 min as a hard ceiling on nuisance, not a target. A maintenance budget will be far lower, for example a few per shift per cell. That figure is the owner's choice; no standard sets it.

## 3. How to calibrate "70 % chance within 8 h"

**First, fix what is being forecast.**

- "A stroke above 1000 ms at *any* step within 8 h" is a path (first-passage) event.
- Chronos-Bolt gives per-step margins only. The code says: "NOTE: the median is returned as the mean here". Beyond 64 steps, it feeds quantiles back and takes empirical quantiles, not sample paths ([chronos_bolt.py](https://github.com/amazon-science/chronos-forecasting/blob/main/src/chronos/chronos_bolt.py)).
- Margins alone do not fix the joint behaviour: processed per step, these "structures may fail to be retained" ([Schefzik, Thorarinsdottir & Gneiting 2013](https://arxiv.org/abs/1302.7149)).
- Fréchet bounds give max_t p_t ≤ P(any) ≤ min(1, Σ p_t). Our `max` is the lower end.
- Original Chronos (T5) *samples trajectories* ([paper](https://arxiv.org/abs/2403.07815)), so it can estimate P(any) directly.

**Diagnostics:**

| Tool | What it checks | Data note | Source |
|---|---|---|---|
| PIT histogram | Per-step quantile calibration. The forecast is calibrated if the PIT values are uniform. Aim: "maximizing the sharpness ... subject to calibration" | "10 or 20 histogram bins generally seem adequate". Beware "deceptively uniform" PITs | [Gneiting, Balabdaoui & Raftery 2007](https://sites.stat.washington.edu/raftery/Research/PDF/Gneiting2007jrssb.pdf) |
| Interval coverage | Share of truths inside the 10–90 % band (should be 80 %) | Simple; do it per horizon step | Same |
| Reliability diagram (binned) | For the *event*: observed frequency vs forecast chance | Add consistency bars by resampling | [Bröcker & Smith 2007](https://www.lse.ac.uk/CATS/Assets/PDFs/Publications/Papers/2007/73-IncreasingReliabilityDiagrams-2006-Brocker-Smith.pdf) (abstract only read) |
| CORP reliability diagram | Same, via isotonic regression (no bin choice). Bins of 9, 10 or 11 "yield drastically distinct reliability diagrams" | "resampling works well in small to medium samples" | [Dimitriadis, Gneiting & Jordan 2021](https://arxiv.org/abs/2008.03033) |
| Brier score decomposition | Reliability, resolution and uncertainty of event chances | — | Murphy 1973 ([DOI](https://doi.org/10.1175/1520-0450(1973)012%3C0595:ANVPOT%3E2.0.CO;2)); not read, restated by Dimitriadis et al. |

**Recalibration methods:**

| Method | What it does | Data need / guarantee | Source |
|---|---|---|---|
| Quantile (CDF) recalibration | Fit isotonic R on (F_t(y_t), empirical frequency); "fit R on a separate calibration set" | Calibrated "given enough i.i.d. data" | [Kuleshov, Fenner & Ermon 2018](https://arxiv.org/abs/1807.00263) |
| Platt / isotonic on the *event chance* | Map raw chance → observed frequency of "stop within 8 h" | "When the calibration set is small (less than about 200-1000 cases), Platt Scaling outperforms Isotonic Regression" | [Niculescu-Mizil & Caruana 2005](https://www.cs.cornell.edu/~alexn/papers/calibration.icml05.crc.rev3.pdf) |
| Split conformal / CQR | Widen quantiles by a calibration-set residual quantile | Finite-sample coverage *if exchangeable*. n = 1000 gives coverage "typically between .88 and .92"; ±5 points at 90 % needs n = 102 (δ = 0.1) | [Romano et al. 2019](https://arxiv.org/abs/1905.03222); [Angelopoulos & Bates](https://arxiv.org/abs/2107.07511) |
| Multi-horizon conformal | Bonferroni over H steps: use α/H for joint coverage | Exchangeability is across *whole series*, e.g. independent runs | [Stankevičiūtė, Alaa & van der Schaar 2021](https://proceedings.neurips.cc/paper/2021/file/312f1ba2a72318edaaa995a67835fad5-Paper.pdf) |
| EnbPI | Bootstrap-ensemble intervals for time series | "does not require data exchangeability"; assumes short-term i.i.d. or mixing errors | [Xu & Xie 2021](https://arxiv.org/abs/2010.09107) |
| ACI | Online update α_{t+1} = α_t + γ(α − err_t) | Long-run coverage for any data; the error bound is (max{α₁,1−α₁}+γ)/(Tγ). With γ = 0.005 that is 0.18 at T = 1000 steps (arithmetic) | [Gibbs & Candès 2021](https://arxiv.org/abs/2106.00170) |
| Weighted conformal | Weights old points less, for drift | Coverage gap bounded by weighted total-variation distance | [Barber et al. 2023](https://arxiv.org/abs/2202.13415) |

The Chronos authors point to conformal methods (Romano; Stankevičiūtė; Xu & Xie) as the way to calibrate Chronos for a task ([paper](https://arxiv.org/abs/2403.07815)). They report WQL and MASE only, with no coverage table. Chronos-2 adds 0.01/0.99 quantiles for "coverage of rare events" but reports no coverage number ([Chronos-2](https://arxiv.org/abs/2510.15821)).

**Minimum data, with real numbers** (arithmetic: n = 1.96²·p(1−p)/h²):

- One 70 % bin within ±10 points needs about **81** independent outcomes. Within ±5 points it needs about 323.
- Five bins need about 400 or more outcomes.
- Outcomes must be independent. Warnings issued every 0.2 h on overlapping 8 h windows are strongly correlated, so count *episodes*, not assessments.
- With tens of stops per scenario set, a reliability diagram for the event chance cannot be estimated yet. Per-step quantile coverage can be: every healthy step is an outcome, though they are autocorrelated.

## 4. Is our Chronos and TSPulse setup fair to their docs?

### Chronos-Bolt

| Item | Official | Ours | Fair? |
|---|---|---|---|
| Variants | tiny 9M, mini 21M, small 48M, base 205M ([README](https://github.com/amazon-science/chronos-forecasting)) | tiny | ⚠️ Smallest. Fine for speed, weakest for accuracy |
| Accuracy gap by size | Not stated in the model card or README. From the vendor's Benchmark II result files, geometric-mean WQL relative to seasonal naive: tiny 0.668, mini 0.644, small 0.636, base 0.624; MASE 0.849 / 0.827 / 0.823 / 0.795 ([fev results](https://github.com/autogluon/fev/tree/main/benchmarks/chronos_zeroshot/results); our average of 27 tasks, vendor-run) | — | Tiny trails base by about 7 % WQL and 7 % MASE |
| Context length | Max 2048 for Bolt ([AutoGluon Chronos tutorial](https://auto.gluon.ai/stable/tutorials/timeseries/forecasting-chronos.html); `context_length: 2048` in [config](https://huggingface.co/amazon/chronos-bolt-tiny/resolve/a0e552de83495b5c28c14c71c374f3e33280b340/config.json)). Input patch 16. Chronos-T5 improved "up to 1024" and "underestimate[s] the trend when the context is not sufficiently long" ([paper](https://arxiv.org/abs/2403.07815)). No recommended *minimum* found (unverified) | 10 to 512 steps since the last restart; often short after a stop | ❌ Too short early on (under one patch). The register says "4 h window" (B4); in code, 4 h is the *trend* window. Unclear which B4 meant |
| Horizon | 64 steps; longer gives "We recommend keeping prediction length <= 64 ... quality ... may degrade" ([chronos_bolt.py](https://github.com/amazon-science/chronos-forecasting/blob/main/src/chronos/chronos_bolt.py)) | 40 steps | ✅ |
| Quantiles | Trained on 0.1–0.9 (config) | 0.1–0.9 | ✅. The chance is clamped to 10–90 % by construction |
| Covariates | Bolt: none natively; "can be combined with external covariate regressors", "only models per-timestep effects" (AutoGluon tutorial). Chronos-2: past and known-future covariates, multivariate ([Chronos-2 card](https://huggingface.co/amazon/chronos-2)) | Stroke time only | ⚠️ J7 (pressure) needs Chronos-2 or a regressor |
| Fine-tuning | Bolt: via AutoGluon `fine_tune=True`. The tutorial advises fine-tuning only with ">100 time series with a median history length larger than 3 * prediction_length". Chronos-2: `Chronos2Pipeline.fit(..., finetune_mode="full" or "lora")` in source ([pipeline.py](https://github.com/amazon-science/chronos-forecasting/blob/main/src/chronos/chronos2/pipeline.py)). The repo's training scripts are for the 2024 models and "may be outdated" ([scripts/README](https://github.com/amazon-science/chronos-forecasting/blob/main/scripts/README.md)) | Zero-shot | ✅ Zero-shot is a documented use. Fine-tuning on our simulator would learn the simulator (I3) |
| Chronos-2 status | Released 20 Oct 2025; 120M (small 28M); context 8192, horizon 1024. Claims "win rate of over 90% against Chronos-Bolt" (vendor claim). The README recommends Chronos-2 for production | Not used | ⚠️ The Bolt card says "A newer version of this model is available". CPU speed of Chronos-2 on our Mac is unmeasured |

**Verdict.** "Tiny + short context" is a *documented* configuration, but not a fair test of the family. It is the smallest model, it often gets under one patch of context, and it is past a stated weakness (short context underestimates trend). That weakness matches B3 (the straight line was earlier). Unverified until re-run with a longer context and a larger size.

### TSPulse r1

| Item | Official ([model card](https://huggingface.co/ibm-granite/granite-timeseries-tspulse-r1)) | Ours | Fair? |
|---|---|---|---|
| Tasks | Classification, anomaly detection, imputation, similarity search | Anomaly score (health score) + similarity (case memory) | ✅ Both in scope |
| Revision | `main` = `tspulse-hybrid-allhead-512-p8-r1`, recommended for anomaly detection. `tspulse-hybrid-dualhead-512-p8-r1` for imputation and search. `tspulse-block-dualhead-512-p16-r1` for classification | `main` (commit `2e64fcd`, which equals `main` per the [HF refs API](https://huggingface.co/api/models/ibm-granite/granite-timeseries-tspulse-r1/refs)) for both | ✅ AD / ❌ search uses the wrong revision |
| Context | Base context 512, patch 8 (config). AD: "at least 3–4× the base context length (i.e., ~1536–2048 points)". Search: "a minimum of 512 points" | Starts at 16 samples, left-padded to 512 | ❌ Far below both |
| How the AD score is built | Per head: squared error averaged over a window w, assigned to the window centre, stride 1. Ensemble = max of heads; w = 96 picked from {64, 96, 128}. "Triangulation" picks the best head with "a small labeled validation set" ([paper A.11.2](https://arxiv.org/abs/2505.13033)). The vendor notebook uses `TimeSeriesAnomalyDetectionPipeline` with `aggregation_length=64`, `smoothing_length=8`, `mask_type="user"` and a threshold of 0.6 ([notebook](https://github.com/ibm-granite/granite-tsfm/blob/main/notebooks/hfdemo/tspulse_anomaly_detection.ipynb)) | Error on the last 8 points only. Max over heads. Scaled by the max over healthy seeds 1–12. Loaded without `mask_type="user"` | ⚠️ Our own scoring, not the vendor pipeline. Window 8 vs 64–96. Effect of the default mask type in eval is unverified |
| Similarity | Semantic (register) embeddings, "robust to variations in time, magnitude, and noise". The helper `get_embeddings(component="decoder", mode="register")` is the default. The notebook uses L2 nearest neighbours ([search notebook](https://github.com/ibm-granite/granite-tsfm/blob/main/notebooks/hfdemo/tspulse_search_simple_example.ipynb)) | Backbone register tokens, cosine, `main` revision | ❌ Three differences from the vendor recipe. B6/H6 (29–55 % wrong) may partly come from this. Unverified |
| Support | IBM "will not be maintaining this code going forward"; fine-tuning script "to be added soon" | — | ⚠️ Vendor statement |
| Benchmarks | +20 % on TSB-AD, #1 univariate and multivariate (vendor claim). Paper: TSPulse ZS VUS-PR 0.48 (U) / 0.36 (M) vs Sub-PCA 0.42 / PCA 0.31 ([paper A.11.4](https://arxiv.org/abs/2505.13033)) | — | Vendor-run |

## 5. Fair simple baselines, as used in the papers' own benchmarks

- **Chronos papers.** The baselines include Naive, Seasonal Naive, AutoETS, AutoARIMA and AutoTheta, plus deep models. Scores are divided by Seasonal Naive per dataset and combined by geometric mean ([Chronos TMLR](https://arxiv.org/abs/2403.07815)). On Benchmark II (fev result files, our average):

  | Model | Rel. WQL | Rel. MASE |
  |---|---|---|
  | AutoETS | 0.814 | 0.943 |
  | AutoTheta | 0.793 | 0.859 |
  | AutoARIMA | 0.741 | 0.869 |
  | Chronos-Bolt tiny | 0.668 | 0.849 |
  | Chronos-Bolt base | 0.624 | 0.795 |

  So statistical baselines sit only 0–20 % behind on MASE.
- **Forecasting textbook.** Mean, naive, seasonal naive and drift "will serve as benchmarks"; a method that does not beat them "is not worth considering" ([FPP3 5.2](https://otexts.com/fpp3/simple-methods.html)).
  - Drift is a straight line from the first to the last point, a cousin of our Theil-Sen.
  - Benchmark intervals: σ√h for naive and σ√(h(1+h/(T−1))) for drift, assuming uncorrelated residuals. Bootstrapped residual paths need only "uncorrelated with constant variance" ([FPP3 5.5](https://otexts.com/fpp3/prediction-intervals.html)).
  - Bootstrapped paths give a *path* probability of exceeding the limit, which Chronos-Bolt cannot.
- **TSPulse / TSB-AD.** The baselines include statistical detectors: Sub-PCA, HBOS, IForest, LOF, MCD, POLY and KNN. TSB-AD found "simpler architectures and statistical methods often yield better performance" ([TSB-AD README](https://github.com/TheDatumOrg/TSB-AD)). Its main metric is VUS-PR.
- **Fair baselines for our cell.** This is a recommendation; the papers above set the pattern.
  - For early warning: Theil-Sen plus bootstrapped residual paths, so the straight line also gives a *chance*. Also drift with σ√h bands and AutoETS (Holt trend).
  - For deviation: our healthy-baseline bands, an EWMA chart and a CUSUM on stroke time.
  - Always add a random-score baseline ([Kim 2022](https://arxiv.org/abs/2109.05257)).

## Recommendation (not fact; owner decides)

### The gate

1. **Remove the gradual/sudden lookup from the gate.** Keep cause only as context on the warning ("likely causes: …, not calibrated before a stop").
2. **Gate on one forecast event.** Warn when P(stroke > 1000 ms at any step within 8 h) ≥ p_t, for at least 2 assessments in a row. Today `MISSES = 2` closes a warning; use the same count to open one.
3. **Compute that probability as a path probability.** Options: bootstrapped Theil-Sen or drift residual paths; original Chronos-T5 samples; or Chronos-Bolt margins with the gap to the true path probability stated. Do not label the per-step maximum "chance within 8 h".
4. **Until calibrated, set p_t by a false-warning budget.** Pick the owner's budget, for example ≤ 1 false warning per 40 healthy hours per station. Pick p_t on held-out healthy seeds to meet it, never on test seeds. Keep the "not calibrated" label.
5. **Once calibrated, set p_t = C/L.** Example only: a false warning costs a 10 min check and a stop costs 60 min, so p_t ≈ 0.17. Only a reliable probability earns this rule ([Richardson](https://www.ecmwf.int/sites/default/files/elibrary/2003/11922-predictability-and-economic-value.pdf)).
6. **Report by ground-truth type.** Report lead time, misses and false warnings per healthy hour split by the truth file's development type. The gate never reads it. Sudden stops then show honestly as "no lead possible".

### A fair model setup

1. **Match the false-warning rate.** Tune each method's threshold to the same false warnings per healthy hour on held-out seeds. Then compare lead time and misses on the test seeds.
2. **Give both methods a chance.** Run Theil-Sen with bootstrapped residuals beside Chronos. Use the same series, context, horizon and threshold rule.
3. **Give Chronos its documented setup.**
   - Sweep context (e.g. 2 h, 8 h, 24 h, up to 2048 steps), with no forecast before one patch (16 steps).
   - Try bolt-small and bolt-base.
   - Try Chronos-2 with pressure as a covariate (J7). Measure its CPU time first.
4. **Measure calibration before trusting a chance.**
   - Check PIT and 10–90 % coverage per horizon step on held-out runs.
   - Then apply split conformal across independent runs, or ACI online.
   - Fit an event-chance reliability diagram only once there are about 80 or more independent stop episodes per bin.
5. **Use TSPulse as documented.**
   - Use the dualhead revision and `get_embeddings` (decoder, register) for case memory, with at least 512 points.
   - Use the vendor AD pipeline with an aggregation window and `mask_type="user"`.
   - Pick head and threshold on a labelled validation split (triangulation).
   - Re-measure B6/H6 after these changes.
6. **Always include simple baselines.** Add naive, drift, AutoETS, EWMA, CUSUM and a random score. A model that does not beat them is "not worth considering" (FPP3).

## What this cannot prove

- **Simulator only.** Even a fair setup measures skill on our simulator (I3, B15). Near-linear ramps favour straight lines whatever the gate.
- **Too few stops.** Tens of stops cannot show that a 70 % chance means 70 %. Calibration done on the simulator will not carry over to a real cell without pilot data.
- **Costs unknown.** C/L needs real costs of a check and of a stop. Those are the owner's or the plant's numbers, not research facts.
- **Alarm norms.** ISA-18.2 and EEMUA figures are for operator alarms and are labelled example or good practice. No standard sets a rate for maintenance early warnings.
- **Vendor-run benchmarks.** The Chronos and TSPulse numbers above were produced by their authors (fev, TSB-AD runs in the TSPulse paper). We did not reproduce them.
- **Unverified items:**
  - the ISA "alert" definition, the 150/300 per day figures, and EEMUA's five-band table;
  - the full text of the AMOC paper (Fawcett & Provost);
  - Bröcker & Smith's per-bin guidance;
  - Murphy 1973 text;
  - ISO 13381-1:2025 status and content;
  - a recommended *minimum* context for Chronos-Bolt;
  - whether TSPulse's default `mask_type` changes eval outputs;
  - Chronos-2 CPU latency on our hardware.

## Addendum (#73, 2026-11-24): the gate measured both ways

Command: `evaluate-seeds --report --dataset uci-hydraulic --dataset metropt-3 --dataset skab --simulator physics`
(`embodiq/benchmark_report.py`; JSON plus the same report as a scorecard page). Chronos-Bolt tiny only; every
threshold from #72's budget (1 false warning per 40 healthy h) on validation healthy time. Simulation and public
analogues only; no number is evidence about a real factory.

**Final scoring rules (owner Q14; implementer's choices marked).** Hit = a warning inside ② out of spec → ③ stop,
lead to ③. Miss = a stop with none inside; a sudden fault (② = ③) is a miss with no lead possible. A warning in no
stop window is false; one before a part's ② is also on its own line. Not scored: out of spec with no stop in the
run (implementer: neither hit nor miss), not detectable, never out of spec. Shared credit (implementer): a hit whose
warning also falls in another part's out-of-spec time is credited and flagged, not resolved.

| track | gate | hits | false per healthy h | median lead |
|---|---|---|---|---|
| physics (simulated, 25 stops, 12 sudden) | signal-only: straight line, bootstrapped paths | 2 | 0 (240 h) | 14.2 h |
| | cause-table (today: 8 h line, likely causes on) | 2 | 0 | 14.0 h |
| | cause-table · Chronos ≥ 0.5 | 0 | 0 | – |
| MetroPT-3 (real analogue, 4 stops) | signal-only: straight line, bootstrapped paths | 1 | 0.023 (2899 h) | 16.7 h |
| | cause-table (today: 8 h line; no cause model) | 0 | 0.013 | – |
| | cause-table · Chronos ≥ 0.5 | 1 | 0.013 | 16.9 h |

- The table never acted: on the physics cell, with the legacy-trained likely-causes model, it hid no hit and
  prevented no false warning (5 story + 5 healthy seeds). On MetroPT-3 no cause model exists; it passes everything.
- Verdict: physics, signal-only "beats" on timing only (0.2 h); MetroPT-3, neither beats the other (thin evidence:
  1 of 4, 95 % interval 5-70 %). The data cannot choose between the gates; removing the table loses nothing measured.
- No method warned of any sudden stop (0 of 12). Chances stay "not calibrated" (25 and 4 independent stops vs about
  80 per probability band, K5).
