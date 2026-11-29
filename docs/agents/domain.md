# Domain Docs

This repo uses one domain context, with all domain documentation under `docs/`.

## Before exploring, read these

- `docs/GLOSSARY.md`: the domain vocabulary.
- `docs/adr/`: decisions relevant to the area being explored.

These are the paths for this repo, including when a skill's examples place `GLOSSARY.md` at the repo root.

If the glossary or ADR directory does not exist, proceed silently. The `domain-modeling` skill creates them lazily when terms or decisions are resolved.

## File structure

```text
docs/
├── GLOSSARY.md
├── adr/
│   └── NNNN-decision-title.md
└── agents/
    ├── issue-tracker.md
    ├── triage-labels.md
    └── domain.md
```

## Use the glossary's vocabulary

When naming domain concepts in issues, proposals, hypotheses, or tests, use the terms defined in `docs/GLOSSARY.md`.

If a needed term is missing, check whether the project already uses another term. Capture real vocabulary gaps for `domain-modeling`.

## Flag ADR conflicts

If a proposal contradicts an existing ADR, identify the decision and explain why it should be reconsidered before overriding it.
