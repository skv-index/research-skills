# Deep Research Methodology: 8-Phase Pipeline

Adapted for OpenCode on Windows from 199-biotechnologies/claude-deep-research-skill (MIT).
Tool map used throughout: `websearch` (search), `crw_scrape` / `webfetch` (page read),
`crw_map` + `crw_crawl` + `crw_check_crawl_status` (docs sites), `crw_parse_file` (PDF),
task/subagent tool (parallel agents), PowerShell shell, `python` (3.12, stdlib only).

---

## Phase 1: SCOPE - Research Framing

**Objective:** Define research boundaries and success criteria.

1. Decompose the question into core components.
2. Identify stakeholder perspectives.
3. Define scope boundaries (what is in / out).
4. Establish success criteria.
5. List key assumptions to validate.

**Output:** Structured scope (question restated, in/out of scope, success criteria, assumptions).

---

## Phase 2: PLAN - Strategy Formulation

**Objective:** Create a research roadmap.

1. Split the topic into 3-5 research sub-questions.
2. Identify primary and secondary sources for each.
3. Map knowledge dependencies (what must be understood first).
4. Create search queries with 2-3 keyword variants per sub-question.
5. Plan triangulation and define quality gates.

**Output:** Research plan with prioritized investigation paths.

---

## Phase 3: RETRIEVE - Parallel Information Gathering

**Objective:** Collect information from many independent sources, persisting evidence as you go.

### Step 0: Current date
Run `Get-Date -Format yyyy-MM-dd` before any search. Use the returned year for every
date-filtered query and recency claim. Do NOT assume a year from training data.

### Step 1: Decompose into search angles
Decompose the question into 5-10 independent angles:
1. Core topic (definition, state of the art)
2. Technical details / implementation (keyword search)
3. Recent developments (last 12-18 months)
4. Academic sources (papers, formal analysis)
5. Alternative perspectives (competitors, criticism)
6. Statistics and benchmarks (quantitative evidence)
7. Industry / market context
8. Limitations, risks, failure modes

### Step 2: Run searches in parallel
Use the built-in `websearch` tool. Fire all queries for an angle batch in a single assistant
turn (multiple tool calls), not one after another.
- Use `crw_search` only if it works (needs cloud mode or a configured search backend).
- Prefer primary sources (official docs, specs, source code, original papers).
- Track information gaps and follow promising tangents with targeted searches.

### Step 3: Spawn parallel deep-dive subagents
Use OpenCode's task/subagent tool (general-purpose, background if available) for 2-5 agents:
- Academic paper analysis (PDFs, detailed extraction)
- Documentation deep dives (technical specs, API docs)
- Repository analysis (code examples, implementations)
- Specialized domain research (multi-step investigation)

Each subagent must return structured evidence objects, not free text:
```json
{"claim": "specific claim text", "evidence_quote": "exact quote from source", "source_url": "https://...", "source_title": "...", "source_date": "YYYY-MM-DD or unknown", "confidence": 0.85}
```
Give each subagent ONE slice of the question and today's date. Never hand over the whole question.

### Step 4: Read sources properly
- One page: `crw_scrape(url, formats=["markdown"], maxLength=0)`; add `renderJs: true` if empty.
- Docs site: `crw_map(url)` -> choose relevant URLs -> `crw_scrape` each, or `crw_crawl` +
  `crw_check_crawl_status` for a bounded set of pages.
- PDF: base64 the file and call `crw_parse_file` (`formats=["markdown"]`, `maxLength=0`).
- Fallback for any page: `webfetch`.
- Never rely on search snippets alone for a major claim.

### Step 5: Persist evidence (v3.0)
After each retrieval batch, persist sources and quotes immediately. Write payloads to temp JSON
files (PowerShell strips quotes from inline JSON). Run from the run folder:
```powershell
python "<skill>\scripts\citation_manager.py" register-source --json "<tmp>\source.json" --dir "<folder>"
python "<skill>\scripts\evidence_store.py" add --json "<tmp>\evidence.json" --dir "<folder>"
```
Evidence must live in `evidence.jsonl`, not only in model context, so synthesis and claim-support
verification can use the full trail after compaction.

### First Finish Search (FFS) thresholds
Proceed to Phase 4 when the FIRST threshold is reached:

