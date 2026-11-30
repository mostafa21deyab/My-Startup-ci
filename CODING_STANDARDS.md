# Coding standards

The code-review skill reads this file. Tooling already enforces `ruff` (pyflakes) and `node --check`; the glossary guard enforces `docs/GLOSSARY.md` "Avoid" terms.

## Model review rules (owner, 2026-11-20)

These gate acceptance of any model work. Verbatim:

1. Never conflate configured confidence (the "confidence level" setting, e.g. 90%) with measured calibration/coverage. Report both, separately labelled: "configured: 90%" vs "measured on N held-out incidents: X% (CI if possible)".
2. No leakage: injected fault identity, truth files, scenario names, and any data from after the decision time must not reach model inputs (features, prompts, context windows, forecasts) or live investigation outputs. Add a test proving it (e.g. inputs built only from observations up to time t; truth unreadable while live).
3. Every learned model is scored against its spec'd simple baseline on the same runs (bands for TSPulse, straight line for Chronos, the specified simple rule/template for diagnosis and LLM). Real inference running is not evidence of quality; report the comparison, including where the baseline wins.
4. Modular interfaces: TSPulse, Chronos, diagnosis model, local LLM each behind a small interface so each can be swapped independently; no caller imports model-specific internals.
5. Honest reporting in notes/<N>.md and your reply: separate sections "Implemented + tested", "Measured (on simulation, with numbers)", "Simulated / unvalidated / incomplete". Never replace a non-working model with hardcoded results; if a model doesn't work, say so and fall back visibly (UI/scorecard says which path ran). Never claim real-factory performance from simulation.

## Reports and notes

Every report, handoff note and PR body has these 3 sections:

- **Implemented + tested**
- **Measured on simulation, with N** (the count of runs or incidents behind each number)
- **Simulated, unvalidated or incomplete**

## Models

- Put every model behind a small swappable interface. Callers use the interface only.
- No silent fallbacks. When a model is off or fails, the UI, the scorecard and the log each say which path ran.

## Judgement calls (smells found in the #43 review)

- **One shared checker.** Do not copy a check. Explanations and follow-up answers share `embodiq/answer_check.py`.
- **One worker loop.** Background layers subclass `embodiq/workers.Worker`. Do not write another loop wrapper.
- **No string-matched errors.** Raise and catch a typed error (such as `agent.QueueFull`). Do not branch on an error message's text.
- **Words at the source, per language.** Write new UI and server text in each language where it is made. Never translate by matching English text afterwards (as `language.py` still does, #106): reword the English and the German silently falls back.
