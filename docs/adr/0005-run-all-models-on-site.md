# Run all models on site, with no cloud model APIs

From the packaging-cell demo on, every model Embodiq uses (health baseline, likely causes, early warning, case matching and the language model that writes incident explanations) runs on local hardware; no model is called through a cloud API. The product owner decided on 2026-11-20 that Embodiq needs no internet for now, accepting smaller open-weight language models over hosted ones. The language model only phrases evidence that code has already assembled, and code checks its numbers and evidence references, which keeps a small model usable.

## Consequences

- Model files are downloaded once at setup. At runtime Embodiq opens no internet connections, and a test with the network blocked proves it.
- The current investigator's hosted OpenAI provider is removed, not kept as an option; the local writer takes over its read-only tools.
- Only openly licensed weights fit (for example Apache-2.0); licences with heavy-machinery or regional use limits are excluded.
- Training on fully simulated data may use an online GPU machine; the rule covers running Embodiq, not training on simulated data. The demo starts without fine-tuning.
- Speed on demo hardware is a known open question, deferred until after the demo.
