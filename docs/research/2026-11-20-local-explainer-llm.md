# A local LLM that explains incidents in English or German

Research date: 2026-11-20. Public sources only: Hugging Face model cards, license texts, vendor blogs, papers (arXiv, ACL), official runtime docs and GitHub discussions, public leaderboards (EuroEval, Vectara). Nothing was installed, downloaded or tested. Vendor statements are marked **vendor claim**. "Unverified" means we could not confirm it from a primary source. "Est." means our own arithmetic. Not legal advice; check licenses with counsel before shipping.

Builds on [industrial diagnosis models](2026-11-19-industrial-diagnosis-models.md) and [diagnosis training and confidence](2026-11-20-diagnosis-training-and-confidence.md). Those notes cover the diagnosis layers. This note covers only the last layer: turning a finished evidence pack into words.

**The job (context).** Earlier layers produce an evidence pack (JSON): incident, evidence IDs, cause set with probabilities, missing sensors, component location, matching approved SOP steps. The LLM must:

1. Write a short failure explanation and instructions, in English or German (user-selected).
2. Cite evidence IDs and SOP step IDs.
3. Never invent numbers, causes or steps.
4. Return schema-valid JSON. If validation fails, show a code template instead.

No user prompt. No tools. One call per incident.

**What already exists.** The cloud investigator ([embodiq/agent.py](../../embodiq/agent.py)) already does most of the safety work in code:

- Strict JSON schema (`REPORT`) and a second validation at the trust boundary (`validate`).
- Every finding must cite evidence IDs from the frozen incident; foreign IDs are rejected (`accepted`).
- Proposed steps carry only `procedure_id / version / source_signature / step_id`. Code then copies the step `instruction` **verbatim** from the approved procedure.
- The provider class accepts a loopback HTTP URL, so a local server could slot in behind the same interface. It calls the OpenAI **Responses** endpoint; whether llama.cpp or Ollama serve a compatible `/v1/responses` is unverified (see open questions).

The local explainer is a smaller job than the investigator: no tool loop, one fixed input, one short output.

## Plain-English summary

