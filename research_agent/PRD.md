# Product Requirements Document: Local Deep Research Agent

## 1. Product Summary

The Local Deep Research Agent is a lightweight research assistant that runs on a user's local machine. It accepts a research question, estimates its complexity, decomposes it into adaptive sub-questions, searches the web, scrapes source pages, scores source quality, stores source-backed facts in a structured knowledge base, evaluates whether important information is missing, loops when needed, and produces a cited Markdown research report.

The product is intentionally local-first and simple. It is not a hosted SaaS, not a multi-agent framework, not a vector database system, and not a full autonomous research platform. The purpose is to create a working end-to-end research prototype that exposes real failure points early: LLM limits, search failures, scraping failures, weak sources, missing evidence, and citation quality.

## 2. Goals

- Let a user run deep-ish research from a browser or command line.
- Support OpenAI-compatible LLM providers, including Groq, OpenAI, Ollama, and LM Studio.
- Keep the agent understandable by separating planner, tools, evaluator, knowledge base, writer, and orchestrator.
- Produce Markdown reports with source citations.
- Save debug artifacts so failures can be inspected.
- Provide a local animated UI for testing runs, logs, errors, and outputs.
- Let the browser UI control max iterations and role-specific models per run.
- Let the browser UI request cancellation of active runs.
- Cache repeated search, scrape, and LLM work in local SQLite.
- Show saved run history in the browser UI.
- Add reliability features without overbuilding: timeouts, retries, fallback search, scraper error handling, and logs.

## 3. Non-Goals

- No hosted deployment.
- No authentication or users.
- No hosted database. The only database is local SQLite for cache and run history.
- No vector store.
- No browser automation.
- No queue system.
- No scheduler or background recurring jobs.
- No complex multi-agent framework.
- No advanced citation engine with quote-level evidence.
- No advanced source ranking model. Current source quality scoring is deterministic and heuristic.

## 4. Target Users

- Builders learning how deep research agents work.
- Solo developers testing research-agent architecture locally.
- Product researchers who want source-linked draft reports.
- AI engineers who want a simple baseline before adding advanced memory, ranking, or evaluation.

## 5. Current Project Structure

```text
research_agent/
  main.py
  ui.py
  pythonbackend/
    main.py
    web_server.py
    web/
      index.html
      styles.css
      app.js
    agent/
      planner.py
      tools.py
      evaluator.py
      cache.py
      knowledge_base.py
      writer.py
      orchestrator.py
      config.py
      llm.py
      models.py
      logging_utils.py
      utils.py
  outputs/
  requirements.txt
  .env.example
  .gitignore
  README.md
  PRD.md
```

## 6. Core Components

### 6.1 Planner

File: `pythonbackend/agent/planner.py`

The orchestrator estimates question complexity, then the planner makes one LLM call to generate the requested number of focused sub-questions. Simple questions usually use 3 sub-questions. More complex questions use 5 or up to 7 sub-questions. The planner expects JSON but includes parsing fallback behavior for bullet-style outputs. If fewer usable questions are returned, it fills gaps with deterministic fallback questions.

### 6.2 Tools

File: `pythonbackend/agent/tools.py`

The tools layer contains:

- `web_search()`: tries configured search providers.
- `scrape_page()`: fetches and parses pages using `requests` and `BeautifulSoup`.
- `local_docs()`: placeholder for future local document ingestion.

Search supports:

- Brave Search if `BRAVE_API_KEY` exists.
- DuckDuckGo via `ddgs`.
- DuckDuckGo HTML fallback.

Scraping supports:

- request timeouts.
- browser-like User-Agent.
- non-HTML detection.
- HTTP 429 rate-limit detection.
- 403 and other HTTP error recording.
- parser failure handling.
- readable text extraction from headings, paragraphs, article, and main content.

### 6.3 Knowledge Base

File: `pythonbackend/agent/knowledge_base.py`

The knowledge base is in-memory and saved to debug JSON. It stores:

- `KnowledgeSource`: source ID, title, URL, domain, search query, snippet, scrape status, source score, quality label, quality reasons, and error.
- `KnowledgeFact`: fact ID, source ID, and extracted text.

