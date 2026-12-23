# Attribution

This skill is adapted from:

- Repository: https://github.com/199-biotechnologies/claude-deep-research-skill
- Version: 2.3.1 (2026-03-19)
- Author: 199-biotechnologies
- License: MIT (as stated in the upstream README; the upstream repo had no LICENSE file at copy time)

Upstream files vendored here: `reference/`, `schemas/`, `scripts/`, `templates/`.

## Local changes for OpenCode on Windows (2026-12-23)

- Rewrote `SKILL.md` and the reference files for OpenCode: built-in `websearch` as the primary
  search tool, `crw` MCP for scraping/crawling/PDF parsing, task/subagent tool for parallel
  agents, PowerShell commands, and portable `<skill>` paths resolved from the installed skill folder.
- Removed `search-cli`, Exa MCP and Firecrawl-specific instructions (not installed here).
- Default output folder changed from `~/Documents/[Topic]_Research_[date]/` to
  `~/Documents/DeepResearch/<Topic>_Research_<YYYYMMDD>/`.
- Script patches:
  - UTF-8 stdout/stderr reconfiguration so emoji/check marks do not crash on Windows cp1252.
  - UTF-8 file reads/writes for JSONL and report files.
  - `--json` now accepts either a JSON string or a path to a `.json` file (PowerShell 5.1 strips
    quotes from inline JSON arguments).
  - `md_to_html.py`: keeps sections after `## Bibliography` (for example the Methodology Appendix)
    in the main content.
  - `research_engine.py`: output folder and wording updated.
- Added `scripts/build_html.py` (stdlib only) to fill the HTML template from `report.md`.
- Added a prompt-injection trust boundary, explicit deep-research-only trigger rules, and a
  JSON-file workflow for the ledger scripts.

If you update from upstream, re-apply these changes or regenerate the skill.
