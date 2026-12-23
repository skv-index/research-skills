# Report Assembly: Progressive File Generation

## Length Targets by Mode

| Mode | Target Words | Description |
|------|--------------|-------------|
| Quick | 2,000-4,000 | Baseline quality threshold |
| Standard | 4,000-8,000 | Comprehensive analysis |
| Deep | 8,000-15,000 | Thorough investigation |
| UltraDeep | 15,000-20,000+ | Maximum rigor |

## Output Token Safeguard

Output limits depend on the active model (local models may be much smaller than cloud models).
Practical target: <= 20,000 words per report. Keep each write under about 2,000 words.
For longer reports use `reference/continuation.md`. If a model response cuts off, continue the
section in the next write and say so only in your progress notes, never in the report.

## Progressive Section Generation

Core strategy: generate and write ONE section at a time with the Write/Edit tools, so each
generation stays manageable and the report can be arbitrarily long.

### Phase 8.1: Setup
1. Pick the run folder (user-specified, project convention, or
   `~/Documents/DeepResearch/<Topic>_Research_<YYYYMMDD>/`).
2. Initialize the run (if not done in Phase 0):
   ```powershell
   python "<skill>\scripts\citation_manager.py" init-run --out-dir "<folder>" --query "<question>" --mode <mode>
   ```
   Creates `run_manifest.json`, `sources.jsonl`, `evidence.jsonl`, `claims.jsonl`.
3. Register sources during retrieval (see below). Before writing the report:
   ```powershell
   python "<skill>\scripts\citation_manager.py" assign-display-numbers --dir "<folder>"
   python "<skill>\scripts\citation_manager.py" export-bibliography --dir "<folder>"
   ```
   Stable source ids survive renumbering, compaction and continuation; display numbers `[1] [2]`
   are assigned once before drafting.

### Phase 8.2: Section sequence
Write `report.md` in this order, one write per step. Load `templates/report_template.md` once
at the start for the exact section names and structure.

1. **Front matter + Executive Summary** (200-400 words) - Write tool.
2. **Introduction** (400-800 words) - Research Question, Scope & Methodology, Key Assumptions.
3. **Finding 1..N** (600-2,000 words each) - append each finding.
   Each finding names concrete evidence, numbers, and `[N]` citations in the same sentence.
4. **Synthesis & Insights** - patterns, novel insights, implications (label inference).
5. **Limitations & Caveats** - Counterevidence Register, Known Gaps, Assumptions,
   Areas of Uncertainty, plus the Claims-Evidence Table.
6. **Recommendations** - immediate actions, next steps, further research needs.
7. **Bibliography** - every citation `[N]` from the body, complete, no placeholders/ranges.
   You can start from `export-bibliography --style markdown` output and complete the entries.
8. **Appendix: Methodology** - phases run, sources consulted, verification approach.
9. **Report Metadata** - mode, source count, word count, duration, date, validation status.

### Rules
- No single Write/Edit call should exceed ~2,000 words.
- Headings must match the template (`## Executive Summary`, `## Introduction`,
  `## Main Analysis`, `## Synthesis & Insights`, `## Limitations & Caveats`,
  `## Recommendations`, `## Bibliography`, `## Appendix: Methodology`). `validate_report.py`
  relies on these names.
- Every `[N]` used in the body must exist in the Bibliography, and every Bibliography entry must
  be cited at least once.

## File Organization

All files of one run live in the run folder with the same base name where relevant:
- `report.md` - primary source of truth
- `sources.jsonl`, `evidence.jsonl`, `claims.jsonl`, `run_manifest.json` - ledgers
- `report.html` - optional (see `reference/html-generation.md`)
- `report.pdf` - optional, only if WeasyPrint is installed
