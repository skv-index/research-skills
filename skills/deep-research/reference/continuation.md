# Continuation Protocol (long reports)

## When to Use

Trigger continuation when the report is going to exceed ~18,000 words or when the active model's
output window cannot finish the remaining sections in one run.

## Strategy

1. Generate sections in order, writing each to `report.md` immediately.
2. Save a continuation state file in the run folder: `<folder>\continuation_state.json`.
3. Spawn a continuation subagent with OpenCode's task/subagent tool.
4. The continuation agent reads the state and the existing report, writes the next batch, and
   spawns the next agent only if needed.
5. The final agent runs the full validation loop and deletes the state file.

## Continuation State File

Location: `<folder>\continuation_state.json`

```json
{
  "version": "3.0.0",
  "report_id": "[unique_id]",
  "file_path": "[absolute path to report.md]",
  "mode": "[quick|standard|deep|ultradeep]",
  "progress": {
    "sections_completed": ["Executive Summary", "Introduction", "Finding 1"],
    "total_planned_sections": 12,
    "word_count_so_far": 6500,
    "continuation_count": 1
  },
  "artifacts": {
    "sources_path": "[folder]\\sources.jsonl",
    "evidence_path": "[folder]\\evidence.jsonl",
    "claims_path": "[folder]\\claims.jsonl",
    "run_manifest_path": "[folder]\\run_manifest.json"
  },
  "research_context": {
    "research_question": "[original question]",
    "key_themes": ["theme1", "theme2"],
    "main_findings_summary": [
      "Finding 1: [100-word summary]",
      "Finding 2: [100-word summary]"
    ],
    "narrative_arc": "middle"
  },
  "quality_metrics": {
    "avg_words_per_finding": 1500,
    "citation_density": 5.2,
    "prose_vs_bullets_ratio": "85% prose",
    "writing_style": "technical-precise-data-driven"
  },
  "next_sections": [
    {"id": 11, "type": "finding", "title": "Finding X", "target_words": 1500},
    {"id": 12, "type": "synthesis", "title": "Synthesis", "target_words": 1000}
  ]
}
```

## Spawning the Continuation Agent

Use the task/subagent tool with a general-purpose agent:

```
CONTINUATION TASK: Continue an existing deep-research report.

1. Read the continuation state: <folder>\continuation_state.json
2. Read the existing report: [file_path from state]
3. Read the LAST 3 completed sections for flow and style
4. Load the research context: themes, narrative arc, writing style
5. Load the source registry from state.artifacts.sources_path - keep stable source_ids and
   the display-number map (citation_manager.py assign-display-numbers --dir "<folder>")
6. Maintain the quality metrics (words per section, citation density, prose ratio >= 80%)

YOUR TASK:
Write the next sections listed in state.next_sections, appending to [file_path] with Edit.
Keep each write under ~2,000 words and keep the total under 18,000 words for this run.

QUALITY GATES:
- Words per section within +/-20% of avg_words_per_finding
- Citation density within +/-0.5 per 1K words
- Prose ratio >= 80%
- Every [N] citation has a matching Bibliography entry

AFTER WRITING:
- More sections remain: update the state file and spawn the next continuation agent
- Final sections: complete the Bibliography and Methodology, run validate_report.py and
  verify_citations.py (max 3 fix cycles), delete continuation_state.json, report done
```

## Continuation Agent Checklist

Before writing:
- [ ] Loaded the state file (question, themes, narrative arc, style)
- [ ] Read the last 3 completed sections
- [ ] Loaded the source registry and display numbers
- [ ] Know the next sections and their target sizes

After writing:
- [ ] Each section meets its word target (+/-20%)
- [ ] Prose ratio and citation density match the earlier sections
- [ ] Every new citation exists in the Bibliography
- [ ] State file updated (or cleaned up on the final run)

## User Communication

After spawning a continuation:
```
Report: part 1 complete (N sections, X words). Continuing with a subagent...
Next: [section list] - Progress: [X%]
```
