# Research Agent Flow Guide

Use this document when you want to explain the project to teammates, reviewers, or an audience. It shows how data moves through the system from question to cited report.

## Quick Demo Path

1. Install dependencies and copy `.env.example` to `.env`.
2. Start the UI: `python ui.py`
3. Open `http://127.0.0.1:8765`
4. Enter a research question and click **Run Research**
5. Watch the run monitor, then expand **Sources**, **Failed Pages**, or **Knowledge Facts** only when you need detail
6. Read the final answer and open saved files in `outputs/`

## End-to-End Flow

```mermaid
flowchart TD
    A[User question] --> A2[Orchestrator estimates difficulty]
    A2 --> B[Planner LLM]
    B --> C[3, 5, or 7 sub-questions]
    C --> D[Search tool]
    D --> E{Cache hit?}
    E -->|yes| F[Cached search results]
    E -->|no| G[Brave or DuckDuckGo]
    G --> H[Save search cache]
    F --> I[Unique URLs to scrape]
    H --> I
    I --> J{Scrape cache hit?}
    J -->|yes| K[Cached page text]
    J -->|no| L[Parallel HTTP scrape]
    L --> M[Save scrape cache]
    K --> N[Knowledge base builder]
    M --> N
    N --> O[Source scoring + fact extraction]
    O --> P{LLM cache hit?}
    P -->|yes| P2[Cached evaluator response]
    P -->|no| P3[Evaluator LLM]
    P3 --> P4[Save LLM cache]
    P2 --> T{Coverage decision}
    P4 --> T
    T -->|missing coverage| D
    T -->|enough evidence| Q[Writer LLM with LLM cache]
    Q --> R[Markdown answer + citations]
    R --> S[outputs/*.md + debug JSON + log]
    S --> U[SQLite run history]
```

## Module Map

| File | Role |
|------|------|
| `main.py` | CLI entry point |
| `ui.py` | Starts the local web UI |
| `pythonbackend/web_server.py` | HTTP API + static UI |
| `pythonbackend/agent/orchestrator.py` | Main loop controller |
| `pythonbackend/agent/planner.py` | Turns one question into adaptive sub-questions |
| `pythonbackend/agent/tools.py` | Web search + scraping |
| `pythonbackend/agent/cache.py` | SQLite cache for search, scrape, LLM responses, and run history |
| `pythonbackend/agent/knowledge_base.py` | Scores sources and extracts facts |
| `pythonbackend/agent/evaluator.py` | Decides if more searching is needed |
| `pythonbackend/agent/writer.py` | Writes the final cited report |
| `pythonbackend/agent/llm.py` | OpenAI-compatible LLM calls |

## One Research Iteration

Each iteration does four concrete steps:

1. **Search** every new query from the planner or evaluator.
2. **Scrape** only URLs that have not been fetched yet in this run.
3. **Build** a structured knowledge base with source scores and extracted facts.
4. **Evaluate** whether important coverage is still missing.

The loop stops when:

- the evaluator says coverage is enough,
- no new queries are returned,
- or `MAX_ITERATIONS` is reached.

## Cache Behavior

The cache lives in `research_agent/cache/research_agent.sqlite3`.

It stores:

- search provider results by normalized query and result count.
- scrape outcomes and readable text by URL.
- LLM responses by model, base URL, prompt hash, temperature, and token setting.
- UI run history with output file links and answer previews.

Why it matters:

- repeat runs on similar topics are much faster,
- repeated planner/evaluator/writer prompts can avoid extra LLM calls,
- failed scrapes are not retried constantly within the TTL,
- search API usage drops during demos and development,
- previous UI runs remain visible after server restart

Configure in `.env`:

```env
CACHE_ENABLED=true
CACHE_TTL_HOURS=168
```

Clear cache from the API:

```bash
curl -X POST http://127.0.0.1:8765/api/cache/clear
```

## UI Panels

| Panel | What it shows |
|-------|----------------|
| Run Monitor | Live logs and elapsed time |
| Run History | Saved runs from SQLite |
| Sources | Scored sources table (collapsible) |
| Failed Pages | Scrape failures (collapsible) |
| Knowledge Facts | Extracted fact records (collapsible) |
| Answer | Final Markdown report |

Collapsible panels keep the page short during long runs. Expand only the evidence you want to inspect.

## Output Files

Every completed run writes three files to `outputs/`:

- `research_YYYYMMDD_HHMMSS.md` — final answer
- `research_YYYYMMDD_HHMMSS_debug.json` — full structured trace
- `research_YYYYMMDD_HHMMSS.log` — human-readable run log

The debug JSON is the best file for understanding flow after a demo. It includes:

- original question and sub-questions,
- all search batches,
- scraped pages,
- knowledge base,
- evaluator decisions,
- cache summary,
- final answer.

## Suggested Talking Points For A Presentation

1. **Planner**: decomposes a broad question into focused search angles.
2. **Tools**: gather real web evidence, not model memory alone.
3. **Cache**: makes iteration and demos cheaper.
4. **Knowledge base**: turns raw pages into scored sources and fact records.
5. **Evaluator**: adds a controlled loop instead of one-shot search.
6. **Writer**: synthesizes only from structured evidence and cites source IDs.

## CLI Equivalent

```bash
cd research_agent
python main.py "What are the best strategies for launching a creator marketplace in 2026?"
```

The CLI and UI use the same orchestrator, cache, and output format.