- ✅ **Licensing got easier in 2026.** Gemma 4 (E2B, E4B, 12B) is plain **Apache 2.0**, not the Gemma Terms of Use ([HF card](https://huggingface.co/google/gemma-4-E4B-it), [license page](https://gemma.ai/resources/apache-2/)). Qwen3 / Qwen3.5, Ministral 3, Granite 4.x, EuroLLM-9B-2512 are also Apache 2.0. Phi-4-mini is MIT.
- ❌ **Avoid three licenses for this product.** Llama's acceptable-use policy bans operating "heavy machinery" ([Llama 3.2 AUP](https://dev.meta.ai/llama/llama3_2/use-policy)). LFM (Liquid) is free only below USD 10M revenue ([LICENSE](https://huggingface.co/LiquidAI/LFM3-1.7B/raw/main/LICENSE)). Teuken v0.6 is non-commercial (CC-BY-NC-4.0).
- ✅ **Small models write passable German.** On the EuroEval German leaderboard, Gemma 4 E4B (rank score 2.41), Qwen3-8B (2.42) and Ministral 3 8B (2.38) sit close together; lower is better and the best model scores 1.44 ([EuroEval DE](https://euroeval.com/leaderboards/Monolingual/german/), read 2026-11-20). ⚠️ No benchmark tests German **technical maintenance** terms. We need our own glossary and a native-speaker check.
- ⚠️ **Small models invent facts when they rewrite data.** Older 7B models put a contradiction into ~50% of data-to-text outputs ([Kasner & Dušek, ACL 2024](https://arxiv.org/abs/2401.10186)). Current 4–8B models hallucinate in 5–7% of English news summaries; some new ones in 20%+ ([Vectara leaderboard](https://github.com/vectara/hallucination-leaderboard), 2026-10-22). So the **code validator is the safety layer**, not the model.
- ✅ **JSON-schema decoding is standard in every local runtime.** llama.cpp (`--json-schema`, `response_format`), Ollama (`format`), vLLM (xgrammar / guidance / outlines). Constraining did not lower accuracy for Llama-3.1-8B in [JSONSchemaBench](https://arxiv.org/html/2501.10868v3). ⚠️ Thinking modes and grammars still clash in some versions.
- ⚠️ **"<10 s for 300 tokens" holds only on stronger edge hardware.** It works on Apple Max chips, Jetson AGX Orin (4B) and Thor. A 3–4B model on a base M-chip, Orin Nano Super or Intel iGPU lands at ~9–12 s (est.). CPU-only industrial PCs miss it. Cutting output to ~150–200 tokens and streaming fixes most cases.
- ✅ **No per-machine fine-tuning is needed for the demo.** Forgis fine-tunes because its model must **know** the machine ([Gemmaverse: Forgis](https://deepmind.google/models/gemma/gemmaverse/forgis/), vendor claim). Ours only **rephrases** facts it is given. Papers show facts given in context beat facts trained in ([Ovadia et al.](https://arxiv.org/abs/2312.05934), [Gekhman et al.](https://arxiv.org/abs/2405.05904)).
- ✅ **Safety steps must stay verbatim.** OSHA requires lockout/tagout procedures to be "developed, documented and utilized", with "specific procedural steps", and pneumatic energy counts ([29 CFR 1910.147](https://www.osha.gov/laws-regs/regulations/standardnumber/1910/1910.147)). We found no vendor that documents this "IDs only, text from approved SOP" pattern ([vendor review below](#6-how-vendors-present-sop-based-guidance)). Our design already does it.

## Comparison table

Columns:

- **DE eval** is the EuroEval German generative rank score (lower is better; best model 1.44) plus germanquad reading-comprehension score. "–" means not ranked.
- **Halluc.** is the Vectara HHEM rate on English summaries. Lower is better.
- **CPU gen** is an estimate of generation speed on a fast desktop CPU at 4-bit. It is scaled from Llama-3.1-8B Q4_0 at 11.2 t/s on a Ryzen 7950X ([ik_llama #164](https://github.com/ikawrakow/ik_llama.cpp/discussions/164)). Laptop and industrial-PC CPUs are slower.

| Model (repo) | Size | Ctx | License | Commercial ok? | German evidence | Halluc. | JSON support | CPU gen (est.) |
|---|---|---|---|---|---|---|---|---|
| **google/gemma-4-E4B-it** (2026-04) | 4.5B eff / 8B total | 128K | Apache 2.0 | ✅ | DE eval 2.41, QA 57.7. MMMLU 76.6 | not listed | GGUF (official QAT q4_0), Ollama `gemma4`; grammar via runtime | ~15–20 t/s ⚠️ |
| google/gemma-4-12B-it (2026-05/06) | 12B | 256K | Apache 2.0 | ✅ | DE eval **2.04**, QA 56.1. MMMLU 83.4 | not listed | official QAT GGUF | ~7 t/s ❌ |
| google/gemma-4-E2B-it | 2.3B eff / 5.1B | 128K | Apache 2.0 | ✅ | DE eval 2.66. MMMLU 67.4 | not listed | GGUF, Ollama | ~30 t/s |
| google/gemma-3n-E4B-it (2025-06) | 4B eff / 8B | 32K | Gemma Terms ⚠️ | ⚠️ (see §1) | QA 50.2 (unranked). Global-MMLU-Lite 64.5 | not listed | GGUF, Ollama `gemma3n` | ~15–20 t/s ⚠️ |
| **Qwen/Qwen3-4B-Instruct-2507** | 4.0B | 262K | Apache 2.0 | ✅ | QA 55.4 (unranked); Qwen3-4B no-think 2.52. MMLU-ProX 61.6 | **5.7%** (qwen3-4b) | official GGUF, Ollama `qwen3` | ~20 t/s |
| Qwen/Qwen3-8B | 8.2B | 32K (131K YaRN) | Apache 2.0 | ✅ | DE eval 2.42 (no-think), QA 55.4 | **4.8%** | official GGUF, Ollama | ~10 t/s |
| Qwen/Qwen3.5-4B / -9B (2026-02/03) | 4.7B / 9.7B | 262K | Apache 2.0 | ✅ | DE eval 2.73 / 2.33, but QA only 24.9 / 33.2 ⚠️ | larger Qwen3.5: 10.5–12.1% | Ollama `qwen3.5`; thinks by default ⚠️ | ~18 / ~9 t/s |
| mistralai/Ministral-3-8B-Instruct-2512 | 8.9B | 256K | Apache 2.0 | ✅ | **German officially listed.** DE eval 2.38, QA 54.7 | ❌ **21.7%** | official GGUF, Ollama | ~9 t/s |
| mistralai/Ministral-3-3B-Instruct-2512 | 3.8B | 256K | Apache 2.0 | ✅ | DE eval 2.78 | ❌ 24.2% | official GGUF, Ollama | ~22 t/s |
| microsoft/Phi-4-mini-instruct | 3.8B | 128K | MIT | ✅ | German listed. Multilingual MMLU 49.3 | ❌ 23.5% | Ollama `phi4-mini` | ~22 t/s |
| ibm-granite/granite-4.2-3b / -8b (2026-08) | 3B / 8B | 128K | Apache 2.0 | ✅ | German tested by IBM. EuroEval only for 4.0 (unranked) | 4.0-h-small 5.2%; 3.3-8b 10.6% | official GGUF, Ollama `granite4.2` | ~25 / ~10 t/s |
| utter-project/EuroLLM-9B-Instruct-2512 | 9.2B | 32K | Apache 2.0 (card; no LICENSE file) | ✅ ⚠️ | All 24 EU languages. DE eval 2.65, QA **58.8**. Best EN→DE translation among 7–9B open models in its report | not listed | community GGUF only; no Ollama | ~9 t/s |
| meta-llama/Llama-3.2-3B-Instruct | 3.2B | 128K | Llama 3.2 Community | ❌ for us (AUP "heavy machinery") | German official. DE eval 2.89 | not listed | Ollama `llama3.2` | ~25 t/s |
| openGPT-X/Teuken-7B-instruct-commercial-v0.4 | 7.5B | 4K | Apache 2.0 | ✅ | German-first training. QA 48.2 (unranked); v0.6 ranks last of these (3.28) | not listed | no GGUF / Ollama | – |

Sources for the table: model cards listed in §1; EuroEval German generative data read 2026-11-20; Vectara README updated 2026-10-22. Qwen3-4B on Vectara is listed as `qwen/qwen3-4b`; whether it is the 2507 instruct build is unverified.

## 1. Candidate models and licenses

**Newest releases (checked 2026-11-20).**

- **Gemma 4** (2026-04-02 blog): E2B, E4B, 26B MoE, 31B, later a 12B dense. The E4B has 4.5B effective parameters (8B with embeddings) and 128K context. Thinking is off unless the system prompt starts with `<|think|>` ([HF card](https://huggingface.co/google/gemma-4-E4B-it), [blog](https://blog.google/innovation-and-ai/technology/developers-tools/gemma-4/)). The card names 35+ supported languages but does not list German by name.
- **Qwen3.5** small (0.8B / 2B / 4B / 9B), early 2026. "Qwen3.5 models operate in thinking mode by default." Disable with `chat_template_kwargs: {"enable_thinking": false}`. The `/no_think` switch is not supported ([HF card](https://huggingface.co/Qwen/Qwen3.5-4B)).
- **Qwen3-4B-Instruct-2507**: a non-thinking build of Qwen3-4B ([HF card](https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507)).
- **Ministral 3** (3B / 8B / 14B, 2025-12-02). German is one of 11 named languages ([HF card](https://huggingface.co/mistralai/Ministral-3-8B-Instruct-2512), [blog](https://mistral.ai/news/mistral-3)).
- **Granite 4.2** 3B / 8B (2026-08). IBM tests 12 languages including German ([HF card](https://huggingface.co/ibm-granite/granite-4.2-8b)).
- **EuroLLM-9B-Instruct-2512** (2026-01). A EuroLLM 1.5 9B preview exists, but its card states no license (unverified) ([HF](https://huggingface.co/utter-project/EuroLLM1.5-9B-SFT)).
- Others checked: Phi-4-mini (MIT), SmolLM3-3B (Apache 2.0), OLMo 3 7B (English only), Salamandra 7B (weak German post-training), Apertus v1.5 8B (Apache 2.0 plus a gated acceptable-use policy), Microsoft Aion-1.0 2.3B (MIT, published 2026-11-18, llama.cpp support unverified).
- No small Llama 4 exists. Llama 4 models are multimodal.

**License details that matter for a startup.**

| License | Key terms | Our reading |
|---|---|---|
| Apache 2.0 (Gemma 4, Qwen, Ministral 3, Granite, EuroLLM, SmolLM3) | Commercial use, modification and redistribution allowed. Keep the license and NOTICE files | ✅ Simplest. Ship the license text with the edge box |
| MIT (Phi-4-mini, Aion) | Same as above, shorter | ✅ |
| Gemma Terms of Use (Gemma 3n) | §3.2: Google may "restrict (remotely or otherwise) usage" it believes violates the terms. §3.1: you must pass the use restrictions into your customer agreements. The Prohibited Use Policy is incorporated. Fine-tunes and distillations count as "Model Derivatives". California law ([terms](https://gemma.ai/resources/terms/), [prohibited use](https://gemma.ai/resources/prohibited-use/)) | ⚠️ Usable, but it adds contract work. No reason to pick it now that Gemma 4 is Apache 2.0 |
| Llama 3.x Community | "Built with Llama" display; fine-tune names must start with "Llama"; 700M MAU clause. The AUP bans use to operate "critical infrastructure, transportation technologies, or heavy machinery" ([AUP](https://dev.meta.ai/llama/llama3_2/use-policy)) | ❌ An explainer is not "operating" a machine, but the clause invites a legal question in every industrial sale. Avoid |
| Llama 4 EU clause | Rights for multimodal Llama 4 models "are not being granted to you if you are … a company with a principal place of business in the European Union" ([Llama 4 AUP](https://dev.meta.ai/llama/llama4/use-policy/)) | ❌ Blocks EU-based companies. Llama 3.2 1B/3B are text-only, so the clause does not hit them |
| LFM Open License v1.0 (Liquid LFM2/2.5/3) | Commercial use licensed only below USD 10M annual revenue | ❌ A trap for a growing startup |
| CC-BY-NC-4.0 (Teuken v0.6) | Non-commercial | ❌ The older v0.4 "commercial" build is Apache 2.0 |

## 2. German quality

**EuroEval German generative leaderboard** (data read 2026-11-20; 470 rows; [site](https://euroeval.com/leaderboards/Monolingual/german/)). Rank score: 1 is best; the top model scores 1.44. QA = germanquad (reading comprehension, first metric). Sum = mlsum_de (summarization, first metric).

| Model | Rank score | QA | Sum |
|---|---|---|---|
| Gemma 4 12B-it | 2.04 | 56.1 | 32.2 |
| Qwen3-4B-Thinking-2507 | 2.08 | 53.4 | 34.2 |
| Qwen3.5-9B (thinking) | 2.33 | 33.2 | 33.4 |
| Ministral-3-8B-Instruct-2512 | 2.38 | 54.7 | 30.4 |
| **Gemma 4 E4B-it** | 2.41 | **57.7** | 32.6 |
| Qwen3-8B (no thinking) | 2.42 | 55.4 | 34.5 |
| Qwen3-4B (no thinking) | 2.52 | 53.4 | 34.9 |
| Llama-3.1-8B-Instruct | 2.54 | 52.4 | 36.4 |
| EuroLLM-9B-Instruct-2512 | 2.65 | 58.8 | 32.9 |
| Gemma 4 E2B-it | 2.66 | 50.2 | 33.3 |
| Qwen3.5-4B (thinking) | 2.73 | 24.9 | 29.1 |
| Ministral-3-3B-Instruct-2512 | 2.78 | 45.1 | 29.7 |
| Llama-3.2-3B-Instruct | 2.89 | 45.3 | 34.8 |
| Teuken-7B-instruct-v0.6 | 3.28 | 54.4 | 31.6 |

- ➡️ Among 4–9B models, the spread is small (2.38–2.65). Model choice matters less than prompt and validation.
- ⚠️ Qwen3.5 instruct scores low on QA (24.9 / 33.2) while its base models score 69–73. Likely a thinking-mode or answer-format effect (our inference). Test with thinking off before ruling it out.
- EuroEval also measures a "hallucination rate" in German, but only a few small models have it: Ministral-3-3B 6.12%, Apertus-v1.5-8B 2.17% ([method](https://euroeval.com/tasks/hallucination-detection)). Not measured for Gemma 4 E4B or Qwen3.

**Other German evidence.**

- EuroLLM-9B report, WMT24++ EN→DE: EuroLLM-9B 82.25, Llama-3.1-8B 78.38, Gemma-2-9B 78.10, Teuken-7B 77.93 ([arXiv 2506.04079](https://arxiv.org/abs/2506.04079), tables 18–19). Older competitors only.
- Model-card multilingual scores (self-reported): Gemma 4 E4B MMMLU 76.6; Qwen3.5-4B MMMLU 76.1; Ministral 3 8B base Multilingual MMLU 0.706; Phi-4-mini Multilingual MMLU 49.3; Llama-3.2-3B "MMLU German" 53.3.
- **German machinery manual.** Agri-Query used a German agricultural-machinery manual with English questions. Unanswerable-question hallucination: Qwen3 8B 14.8%, Llama 3.2 3B 18.5%, Llama 3.1 8B 22.2% ([arXiv 2508.18093](https://arxiv.org/abs/2508.18093)). Closest study to our domain; still not German output.
- **Hallucination by language.** Across 30 languages and 11 models of 2–9B, rates were 7–12% of tokens; smaller models hallucinated more; Gemma lowest ([Ul Islam et al., EMNLP 2025](https://arxiv.org/abs/2502.12769)). German-only numbers: unverified.
- **Wrong-language replies.** The Language Confusion Benchmark found English-centric tuning makes models answer in the wrong language; ~10% multilingual tuning data nearly fixes it ([arXiv 2406.20052](https://arxiv.org/abs/2406.20052)). Only ≥35B models were tested. Small-model rates: unverified.

**Technical-term risk.**

- ❌ We found no study of German **industrial terminology** errors for small models.
- Prompt glossaries improve term use but "lack a guarantee" that terms appear ([WMT 2025, arXiv 2510.17504](https://arxiv.org/abs/2510.17504); [arXiv 2511.07461](https://arxiv.org/abs/2511.07461)).
- ➡️ Recommendation: keep an approved EN↔DE term list per component and fault (for example "extended end-position sensor", "air leak", "guide friction"). The validator checks that the German text uses the approved term for each cited component and cause. A native-speaking technician signs off the list. The German terms themselves are a product decision, not a research finding.
- ⚠️ SOP steps are copied verbatim, so German output needs an **approved German SOP version**. The LLM must not translate a safety step. If no German version exists, show the English step text, labelled as such.

## 3. Structured and grounded output

**Constrained decoding in local runtimes.**

| Runtime | How | Limits and gotchas |
|---|---|---|
| llama.cpp | CLI `-j/--json-schema`, `-jf`; server `json_schema` on `/completion`; `response_format` on `/v1/chat/completions` ([grammars README](https://github.com/ggml-org/llama.cpp/blob/master/grammars/README.md), [server README](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md)) | Schema is "not injected into the prompt". "Unsupported features are skipped silently." No `uniqueItems`, `not`, `if/then/else`; nested `$ref` broken; `minimum/maximum` integers only. Grammar + reasoning issues in [#12204](https://github.com/ggml-org/llama.cpp/discussions/12204), [#15341](https://github.com/ggml-org/llama.cpp/discussions/15341) |
| Ollama | `format` = JSON schema on `/api/chat`, since Dec 2024 ([blog](https://ollama.com/blog/structured-outputs)) | [#14645](https://github.com/ollama/ollama/issues/14645): `format` ignored with `think=False` on qwen3.5 (v0.17.6). Pin the version and test |
| vLLM | `response_format` json_schema or `structured_outputs`; backends xgrammar, guidance, outlines ([docs](https://raw.githubusercontent.com/vllm-project/vllm/main/docs/features/structured_outputs.md)) | `guided_*` fields removed in v0.12.0. Some reasoning models need `enable_in_reasoning` |
| LM Studio / MLX | `response_format` json_schema; GGUF via llama.cpp, MLX via Outlines ([docs](https://lmstudio.ai/docs/developer/openai-compat/structured-output)) | Docs: "Not all models are capable of structured output, particularly LLMs below 7B parameters" |

- ✅ Our `REPORT`-style schema (objects, string arrays, integer arrays, one enum, `additionalProperties: false`) uses only supported features. Keep it that way: no `uniqueItems`, no nested `$ref`. Enforce uniqueness and ID membership in code, as `agent.py` already does.

**Does constraining hurt quality?**

- Claim: format restrictions cause a "significant decline in reasoning abilities" ([Tam et al., arXiv 2408.02442](https://arxiv.org/abs/2408.02442)).
- Rebuttal with matched prompts, Llama-3-8B: GSM8K 0.77 unstructured vs 0.78 structured ([dottxt](https://blog.dottxt.ai/say-what-you-mean.html), vendor blog).
- JSONSchemaBench, Llama-3.1-8B, GSM8K: 80.1 unconstrained vs 82.4 llama.cpp grammar vs 83.7 XGrammar ([arXiv 2501.10868](https://arxiv.org/html/2501.10868v3)). ⚠️ In that setup llama.cpp grammar took ~28–30 ms per token vs 15.4 ms unconstrained. Measure on our device.
- ⚠️ For sub-3B models, hard schema decoding raised validity from 61.5% to 100% but cut task accuracy from 19.7% to 11.0% ("Constraint Tax", [arXiv 2605.26128](https://arxiv.org/abs/2605.26128), single-author preprint). Its advice: "reason free, constrain late".
- ➡️ Our task needs little reasoning; the diagnosis is already done. So the tax should be small. Still prefer ≥4B models and a flat, simple schema.

**Faithfulness numbers for small models.**

| Benchmark | Task | Small-model results |
|---|---|---|
| [Vectara HHEM](https://github.com/vectara/hallucination-leaderboard), 2026-10-22, English | Summarize given article | Gemma-3-12B 4.4%, Qwen3-8B 4.8%, Granite-4.0-h-small 5.2%, Qwen3-4B 5.7%, Gemma-3-4B 6.4% (answers only 67.3%), Ministral-8B-2410 7.4%, Ministral-3-8B-2512 **21.7%**, Phi-4-mini 23.5%, Ministral-3-3B-2512 24.2%. Gemma 4 small and Qwen3.5 small not listed; larger Qwen3.5 models 10.5–12.1% |
| [RAGTruth](https://arxiv.org/abs/2401.00396) (2024) | Data-to-text from JSON | Responses with a hallucination: Mistral-7B 92.7%, Llama-2-7B 86.0%, GPT-4 28.1%. Data-to-text was the worst task; errors clustered on attributes and time values |
| [Kasner & Dušek, ACL 2024](https://arxiv.org/abs/2401.10186) | JSON/CSV to text, 7B zero-shot | >80% of outputs had ≥1 semantic error; 46.8–53.6% contained a statement contradicting the data |
| FACTS Grounding (DeepMind) | Long-form answer from a document | Gemma 3 card (self-reported): 4B 70.1, 12B 75.8. Live leaderboard not readable by our tools (unverified) |

- ➡️ Even the best 4–8B models make some error in ~5% of summaries. Older 7B models erred in about half of data-to-text outputs. We cannot trust the text; we must check it.
- ➡️ Recommendation: two code checks catch the dangerous errors.
  1. **Numbers.** Every number in the text must equal a number in the pack (after unit and rounding rules). Or, stricter: the model writes placeholders such as `{ev:12}` and code fills in the value.
  2. **IDs.** Every cited evidence ID and SOP step ID must exist in this pack. `agent.py` already does this.

## 4. Hardware and latency

**Memory.** 4-bit GGUF files: Llama-3.2-3B Q4_K_M 2.02 GB; Qwen3-4B 2.50 GB; Llama-3.1-8B 4.92 GB; Qwen3-8B 5.03 GB (bartowski GGUF repos). KV cache for ~3k tokens adds ~0.4–0.5 GB (est.). Budget file size + 0.5–1 GB. Gemma 4 E4B: 8B total parameters, but Per-Layer Embeddings can stay off the accelerator; its real 4-bit footprint in llama.cpp is unverified (expect ~3–5 GB).

**Measured speeds (4-bit, batch 1).**

| Platform | Model | Prompt (pp) | Generation (tg) | Source |
|---|---|---|---|---|
| Apple M1 / M2 / M3 / M4 (base) | Llama 7B Q4_0 | 118 / 180 / 187 / 221 t/s | 14.2 / 21.9 / 21.3 / 24.1 t/s | [llama.cpp #4167](https://github.com/ggml-org/llama.cpp/discussions/4167) |
| Apple M4 Pro 20c / M4 Max 40c | Llama 7B Q4_0 | 440 / 886 t/s | 50.7 / 83.1 t/s | same |
| Ryzen 7950X (16 threads, CPU) | Llama-3.1-8B Q4_0 | 153.5 t/s | 11.2 t/s | [ik_llama #164](https://github.com/ikawrakow/ik_llama.cpp/discussions/164) |
| Ryzen AI 5 340 / Intel N150 (CPU) | Llama 3.2 3B (Ollama) | – | 23.8 / 9.1 t/s | [geerlingguy benchmarks](https://github.com/geerlingguy/ai-benchmarks) (non-primary) |
| Jetson Orin NX 16GB | Qwen3-4B / Qwen3-8B INT4 AWQ | 2048 tok in 1.88 s / 2.94 s | 29.2 / 17.5 t/s | [TensorRT Edge-LLM](https://nvidia.github.io/TensorRT-Edge-LLM/latest/user_guide/performance/performance-benchmarks.html) |
| Jetson AGX Orin 64GB | Qwen3-4B / Qwen3-8B | 0.76 s / 1.38 s | 50.7 / 30.6 t/s | same |
| Jetson AGX Thor | Qwen3-4B / Qwen3.5-9B | 0.37 s / 0.68 s | 76.5 / 41.3 t/s | same |
| Jetson Orin Nano Super | Llama 3.2 3B / Llama 3.1 8B (MLC INT4) | not given | 43.1 / 19.1 t/s | [Jetson AI Lab](https://www.jetson-ai-lab.com/archive/benchmarks.html) |
| Intel Core Ultra 7 155H / 288V iGPU | Llama 3.2 3B / Llama 3.1 8B (OpenVINO int4) | not given | 31.8 / 16.5 and 40.7 / 20.9 t/s | [Intel white paper](https://cdrdv2-public.intel.com/850477/decentralizing-generative-ai-inference-on-device-white-paper.pdf) (vendor claim) |

**Is ~300 tokens in <10 s realistic?** Arithmetic: T = 2000 / pp + 300 / tg. It ignores model load, grammar overhead and slowdown at longer context, so real times are higher.

| Platform | Model | Est. time | Verdict |
|---|---|---|---|
| M4 Max | 7B | 2.3 + 3.6 = 5.9 s | ✅ |
| M4 Pro | 7B | 4.5 + 5.9 = 10.5 s | ⚠️ |
| M4 base | 7B | 9.0 + 12.4 = 21.5 s | ❌ |
| M4 base | 3–4B (scaled ~2×) | ~4.3 + ~6.6 ≈ 11 s | ⚠️ |
| Ryzen 7950X CPU | 8B / 4B | ~40 s / ~20 s | ❌ |
| Orin Nano Super | 3B | ~1.5–2 + 7.0 ≈ 9 s (prefill assumed like Orin NX) | ⚠️ |
| Orin NX | Qwen3-4B | 1.9 + 10.3 = 12.2 s | ❌ |
| AGX Orin | Qwen3-4B / Qwen3-8B | 6.7 s / 11.2 s | ✅ / ⚠️ |
| AGX Thor | Qwen3-8B | 0.7 + 6.5 = 7.1 s | ✅ |
| Core Ultra 288V iGPU | 3B / 8B | ~11 s / >14 s | ⚠️ / ❌ |

- ➡️ Generation dominates on weak devices. Output length is the main lever.
- ➡️ Recommendations, not facts:
  1. Cap output at ~150–200 tokens. At 200 tokens, the ⚠️ rows above drop under 10 s.
  2. Put fixed text (instructions, schema, glossary) first and reuse the prompt cache (llama.cpp `cache_prompt`).
  3. Stream the text so the first sentence shows in ~2–3 s.
  4. Keep thinking off.
  5. Do not print SOP step text through the model. Code inserts it, so those tokens cost nothing.
  6. Show the template explanation at once; replace it when the LLM text passes validation.

## 5. Fine-tune or not?

**What Forgis does (vendor claim).** Forgis picked Gemma 3n E4B after benchmarking Qwen 2.5 3B, Llama 3.2 3B and Phi-3.5-mini. It "customizes the model for each machine by fine-tuning it on its specific manuals and maintenance logs." The model reads 256-dim machine-state embeddings from Forgis's Hyperion world model through 125 added "machine tokens". It runs offline on one edge GPU. Claims: "60% reduced downtime, 30% improved efficiency, and 70% less scrap". No accuracy, latency or language data ([Gemmaverse: Forgis](https://deepmind.google/models/gemma/gemmaverse/forgis/)).

➡️ Forgis needs fine-tuning because its model must learn a new input type and **know** machine facts. Our model is handed every fact in plain JSON. It only needs to phrase them.

**What papers say.**

- Facts in context beat facts trained in. Mistral-7B current-events accuracy: base 0.481, + RAG **0.875**, fine-tuned 0.504. Llama2-7B fell **below** base after fine-tuning (0.219 vs 0.353) ([Ovadia et al., arXiv 2312.05934](https://arxiv.org/abs/2312.05934)).
- Training on new facts raises hallucination. New-knowledge examples are learned slowly and, once learned, "linearly increase the model's tendency to hallucinate" ([Gekhman et al., EMNLP 2024](https://arxiv.org/abs/2405.05904)).
- For rare facts (like one machine's manual), "RAG surpasses FT by a large margin" ([Soudani et al., arXiv 2403.01432](https://arxiv.org/abs/2403.01432)).
- If you fine-tune, do it **with the evidence in the prompt**. RAFT trains on question + documents + cited answer. Llama2-7B HotpotQA: 35.28 RAFT vs 4.41 domain fine-tune + RAG ([arXiv 2403.10131](https://arxiv.org/abs/2403.10131)).
- Fine-tuning helps format. A fine-tuned Mistral-7B with constrained decoding reached 99.5% schema accuracy ([SLOT, arXiv 2505.04016](https://arxiv.org/abs/2505.04016)).
- Bigger fine-tuned data-to-text models read better but are not more faithful ([arXiv 2407.14088](https://arxiv.org/abs/2407.14088)).

**Recommendation.**

| Stage | Approach | Why |
|---|---|---|
| Demo | No fine-tuning. Fixed system prompt + 2–3 worked examples per language + JSON schema + EN/DE term list + code validator + template fallback | Every fact is in the pack. Papers favour context over training for facts |
| Later, if the bake-off shows style or German term errors | One LoRA per **language and product family**, not per machine. Train RAFT-style: evidence pack in, validated explanation out | Fixes tone and terms. Does not teach facts, so it does not add hallucination risk from new knowledge |
| Avoid | Fine-tuning on raw manuals or logs per machine | Adds unknown facts; raises hallucination risk (Gekhman); costs a training run per machine |

## 6. How vendors present SOP-based guidance

All rows are **vendor claims** unless marked.

| Vendor | What they say | Cites sources? | Verbatim steps / human approval? | Edge / German |
|---|---|---|---|---|
| Siemens Industrial Copilot | Uses "documentation, manuals, or worker instructions" plus sensor data; explains error codes in plain language; claims 25% less reactive maintenance time | not documented | not documented | On-prem bundle on SIMATIC IPC with NVIDIA NIM announced Nov 2024 as "planned" (general availability unverified). Earlier versions on Azure OpenAI |
| Tractian Copilot | Uses "sensor readings, maintenance history, equipment manuals"; "OEM-compliant guidance"; steps include torque values and safety notes "with clear references"; can generate SOPs | "clear references" | AI-generated SOPs; no human approval step described | Manuals offline on mobile; LLM not named |
| Augury | Agents on Google Gemini + AVEVA CONNECT; suggests corrective actions; "For critical equipment, Augury vibration analysts then validate the AI diagnosis" | not documented | human analyst check for critical assets | Cloud |
| Cognite Atlas AI | "Source citations make answers verifiable"; grounded in its knowledge graph | ✅ claimed | not documented | Cloud |
| Microsoft Factory Operations Agent | Natural-language access to plant metrics. A Microsoft Learn page reportedly says the preview was deprecated 30 May 2025 (unverified) | – | – | Cloud |
| Rockwell FactoryTalk Optix AI Assistant | Design-time only; reportedly cannot write to controllers or "perform safety-critical actions" (docs returned 403; unverified) | – | – | – |

- ➡️ No vendor we found documents "show only approved SOP steps by ID, text copied verbatim, human performs them". Tractian even generates SOPs. Our design is stricter. This could be a selling point for safety-minded plants (our inference).

**Safety and regulation (primary text where we could read it).**

- **OSHA 29 CFR 1910.147** ([text](https://www.osha.gov/laws-regs/regulations/standardnumber/1910/1910.147)):
  - (c)(4)(i): "Procedures shall be developed, documented and utilized for the control of potentially hazardous energy".
  - (c)(4)(ii)(B): "Specific procedural steps for shutting down, isolating, blocking and securing machines or equipment".
  - The energy-source definition includes "pneumatic". (d)(5)(i): "all potentially hazardous stored or residual energy shall be relieved, disconnected, restrained". That covers trapped air in our cylinders.
  - (c)(6): periodic inspection "at least annually".
  - ➡️ Our reading: generated text cannot be the energy-control procedure. The explainer may **point to** the approved LOTO step by ID; code shows its approved text.
- **EU Machinery Regulation 2023/1230** applies from 20 January 2027 (per EU-OSHA; EUR-Lex text not read, so unverified). Instructions may be digital. ML that ensures **safety functions** triggers third-party conformity assessment (Annex I Part A; read via secondary sources, EUR-Lex blocked our fetch). An explainer outside any safety function is likely outside that annex (our inference, not legal advice).
- **EU AI Act** Art. 6(1): high-risk applies to AI "intended to be used as a safety component of a product" under Annex I legislation that needs third-party assessment. Art. 3(14) defines a safety component by its safety function. A 2026 "Digital Omnibus" reportedly moves Annex I obligations to 2 Aug 2028 (secondary source, unverified in the Official Journal).
- **NIST AI 600-1** names "confabulation" and warns that "GAI outputs may also include confabulated logic or citations", and about automation bias ([NIST AI 600-1](https://nvlpubs.nist.gov/nistpubs/ai/NIST.AI.600-1.pdf)).
- ❌ We found no BSI, VDI, ISO or EU-OSHA text that says LLM safety instructions must not replace approved procedures. The rule follows from OSHA's documented-procedure requirement (our reading).

➡️ Design rules for the explainer (recommendations):

1. The model outputs SOP **step IDs only**. Code inserts the approved text, as `agent.py` does today.
2. LOTO and energy-release steps always come from the SOP, in SOP order. The model may not reorder, merge or summarize them.
3. If no approved SOP step matches, say so and show no steps. Never fill the gap with model text.
4. Label the explanation as a hypothesis from the cause set, consistent with [ADR 0001](../adr/0001-preserve-observations-without-diagnoses.md) and the investigator's `cause_status: unresolved`.
5. Keep the LLM out of any safety function or machine command path.

## Recommendation for the demo

**Default: `google/gemma-4-E4B-it`, 4-bit (official QAT q4_0 GGUF), via llama.cpp server or Ollama, thinking off.**

- ✅ Apache 2.0, no gating, no use-policy pass-through.
- ✅ Best German reading-comprehension score among 4–8B models on EuroEval (57.7), rank score 2.41.
- ✅ Thinking is off by default; 128K context; official 4-bit build.
- ⚠️ Not on the Vectara or EuroEval hallucination lists. The bake-off must measure this.
- ⚠️ 8B total parameters; check real memory on the target box.

**Backup: `Qwen/Qwen3-4B-Instruct-2507`, 4-bit (official GGUF).**

- ✅ Apache 2.0; non-thinking build, so no think/grammar clash.
- ✅ Low English hallucination for Qwen3-4B on Vectara (5.7%); Qwen3-8B at 4.8% is the upgrade path if hardware allows.
- ✅ NVIDIA publishes Jetson numbers for this family (AGX Orin 6.7 s est. for our job).
- ⚠️ German slightly weaker (Qwen3-4B no-think rank 2.52; germanquad 55.4).

**Also run in the bake-off, not as default:** EuroLLM-9B-Instruct-2512 as a German-quality reference (slower, no Ollama). Ministral 3 8B only if its Vectara 21.7% does not repeat on our packs.

**Bake-off test (later, small).**

1. Build 20 evidence packs from the simulator: 4 per fault A–E. Include 4 packs with a missing sensor and 4 with a 2–3 cause set.
2. Run each pack in EN and DE for each model: 20 × 2 × 3 models = 120 runs. Temperature 0. Same prompt, schema and glossary.
3. Check each output in code:
   1. JSON validates against the schema.
   2. Every number in the text matches a pack value (after unit and rounding rules).
   3. Every evidence ID and SOP step ID exists in the pack.
   4. No cause outside the cause set is named.
   5. German output uses the approved term for each cited component and cause; no English words left in it except IDs and units.
   6. Output language matches the request.
   7. Latency: time to first token and total time, on the actual demo hardware.
4. Have one native German technician rate 20 DE outputs per model: correct, clear, would act on it (yes/no).
5. Pass bar (suggested): ≥95% schema-valid, 0 number or ID errors after validation, ≤10% template fallbacks, total time <10 s at p90.
6. Record results as a new research note.

## Open questions

1. Does llama.cpp or Ollama serve an OpenAI **Responses**-compatible endpoint, or do we need a chat-completions adapter next to `OpenAIResponses`? Unverified.
2. Real memory and speed of Gemma 4 E4B (Per-Layer Embeddings) in llama.cpp on our target box. No primary benchmark found.
3. Which demo hardware: a MacBook, a Jetson, or an industrial PC? The <10 s target depends on it.
4. Do customers have approved **German** SOP versions? If not, what is shown for DE users?
5. Who approves the EN↔DE term list, and how is it versioned with the SOP?
6. How strict is the number check: exact copy, or placeholders filled by code? Placeholders are safer but make the text stiffer.
7. Should the template explanation be good enough to ship without any LLM? It is the fallback anyway.
8. Glossary gaps: "evidence pack", "explainer" and "template fallback" are not in [GLOSSARY.md](../GLOSSARY.md). Capture via the domain-modeling skill before building. Note: the glossary already says an incident checklist is drawn from an approved SOP and must not be called a "generated SOP"; the explainer must respect that.
