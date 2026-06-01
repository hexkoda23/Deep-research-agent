# Next Phase Roadmap: Improving The Research Agent

This document turns the improvement ideas into a practical build order. The goal is to improve quality without breaking the working Phase 4 system.

## Current Strengths

The current system already has a strong foundation:

- Simple and understandable architecture.
- Works locally.
- Has a real browser UI.
- Supports OpenAI-compatible providers.
- Uses live search.
- Handles scraper errors.
- Saves debug artifacts.
- Has an evaluator loop.
- Has structured source/fact memory.
- Produces cited Markdown reports.
- Uses separate models for planner, evaluator, and writer.
- Scores sources with simple quality heuristics.
- Shows source scores and failed pages in the browser UI.
- Allows per-run max-iteration and model choices in the browser UI.
- Supports cooperative run cancellation from the browser UI.
- Uses SQLite for search, scrape, LLM response caching, and UI run history.
- Uses adaptive planning depth: 3 sub-questions for simple prompts, 5-7 for harder prompts.

## Recommended Build Order

Do not build everything at once. The safest order is:

1. Source quality scoring.
2. Better UI inspection controls.
3. Better rate-limit and prompt-size handling.
4. Better fact extraction.
5. Better citations.
6. Persistence with SQLite.
7. Local document ingestion.
8. More export formats.

This order improves reliability and visibility before adding more complex intelligence.

## Phase 5: Better Source Quality

Status: first slice implemented.

### Goal

Prefer better sources before they reach the writer.

### What To Add

Add source scoring so the agent prefers:

- primary sources.
- reputable publications.
- recent sources.
- non-spam pages.
- pages with enough readable text.

### Simple Scoring Rules

Each source can receive a score from 0 to 100.

Suggested factors:

```text
+25 if the page scraped successfully
+20 if readable text is longer than 1,000 characters
+15 if the source looks recent
+15 if the domain is reputable
+10 if the URL/title matches the query well
-20 if scrape failed
-20 if page text is too short
-30 if domain or title looks spammy
```

### Why This Comes First

Better source quality improves every later step:

- better facts.
- better evaluator decisions.
- better final writing.
- better citations.

### Files Likely To Change

- `pythonbackend/agent/models.py`
- `pythonbackend/agent/knowledge_base.py`
- `pythonbackend/agent/tools.py`
- `pythonbackend/agent/orchestrator.py`
- UI files if showing scores.

### What Was Built

- `KnowledgeSource` now stores `domain`, `score`, `quality_label`, and `quality_reasons`.
- The knowledge base deduplicates sources, scores each source, sorts stronger sources first, and then extracts facts.
- The score rewards successful scraping, readable text, recent signals, reputable domains, primary/resource-style pages, and query match.
- The score penalizes failed scraping, very short text, spam-like signals, and suspiciously long URLs.
- The UI now shows a source quality table and a separate failed-pages panel after each completed run.

## Phase 6: Better UI Controls

Status: first slice implemented.

### Goal

Make it easier to inspect what the agent is doing.

### What To Add

- Cancel run button. Done.
- Choose max iterations in UI. Done.
- Choose planner/evaluator/writer models in UI. Done.
- Show source table. Done in the first Phase 5 slice.
- Show knowledge base facts. Done.
- Show failed pages separately. Done in the first Phase 5 slice.

### Why This Comes Before Advanced Extraction

Before making the agent more complex, the UI should help you see:

- which sources were used.
- which pages failed.
- which facts were extracted.
- why an answer was written the way it was.

### Files Likely To Change

- `pythonbackend/web_server.py`
- `pythonbackend/web/index.html`
- `pythonbackend/web/styles.css`
- `pythonbackend/web/app.js`
- `pythonbackend/agent/orchestrator.py`

## Phase 7: SQLite Cache, Run History, And Adaptive Depth

Status: first slice implemented.

### Goal

Avoid repeating expensive work and make research depth match question difficulty.

### What Was Built

- SQLite database at `cache/research_agent.sqlite3`.
- Search cache by normalized query and result count.
- Scrape cache by normalized URL.
- LLM response cache by model, base URL, prompt hash, temperature, and token setting.
- UI run history with output links and answer previews.
- Cache expiry defaults to 7 days.
- Simple questions plan 3 sub-questions.
- Medium questions plan 5 sub-questions.
- Difficult questions can plan up to 7 sub-questions.
- Difficult questions get a stronger writer prompt and larger writer token budget.

## Phase 8: Better Rate-Limit Handling

### Goal

Prevent runs from failing or slowing down when the LLM provider limits requests or tokens.

### What To Add

- Read provider rate-limit headers.
- Wait until reset time when possible.
- Shrink prompts automatically when a request is too large.
- Switch to a smaller model when rate-limited.
- Reduce evaluator/writer fact count dynamically.

### Current Problem