| Mode | Source threshold | Time cap |
|------|------------------|----------|
| quick | 10+ sources, avg credibility > 60/100 | 2 min |
| standard | 15+ sources, avg credibility > 60/100 | 5 min |
| deep | 25+ sources, avg credibility > 70/100 | 10 min |
| ultradeep | 30+ sources, avg credibility > 75/100 | 15 min |

Keep any remaining searches running in the background; extra sources can be used in Phase 5.

### Quality standards
- Source diversity: at least 3 source types (academic, industry, news, technical docs, government).
- Temporal diversity: recent 12-18 months plus foundational older sources.
- Perspective diversity: proponents + critics + neutral analysis.
- Credibility: score each source 0-100 (`scripts\source_evaluator.py` shows the model); flag
  sources under 40 for extra verification, prefer sources above 80 for core claims.

**Output:** Source registry + evidence store + coverage map of what each source supports.

---

## Phase 4: TRIANGULATE - Cross-Reference Verification

1. Identify claims requiring verification.
2. Cross-reference facts across 3+ independent sources.
3. Flag contradictions and uncertainties.
4. Assess source credibility and potential bias.
5. Note consensus vs debate areas.
6. Record verification status per claim (supported / single-source / contradicted / unverified).

Core claims need 3+ independent sources. Anything found in only one source is flagged
single-source. Note the recency of each key piece of evidence.

**Output:** Verified fact base with confidence levels.

---

## Phase 4.5: OUTLINE REFINEMENT (standard/deep/ultradeep only)

Compare the Phase 1 scope with what evidence actually showed.
Adapt the outline when evidence contradicts assumptions, reveals a more important angle, or
leaves a planned section unsupported. Record what changed and why in the Methodology Appendix.
No more than half the outline should change; if more is needed the scope was mis-set.
If a critical gap appears, launch 2-3 targeted searches (time-box 2-5 min) before synthesis.

---

## Phase 5: SYNTHESIZE - Deep Analysis

1. Identify patterns across sources.
2. Map relationships between concepts.
3. Generate insights beyond what any single source says (label them as inference).
4. Build argument structures and an evidence hierarchy.
5. Note second-order implications.

**Output:** Synthesized understanding with insight generation.

---

## Phase 6: CRITIQUE - Quality Assurance (deep/ultradeep)

1. Logical consistency.
2. Citation completeness.
3. Gaps or weak evidence.
4. Balance and objectivity.
5. Claims checked against sources.
6. Alternative interpretations.

Red-team questions: What is missing? What could be wrong? What alternative explanations exist?
What biases are present? What counterfactuals matter?

Persona critique (deep/ultradeep): simulate 2-3 critics relevant to the topic, e.g.
"Skeptical Practitioner", "Adversarial Reviewer", "Implementation Engineer".

Critical gap loop-back: if critique finds a critical knowledge gap, return to Phase 3 with
targeted delta queries (time-box 3-5 min) before Phase 7.

**Output:** Critique notes with concrete fixes.

---

## Phase 7: REFINE - Iterative Improvement

1. Research the identified gaps.
2. Strengthen weak arguments.
3. Add missing perspectives.
4. Resolve contradictions (or report them honestly).
5. Improve clarity and precision.
6. Re-verify revised content.

**Output:** Strengthened report content with deficiencies addressed.

---

## Phase 8: PACKAGE - Report Generation

Follow `reference/report-assembly.md` and `templates/report_template.md`:
1. Build the report progressively, section by section, writing to `report.md`.
2. Executive summary (200-400 words), Introduction, Main Analysis (4-8 findings),
   Synthesis & Insights, Limitations & Caveats, Recommendations, Bibliography, Methodology Appendix.
3. Complete bibliography from the source registry (`export-bibliography`) - no placeholders.
4. Run the validation loop in `reference/quality-gates.md` before delivery.

**Output:** `report.md` plus ledgers in the run folder; optional HTML from `reference/html-generation.md`.

---

## Advanced Features

- **Graph-of-thoughts**: explore alternative framings in parallel branches, then converge.
- **Parallel agent deployment**: use subagents for parallel retrieval, independent verification
  paths, competing hypothesis evaluation, and domain analysis.
- **Adaptive depth**: adjust effort to information complexity, source availability and mode.
- **Citation intelligence**: track provenance of every claim, link to original sources, score
  credibility, handle conflicting sources, generate complete bibliographies.
