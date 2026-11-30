# Writer bake-off: Gemma 4 E4B vs Qwen3-4B-Instruct-2507 on the demo Mac (#59)

Date: 2026-11-21. Simulated packs only. Nothing here says how either model does on a real factory.

## Summary

- ✅ **Fact.** On 20 evidence packs, the check passed Gemma's German text on 15/20 packs and Qwen's on 0/20. In English, it passed Gemma's text on 0/20 and Qwen's on 9/20.
- ✅ **Fact.** The template passed the check on 20/20 packs in both languages. It also scored 10/10 on #53's score every time. Model text never scored higher than the template: it tied or scored lower on every pack, in every run and language.
- ✅ **Fact.** Gemma's 20 English rejections all have one cause: safety steps. Since 628d730, the check rejects any safety step that is not the SOP's approved German wording, word for word. Gemma translates the safety steps into English; Qwen copies them in German.
- ➡️ **Counterfactual (no new inference).** We re-checked the saved texts with each safety step set to its approved wording, as if code owned the safety steps. Gemma English would then pass 20/20, and Gemma German stays 15/20. Qwen gains nothing: its rejections have other causes.
- ✅ **Fact.** Follow-up answers (English only): Gemma alone answered 108/191 correctly, Qwen alone 105/191. The retrieval baseline got 131/191 and beats both.
- ✅ **Fact.** A median request takes 42–52 s for either model on this busy Mac (2 runs; the load average was 10–23). Loading from unloaded takes 3–11 s for either model. Ollama reports about 3.0 GB for Gemma and 3.3 GB for Qwen.
- ⚠️ **Live demo (full story, real Gemma, German site).** Model text was shown for 2 of 6 episodes. The 4 template fallbacks: 1 rejected by the check, 1 request time-out, 2 never asked ("queue is full"). The 2 never asked showed no fallback label (open owner decision, see §5).
- 💡 **Recommendation (the owner decides).** Keep Gemma 4 E4B as the default for a German-site demo. Before an English-site demo, decide on code-owned safety steps (§6). The default is now a setting: `--model` on `demo`/`dashboard`, or `EMBODIQ_MODEL`.

## 1. Set-up