The writer receives this structured knowledge base instead of raw scraped pages. This helps prevent unsupported writing and enables source-level citation.

### 6.4 Evaluator

File: `pythonbackend/agent/evaluator.py`

After each search round, the evaluator asks the LLM whether anything important is missing. It returns:

```json
{
  "needs_more_research": true,
  "reason": "What is missing",
  "queries": ["follow-up query"]
}
```

The orchestrator loops until:

- the evaluator says coverage is sufficient,
- the evaluator returns no new queries,
- search fails completely,
- or `MAX_ITERATIONS` is reached.

### 6.5 Writer

File: `pythonbackend/agent/writer.py`

The writer makes one LLM call to produce a Markdown report. It is instructed to use only the structured knowledge base, cite source IDs like `[S1]`, and include a Sources section. If the model forgets a Sources section, the code appends one using cited source IDs.

### 6.6 Orchestrator

File: `pythonbackend/agent/orchestrator.py`

The orchestrator is the brain. It controls the full loop:

1. Load settings.
2. Configure run logging.
3. Generate 3 sub-questions.
4. Search each query.
5. Scrape result pages.
6. Build the knowledge base.
7. Evaluate missing coverage.
8. Repeat with follow-up queries if needed.
9. Write final answer.
10. Save Markdown, debug JSON, and run log.

### 6.7 UI

Files:

- `ui.py`
- `pythonbackend/web_server.py`
- `pythonbackend/web/index.html`
- `pythonbackend/web/styles.css`
- `pythonbackend/web/app.js`

The UI is a local web app at `http://127.0.0.1:8765`. It provides:

- animated research interface.
- research question input.
- live status polling.
- run logs.
- stage indicators.
- final answer preview.
- output links for Markdown, debug JSON, and run log.
- configuration status pills for LLM/search/iteration settings.

## 7. Configuration

Configuration lives in `.env`. Secrets must never be committed.

Important settings:

```env
GROQ_API_KEY=
OPENAI_API_KEY=
OPENAI_BASE_URL=
OPENAI_MODEL=
PLANNER_MODEL=
EVALUATOR_MODEL=
WRITER_MODEL=
BRAVE_API_KEY=
SEARCH_PROVIDER=auto
MAX_ITERATIONS=2
REQUEST_TIMEOUT=30
MAX_CHARS_PER_PAGE=4000
LLM_MAX_RETRIES=3
RETRY_BACKOFF_SECONDS=2
LOG_LEVEL=INFO
```

Current recommended local test setup uses Groq:

```env
OPENAI_BASE_URL=https://api.groq.com/openai/v1
OPENAI_MODEL=llama-3.3-70b-versatile
PLANNER_MODEL=llama-3.1-8b-instant
EVALUATOR_MODEL=llama-3.1-8b-instant
WRITER_MODEL=llama-3.3-70b-versatile
MAX_ITERATIONS=2
```

The planner and evaluator use the smaller model because they need short structured outputs. The writer uses the stronger model because it performs the final synthesis. `MAX_ITERATIONS=2` is recommended for the current Groq key because deeper loops can hit rate limits.

## 8. User Flows

### 8.1 CLI Flow

Command:

```bash
python main.py "What are the best strategies for launching a creator marketplace in 2026?"
```

Expected behavior:

- Prints the final answer in terminal.
- Saves Markdown report.
- Saves debug JSON.
- Saves run log.

### 8.2 UI Flow

Command:

```bash
python ui.py
```

Browser:

```text
http://127.0.0.1:8765
```

Expected behavior:

- User enters a question.
- User clicks Run Research.
- UI displays live logs and stage progress.
- UI shows errors if config/search/LLM fails.
- UI renders final answer and output file links on success.

## 9. Outputs

Each successful run writes files to `outputs/`:

- `research_YYYYMMDD_HHMMSS.md`
- `research_YYYYMMDD_HHMMSS_debug.json`
- `research_YYYYMMDD_HHMMSS.log`

Debug JSON includes:

- original question.
- sub-questions.
- search results.
- scraped page results.
- knowledge base.
- evaluator results.
- iteration count.
- final answer.
- log path.

## 10. Reliability Requirements