The smaller evaluator model can still hit token-per-minute limits when the knowledge base is large. The current system catches that and moves to the writer, but the better solution is to shrink the evaluator prompt before retrying.

### Suggested Behavior

```text
Try evaluator with 50 facts.
If too large, retry with 30 facts.
If still too large, retry with 15 facts.
If still too large, skip evaluator and write with current evidence.
```

### Files Likely To Change

- `pythonbackend/agent/llm.py`
- `pythonbackend/agent/evaluator.py`
- `pythonbackend/agent/writer.py`
- `pythonbackend/agent/orchestrator.py`

## Phase 9: Better Fact Extraction

### Goal

Improve the quality of facts stored in the knowledge base.

### Current Method

The current system extracts facts using deterministic text splitting. This is simple and fast, but not perfect.

### Better Method

Use an LLM to extract claims from each good source.

Each extracted fact should include:

- claim text.
- exact quote.
- source ID.
- source URL.
- page title.
- paragraph or section.
- confidence score.

### Example Fact Shape

```json
{
  "id": "F12",
  "source_id": "S3",
  "claim": "Creator marketplaces need discovery, campaign management, and payment workflows.",
  "quote": "The platform streamlines influencer discovery, campaign management, and collaboration.",
  "section": "Key features",
  "confidence": 0.82
}
```

### Important Guardrails

- Reject vague facts.
- Reject duplicate facts.
- Reject facts with no supporting quote.
- Keep a max facts per source.
- Use a smaller model for extraction to control cost.

### Files Likely To Change

- `pythonbackend/agent/models.py`
- `pythonbackend/agent/knowledge_base.py`
- `pythonbackend/agent/llm.py`

## Phase 10: Better Citations

### Goal

Move from source-level citations to sentence-level or quote-level citations.

### Current Citation Style

Current output uses source IDs:

```text
Creator marketplaces need strong discovery tools [S1].
```

This is useful, but it only points to the source, not the exact supporting quote.

### Better Citation Style

Use fact IDs or quote-backed citations:

```text
Creator marketplaces need strong discovery tools [F12].
```

Or:

```text
Creator marketplaces need strong discovery tools [S1:Q3].
```

### Citation Validation

Before final answer is saved:

1. Check every paragraph has citations.
2. Check every citation maps to a real fact/source.
3. Check the cited fact contains evidence for the claim.
4. Flag unsupported claims.

### Files Likely To Change

- `pythonbackend/agent/writer.py`
- `pythonbackend/agent/knowledge_base.py`
- new `pythonbackend/agent/citations.py`

## Phase 11: Better Persistence

### Goal

Save run history beyond in-memory UI state.

### Current System

The UI stores live run state in memory. Outputs are saved as files, but the UI does not have searchable run history.

### Better System

Add SQLite.

Store:

- runs.
- questions.
- statuses.
- sources.
- facts.
- final reports.
- logs.
- timestamps.

### Why SQLite

SQLite is local, simple, and does not require a server.

### Files Likely To Add

- `pythonbackend/agent/storage.py`
- `research_agent.db`

### UI Improvements From Persistence

- show previous runs.
- search past reports.
- reopen old debug records.
- compare runs.

## Phase 12: Local Documents

### Goal

Let the agent research local files, not only the web.

### Current State

`local_docs()` exists as a placeholder.

### What To Add

- Markdown ingestion.
- PDF ingestion.
- DOCX ingestion.
- local file search.
- local source IDs.

### Example Flow

```text
User selects local folder
  -> Agent reads supported files
  -> Extracts facts
  -> Adds them to knowledge base
  -> Writer can cite local documents
```

### Files Likely To Change

- `pythonbackend/agent/tools.py`
- `pythonbackend/agent/knowledge_base.py`
- UI files.

### Dependencies To Consider

- PDF: `pypdf` or similar.
- DOCX: `python-docx`.
- Markdown: standard text reading.

## Phase 13: Better Report Formats

### Goal

Export reports in more formats.

### Formats To Add

- HTML.
- PDF.
- DOCX.
- slide deck summary.

### Recommended Order

1. HTML export, because Markdown to HTML is easiest.
2. DOCX export, useful for business reports.
3. PDF export, useful for sharing.
4. Slide summary, useful for presentation.

### Files Likely To Add

- `pythonbackend/agent/exporters.py`

## Best Next Step

The best immediate next step is:

```text
Phase 8: better rate-limit and prompt-size handling
```

Reason:

Phase 5 and Phase 6 now improve quality, visibility, and run control. The next biggest practical pain point is provider limits, especially evaluator/writer prompt size when many facts are collected.

## What Not To Do Yet

Avoid jumping straight to:

- vector databases.
- complex multi-agent orchestration.
- hosted deployment.
- authentication.
- large document pipelines.

Those are useful later, but they will make debugging harder right now.

## Summary

The current system is strong enough to build on. The next improvements should focus first on source quality and visibility, then on better extraction and citations. That order gives the best quality improvement with the least risk.