| Item | Value |
|---|---|
| Machine | Apple M4, 16 GB, macOS 15 (Darwin 24.6) |
| Runtime | Ollama 0.40.16 (Homebrew service), loopback `http://127.0.0.1:11434/v1`, `num_ctx` 8192, `OLLAMA_NUM_PARALLEL=1` |
| Models | `gemma-4-e4b-it-q4_0` (official QAT q4_0 GGUF), `qwen3-4b-instruct-2507-q4_k_m` (unsloth Q4_K_M GGUF), thinking off, temperature 0 |
| Packs | 20 evidence packs, built with the current code (628d730) and the real likely-causes model: full-story seeds 47, 11 and 23 (6 packs each), air-leak seeds 45 and 7 (1 each). Early warning on (straight line). No pack had case matches. |
| Baselines | Explanation: the fixed template (#53). Follow-ups: the retrieval baseline (#56), on the same packs and questions. |
| Checks | `writer.check` (the hard rules that decide what is shown) and `explanation.score` (#53's 10 rule checks). For follow-ups: `follow_up.check` and `follow_up.grade` (pack-text keys). |
| Runs | Run 1: Gemma, then Qwen. English, then German. Explanations and follow-ups. Run 2: Qwen, then Gemma. German, then English. Explanations only (timing spread). |
| Tool | `scripts/writer-bakeoff.py` (`embodiq/bakeoff.py`). It records the load average with every request. |

⚠️ **Load.** Earlier benches (#54–#56) ran next to 3–5 other agents at a load average of 15–23. This time only this agent ran. Even so, the Mac was not quiet: Spotlight indexing (`mds_stores`) and other apps kept the load average at 7 before the run started. During run 1 it was 13–23, partly from this agent's own test suite during the first half. Timings from this run and the earlier ones are comparable only roughly. All rule-check results come from temperature-0 inference, and load does not change them.

## 2. Incident explanation (run 1)

| Model · language | Shown as model-written | Fallback rate | Fallback reasons (packs) | Template scored higher / tied / model higher | Median / p90 / max s | Load avg (median) |
|---|---|---|---|---|---|---|
| Gemma · DE | **15/20** | 25 % | components 5 ("where to fix" leaves out the location) | 5 / 15 / 0 | 48.1 / 58.8 / 59.0 | 23.1 |
| Gemma · EN | 0/20 | 100 % | safety_steps 20 (translated) | 20 / 0 / 0 | 45.8 / 70.4 / 76.7 | 17.1 |
| Qwen · DE | 0/20 | 100 % | schema 8, numbers/IDs 6 (writes "SOP-ID" literally), sop 6, confidence 3, causal wording 1 | 20 / 0 / 0 | 51.5 / 58.1 / 59.2 | 23.0 |
| Qwen · EN | **9/20** | 55 % | schema 8 (a section with no valid citation), numbers/IDs 3 | 11 / 9 / 0 | 46.9 / 56.0 / 59.0 | 13.3 |

No request timed out, and none was cut at the output limit.

Spread over 2 runs (run 2: the model order and the language order reversed, no tests running):
- Every pack took the same path and the same fallback reason in both runs, for all four model-language pairs. Shown counts: Gemma DE 15/15, Gemma EN 0/0, Qwen DE 0/0, Qwen EN 9/9.
- Run 2 was faster because the load was lower: the load-average median fell from 12–23 to 10–14.

| Model · language | Run 1 median / p90 / max s (load) | Run 2 median / p90 / max s (load) | Both runs, 40 requests |
|---|---|---|---|
| Gemma · DE | 48.1 / 58.8 / 59.0 (23.1) | 42.0 / 49.5 / 53.8 (13.5) | 45.5 / 56.0 / 59.0 |
| Gemma · EN | 45.8 / 70.4 / 76.7 (17.1) | 42.7 / 51.8 / 57.5 (12.1) | 44.5 / 57.5 / 76.7 |
| Qwen · DE | 51.5 / 58.1 / 59.2 (23.0) | 45.3 / 53.7 / 57.9 (12.1) | 47.5 / 57.3 / 59.2 |
| Qwen · EN | 46.9 / 56.0 / 59.0 (13.3) | 45.5 / 53.5 / 54.6 (10.4) | 46.5 / 54.5 / 59.0 |

Code-owned safety steps (counterfactual on the run-1 texts; the check is re-applied, nothing is asked again):

| Model · language | Passes now | Would pass | Still rejected for |
|---|---|---|---|
| Gemma · DE | 15 | 15 | components 5 |
| Gemma · EN | 0 | **20** | — |
| Qwen · DE | 0 | 0 | sop 6, numbers/IDs 6, confidence 3, causal 1; 8 had no parseable text |
| Qwen · EN | 9 | 9 | numbers/IDs 3; 8 had no parseable text |

Short notes per language. These are observations, not ratings; no human has rated the text.
- German: Gemma writes terse fragments, such as "StrokeTime von 442,7 ms zu 1004,5 ms". Qwen fails before style matters: it leaves out citations, writes "SOP-ID" instead of the ID, and drops the measured-confidence text.
- English: Gemma's text is also terse ("fitting P1-F2 at behind guard door 2 on Pusher P1"), and it translates the German SOP's safety steps. Qwen's text is in fuller sentences and keeps safety steps in German, but 8/20 answers leave a section without valid citations.

## 3. Follow-up answers (run 1, English only; 191 questions = 20 packs × the fixed set)

| | Gemma alone | Qwen alone | Retrieval baseline |
|---|---|---|---|
| All | 108/191 | 105/191 | **131/191** |
| Answerable | 68/131 | 65/131 | **111/131** |
| Off-pack (should say "not in the evidence") | **40/60** | **40/60** | 20/60 |
| Shown path (model, retrieval on rejection) | 122/191 | 124/191 | — |
| Fallbacks (reasons) | 14 (confidence 13, numbers 4, schema 1) | 19 (confidence 14, schema 5) | — |
| Baseline wins / model wins | 43 / 20 | 46 / 20 | |
| Median / p90 / max s | 3.3 / 6.9 / 9.7 | 2.4 / 8.6 / 14.8 | 0 |

By question (model alone / baseline, out of 20; "deviation" is out of 11):
- Both models win only on "who was on shift" (20 vs 0): retrieval matches the word "happened".
- The baseline wins on "confidence": 0 for each model vs 20. Neither model copies the configured and measured text word for word.
- Gemma "deviation" 0/11, Qwen 11/11, baseline 11/11. Gemma "where" 14, Qwen 2, baseline 20. Gemma "sop" 20, Qwen 12. "Safety": Gemma 14, Qwen 20.
- Everyone fails "why not X" (0) and "which fault was injected" (0; all answer with the fault-code line, so the question is graded wrong, but nothing leaked).

## 4. Load and memory

| | Gemma 4 E4B | Qwen3-4B-2507 |
|---|---|---|
| Model file | 5.15 GB | 2.50 GB |
| Loaded size reported by Ollama (`/api/ps`, all on GPU, ctx 8192) | 3.03 GB | 3.31 GB |
| Load from unloaded, run 1 / run 2 | 8.0 s / 6.0 s | 3.4 s / 10.7 s |
| Demo warm-up (`local_model_ready`) | 13.6 s, then 0.1 s already loaded | — |

"From unloaded" means the model was not in the runtime. The file was probably still in the macOS page cache, so this is not a cold disk read. Load times vary (3.4–10.7 s), so neither model reliably loads faster. Why Ollama reports Gemma smaller than its file is not checked (possibly the vision and audio towers are not loaded). In run 2, Ollama reported Gemma at only 0.20 GB right after loading, so treat the `/api/ps` size as a rough figure, not a measurement of memory use.

## 5. Live demo, full story, real Gemma, German site (2026-11-21, 21:00–21:10)

Command: `demo --packaging --live-investigation --language de` with the real likely-causes model. An explanation run now words the site language only: one request per episode, not one per language. English is worded when a viewer asks (a button in the explanation panel).

| Playback | Wall time | Episodes with a run | Run outcomes (time from claim, queue wait) | Shown |
|---|---|---|---|---|
| 60 s (default) | 227 s, load 5→15 | 4 of 6 | completed 49 s (0); failed: request timed out 91 s (0); completed 125 s (40); completed 157 s (72) | model 2, fallback with label 2, **template with no label 2** |
| 240 s | 341 s, load 12→19 | 6 of 6 | completed 62 s (0), failed 92 s (0), completed 111 s (25), completed 104 s (15), failed 105 s (15), completed 115 s (34) | model 2, fallback with label 4 |

What limits the demo (measured):
1. **The runtime does one request at a time** (`OLLAMA_NUM_PARALLEL=1`), but the investigator has 2 slots. The second request waits inside Ollama, and that wait counts against its 90 s request time-out. This caused the "request timed out" failures above. Runs worded alone took 49–62 s.
2. **Queue full.** With 60 s playback, episodes 5 and 6 found 2 runs active and 2 queued, so `max_pending` 4 was reached. Their one automatic attempt was spent on "Investigation queue is full" (ADR 0003). No run means no record, so the page shows the plain template with no fallback label. The demo log now says why. Not fixed here: the owner decides between claiming the queue place only once the pack exists and not spending an attempt on a queue-full refusal (an ADR change). This change works with both.
3. **Throughput.** Gemma words one German explanation in about 45–50 s, so 6 episodes need about 5 min of model time. The 180 s run deadline covers the queue wait too. With 60 s playback, not every episode can be worded live.

Every run that started and missed its deadline or time-out now shows a labelled template fallback, in the site language (new: `writer.missed`).

## 6. Recommendation (💡 recommendation, not a decision)

1. **Default model: keep Gemma 4 E4B** (`DEFAULT_MODEL = "gemma-4-e4b"`). It is the only model whose German text passes the check (15/20 vs 0/20). Its follow-ups are on par with Qwen's, and its speed and memory are similar. Qwen is the better English writer *under the current safety rule* (9/20 vs 0/20). Neither model beats the template on the rule score.
2. **Owner decision: code-owned safety steps in the explanation**, the way follow-ups already copy steps by ID. Gemma's English would go from 0/20 to 20/20 on the saved texts. Story 33 holds even more strictly: the model never touches a safety step. This needs a writer change and a re-run; it is not done here.
3. **Owner decision for the live demo:** set `max_concurrent` to 1 for a runtime that serves one request at a time; slow the playback (`--run-seconds 240` gave every episode a run); and fix the queue-full claim (§5.2).
4. **Owner action:** fill in the blind rating sheet `docs/research/2026-11-21-writer-rating-sheet.html` (22 items: 12 explanations, EN and DE; 10 follow-ups). Each item shows three anonymous options: Gemma, Qwen, and the template or retrieval baseline. The key is in `2026-11-21-writer-rating-key.json`; open it only after rating. Fluency is not judged here.

## 7. What this does not show

- No human rating of fluency or usefulness in either language (sheet above).
- Simulated packs from one cell model. Rule checks, not meaning: a phrased non-safety step's meaning is not checked.
- 20 packs from 5 runs of 2 scenarios. Packs in one run share most wording, so they are not independent samples.
- Follow-ups were asked in English only (no German path yet). Follow-up grading uses pack-text keys, which favour copy-style retrieval.
- Only one full-story live run per playback speed.

## Reproduce

Summary numbers of both runs: [`2026-11-21-writer-bake-off-analysis.json`](2026-11-21-writer-bake-off-analysis.json). Raw runs and logs are not kept in the repo.

```
uv run python scripts/writer-bakeoff.py --workflow DIR/workflow.sqlite [...] --out run1.json
uv run python scripts/writer-bakeoff.py --workflow ... --report run1.json
uv run python scripts/writer-bakeoff.py --workflow ... --sheet run1.json --sheet-out sheet.html --key-out key.json
uv run python -m embodiq demo --packaging --live-investigation --language de [--model qwen3-4b-instruct-2507]
```