- LLM calls must retry transient failures.
- LLM rate limits must be logged clearly.
- Search must try fallback providers when possible.
- Scraper failures must not crash the run.
- Failed URLs must be represented in debug output.
- Runs must include timestamps and log files.
- UI must show failure messages instead of spinning forever.
- If evaluator fails due to LLM/rate limits, the orchestrator should continue to writer with current evidence.
- Writer prompt must forbid unsupported claims and require source citations.

## 11. Current Known Limitations

- Search quality depends on DuckDuckGo or Brave availability.
- Some pages block scraping with 403 or 429.
- Fact extraction is deterministic text splitting, not semantic claim extraction.
- Citations are source-level, not quote-level.
- Groq rate limits can constrain evaluator/writer context size.
- The UI server stores active run state in memory only.
- Restarting the UI clears active run status, but saved outputs and run history remain.
- Source quality ranking is heuristic. It is useful for visibility and ordering, but it does not prove a source is true.

## 12. Acceptance Criteria

The product is working when:

- User can open `http://127.0.0.1:8765`.
- UI status shows LLM configured when `.env` contains a valid provider key.
- User can submit a research question.
- User can choose max iterations for a UI run.
- User can override planner/evaluator/writer models for a UI run.
- User can request cancellation while a run is active.
- Planner generates adaptive sub-questions: 3 for simple questions, 5 or more for difficult questions.
- Search runs for each sub-question.
- Scraper handles successes and failures without crashing.
- Search, scrape, and LLM responses can be served from SQLite cache on repeat runs.
- Knowledge base stores source-backed facts.
- UI displays scored sources, extracted facts, and failed pages.
- UI displays persistent run history.
- Evaluator loop runs and can generate follow-up queries.
- Loop stops at `MAX_ITERATIONS`.
- Writer produces a Markdown report with citations.
- UI displays final answer.
- Output Markdown, debug JSON, and log files are saved.

## 13. Phase Roadmap

### Phase 1: Linear Prototype

Question -> planner -> search -> scrape -> writer -> Markdown output.

### Phase 2: Evaluator Loop

Add missing-coverage evaluator and follow-up query loop.

### Phase 3: Structured Knowledge Base

Stop sending raw scraped text directly to writer. Store sources and facts with IDs.

### Phase 4: Reliability And UI

Add timeouts, retries, fallback search, scraper error handling, run logs, and animated local UI.

### Phase 5: Better Evidence Quality

Current first-slice improvements:

- source quality scoring.
- source ordering before fact extraction.
- source quality table in the UI.
- failed pages panel in the UI.

### Phase 6: Better UI Controls

Current first-slice improvements:

- cancel run button.
- max-iterations input.
- planner/evaluator/writer model inputs.
- knowledge-base facts viewer.

### Phase 7: SQLite Cache, Run History, And Adaptive Depth

Current first-slice improvements:

- SQLite cache at `cache/research_agent.sqlite3`.
- cached search results by normalized query and result count.
- cached scraped page text by normalized URL.
- cached LLM responses by model, base URL, prompt hash, temperature, and token setting.
- default cache refresh after 7 days.
- persistent UI run history with output file links and answer previews.
- adaptive sub-question count: 3 for simple questions, 5 for medium questions, up to 7 for difficult questions.
- longer writer instruction and larger writer token budget for difficult questions.

Future UI improvements:

- searchable run history.
- source/fact filtering.
- configurable result counts.
- stronger cancellation for long in-flight provider calls.

Future evidence and product improvements:

- LLM-assisted fact extraction.
- quote-level citations.
- source deduplication.
- configurable max pages per run.
- local document ingestion.
- better report templates.
- run cancellation in UI.
- export to PDF or DOCX.

## 14. Success Metrics

- A complete report can be generated in under 2 minutes for normal queries.
- At least 6 sources are collected for broad research questions.
- Final answer includes source citations.
- Debug JSON contains enough information to diagnose failures.
- UI shows progress and errors clearly.
- The agent can recover from individual scrape failures.

## 15. Security And Privacy

- API keys belong only in `.env`.
- `.env` is ignored by `.gitignore`.
- Outputs are stored locally.
- No user authentication exists.
- No data is sent anywhere except configured LLM/search providers and requested source URLs.
- The user should rotate any key accidentally shared publicly.
