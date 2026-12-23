# Attribution

This repository is licensed under the MIT License (see `LICENSE`). Portions are
adapted from the upstream projects below; their notices apply to those portions.

## research

- Upstream: https://github.com/mattpocock/skills
- License: MIT (Copyright (c) 2026 Matt Pocock)
- Changes: rewritten for OpenCode with guardrails: sub-question framing, source bar,
  `[single-source]` flag, prompt-injection trust boundary, verify-before-write, and
  conflicts/gaps reporting. See `skills/research/SKILL.md`.

## deep-research

- Upstream: https://github.com/199-biotechnologies/claude-deep-research-skill
- Version: 2.3.1 (2026-03-19)
- License: MIT (as declared in the upstream README; no LICENSE file was present upstream
  when this version was vendored)
- Files adapted: `reference/`, `schemas/`, `scripts/`, `templates/` under
  `skills/deep-research/`.
- Changes: OpenCode tool map (built-in search, MCP scraping, subagents), portable paths,
  Windows-safe script patches, JSON-file ledger inputs, HTML builder, and trust-boundary
  rules. See `skills/deep-research/ATTRIBUTION.md`.

## github-research

- Original work in this repository. No upstream project.
