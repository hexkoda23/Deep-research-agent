# Phase 7 Local Research Agent

This is a small Phase 7 prototype for a local deep research agent. It takes one research question, estimates how complex it is, asks an OpenAI-compatible LLM for 3 focused sub-questions for simple topics or 5-7 sub-questions for harder topics, searches once per sub-question, scrapes the top results, scores source quality, stores source-backed facts in a structured knowledge base, asks an evaluator LLM whether anything important is missing, loops with follow-up queries when needed, and asks the LLM to write a cited Markdown answer.

Phase 4 keeps the same simple agent, but makes the run more reliable and inspectable with timeouts, search fallback, scraper failure records, LLM retry handling, and per-run logs.

Phase 5 adds simple source quality scoring and UI evidence inspection. Sources are scored with readable-text length, scrape success, recency signals, query match, reputable domains, and spam signals. The browser UI shows scored sources and failed pages separately.

Phase 6 adds UI controls: cancellation, per-run model choices, max-iteration controls, and a facts viewer.

Phase 7 adds a proper SQLite cache and run history. Search results, scraped pages, and LLM responses are cached by key and refreshed after 7 days by default. The UI also shows saved run history.

## What It Does

- Accepts a research question from the command line.
- Uses one planner LLM call to generate adaptive sub-questions: usually 3 for simple questions, 5 for medium questions, and up to 7 for difficult questions.
- Runs one web search per sub-question.
- Collects the top 3 results per search.
- Scrapes the result pages using `requests` and `BeautifulSoup`.
- Builds a structured in-memory knowledge base with source records and fact records.
- Scores sources before extracting facts, then orders the knowledge base by quality.
- Tracks which source each extracted fact came from.
- After each search round, asks the evaluator: "Is there anything important missing?"
- If the evaluator says yes, searches up to 3 follow-up queries.
- Stops when coverage is sufficient, no new queries are returned, or `MAX_ITERATIONS` is reached.
- Caches search results, scraped pages, and LLM responses in local SQLite.
- Stores UI run history in the same local SQLite database.
- Scrapes unique URLs in parallel across workers.
- Ranks extracted facts and sends only the strongest sources/facts to the writer.
- Lets the UI override max iterations and planner/evaluator/writer models per run.
- Lets the UI request cancellation for an active run.
- Retries transient LLM failures and handles rate limits with backoff.
- Falls back between Brave and DuckDuckGo search when possible.
- Records scraper failures instead of crashing the run.
- Writes a per-run log file so you can inspect what happened.
- Uses one writer LLM call to synthesize a final Markdown answer from the knowledge base.
- Adds citations like `[S1]` and a Sources section with URLs.
- Prints the answer in the terminal.
- Saves the final answer and a debug JSON file in `outputs/`.

## What It Does Not Do Yet

- No reflection loop.
- No multi-agent orchestration.
- No vector database.
- No browser automation.
- No queues, scheduling, dashboard, auth, or deployment.
- No hosted database or vector store.
- No advanced citation engine beyond source IDs and a Sources section.
- No ML source-ranking model. Source scoring is a simple deterministic heuristic.

## Project Structure

```text
research_agent/
  main.py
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
  PRD.md
  DEFENSE_GUIDE.md
  FLOW.md
  CODEBASE.md
  requirements.txt
  .env.example
  README.md
```

The orchestrator is the brain. It calls the planner, tools, evaluator, knowledge base, and writer in order.

For a simple phase-by-phase explanation you can use to present or defend the project, read `DEFENSE_GUIDE.md`.

To explain the runtime flow to someone else quickly, read `FLOW.md`.

To share or onboard someone to the **code**, read `CODEBASE.md` (what to include in a zip/repo, reading order, entry points, API map).

## Documentation map

| File | Audience | Contents |
|------|----------|----------|
| `README.md` | Everyone | Install, configure, run |
| `FLOW.md` | Demo / presentation | Runtime flow, mermaid diagram, talking points |
| `CODEBASE.md` | Developers / reviewers | Code tour, architecture, API, what to share |
| `DEFENSE_GUIDE.md` | Technical Q&A | Phase-by-phase design defense |
| `PRD.md` | Product context | Requirements (optional) |

## Install

Use Python 3.11 or newer.

```bash
cd research_agent
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

On macOS or Linux, activate the environment with:

```bash
source .venv/bin/activate
```

## Configure

Copy the example environment file:

```bash
copy .env.example .env
```

On macOS or Linux:

```bash
cp .env.example .env
```

Edit `.env`:

```env
OPENAI_API_KEY=
OPENAI_BASE_URL=https://api.openai.com/v1
OPENAI_MODEL=gpt-4o-mini
PLANNER_MODEL=
EVALUATOR_MODEL=
WRITER_MODEL=
BRAVE_API_KEY=
SEARCH_PROVIDER=auto
MAX_ITERATIONS=5
REQUEST_TIMEOUT=15
MAX_CHARS_PER_PAGE=4000
LLM_MAX_RETRIES=3
RETRY_BACKOFF_SECONDS=2
LOG_LEVEL=INFO
CACHE_ENABLED=true
CACHE_TTL_HOURS=48
SCRAPE_WORKERS=4
```

### OpenAI

Set:

```env
OPENAI_API_KEY=your_openai_key
OPENAI_BASE_URL=https://api.openai.com/v1
OPENAI_MODEL=gpt-4o-mini
```

You can also split models by agent role:

```env
PLANNER_MODEL=llama-3.1-8b-instant
EVALUATOR_MODEL=llama-3.1-8b-instant
WRITER_MODEL=llama-3.3-70b-versatile
```

The planner and evaluator usually need short structured outputs, so a smaller model is enough. The writer keeps the stronger model for final synthesis and citations.

### Local OpenAI-Compatible Server

For a local server such as Ollama, LM Studio, or another OpenAI-compatible endpoint, set the base URL and model name for your server. Some local servers do not require a real API key; this prototype sends a placeholder key if `OPENAI_API_KEY` is blank and `OPENAI_BASE_URL` is not the default OpenAI URL.

Example:

```env
OPENAI_API_KEY=
OPENAI_BASE_URL=http://localhost:11434/v1
OPENAI_MODEL=llama3.1
PLANNER_MODEL=llama3.1
EVALUATOR_MODEL=llama3.1
WRITER_MODEL=llama3.1
```

### Search

Set:

```env
SEARCH_PROVIDER=auto
```

`auto` uses Brave Search if `BRAVE_API_KEY` is set. Otherwise it falls back to DuckDuckGo through the `ddgs` package.

If the first provider fails, the search tool tries the other provider when it is available. For example, Brave can fall back to DuckDuckGo if Brave is rate limited or unavailable.

Allowed values:

- `auto`
- `brave`
- `duckduckgo`

### Research Loop

`MAX_ITERATIONS` controls the maximum number of search/evaluation rounds. The default is 5.

```env
MAX_ITERATIONS=5
```

### Reliability Settings

```env
REQUEST_TIMEOUT=15
MAX_CHARS_PER_PAGE=4000
LLM_MAX_RETRIES=3
RETRY_BACKOFF_SECONDS=2
LOG_LEVEL=INFO
```

- `REQUEST_TIMEOUT`: timeout in seconds for LLM, search, and scraper requests.
- `MAX_CHARS_PER_PAGE`: maximum scraped text kept from each page.
- `LLM_MAX_RETRIES`: retry count for transient LLM failures.
- `RETRY_BACKOFF_SECONDS`: base backoff used between LLM retries.
- `LOG_LEVEL`: use `INFO` for normal runs or `DEBUG` for more detail.

### Cache And Performance

```env
CACHE_ENABLED=true
CACHE_TTL_HOURS=168
SCRAPE_WORKERS=4
```

- `CACHE_ENABLED`: store search, scrape, LLM response cache, and UI run history in local SQLite.
- `CACHE_TTL_HOURS`: how long cached search/scrape/LLM entries stay valid. The default is 168 hours, or 7 days. `0` means no expiry.
- `SCRAPE_WORKERS`: number of parallel scrape workers per search round.

The SQLite database is stored at:

```text
cache/research_agent.sqlite3
```

The cache stores:

- search results by normalized query and result count.
- scraped page text by normalized URL.
- LLM responses by model, base URL, prompt hash, temperature, and token setting.
- UI run history with output file links and answer previews.

Writer quality controls:

```env
MIN_SOURCE_SCORE=20
MAX_WRITER_SOURCES=12
MAX_WRITER_FACTS=60
MIN_SUBQUESTIONS=3
MEDIUM_SUBQUESTIONS=5
MAX_SUBQUESTIONS=7
WRITER_MAX_TOKENS=4096
```

- `MIN_SUBQUESTIONS`: planner depth for simple questions.
- `MEDIUM_SUBQUESTIONS`: planner depth for medium or multi-part questions.
- `MAX_SUBQUESTIONS`: planner depth for difficult questions.
- `WRITER_MAX_TOKENS`: maximum writer response budget for detailed reports.

## Run

From inside the `research_agent` folder:

```bash
python main.py "What are the best strategies for launching a creator marketplace in 2026?"
```

## Run The UI

From inside the `research_agent` folder:

```bash
python ui.py
```

Then open:

```text
http://127.0.0.1:8765
```

The UI lets you enter a research question, choose max iterations, choose planner/evaluator/writer models, start or cancel a run, watch logs, inspect collapsible evidence panels (sources, failed pages, facts), view run history, preview the final answer, and open saved Markdown/debug/log files.

The program will log each step:

- Planning research
- Generated sub-questions
- Searching each query
- Scraping each result URL
- Building the structured knowledge base
- Evaluating whether important coverage is missing
- Writing the final answer
- Saving output files

## Output Files

Each run creates three files in `outputs/`:

- `research_YYYYMMDD_HHMMSS.md`: the final Markdown answer
- `research_YYYYMMDD_HHMMSS_debug.json`: the question, sub-questions, search results, scraped pages, knowledge base, evaluator results, iteration count, and final answer
- `research_YYYYMMDD_HHMMSS.log`: a readable run log showing planning, search providers, scraper status, evaluator decisions, and saved files

## Knowledge Base Shape

The knowledge base is kept in memory during the run and saved in the debug JSON. It has two simple record types:

- `sources`: source ID, title, URL, domain, query that found it, search snippet, scrape status, source score, quality label, quality reasons, and scrape error if any.
- `facts`: fact ID, source ID, and extracted fact text.

The writer receives this structured knowledge base instead of raw scraped pages. It is instructed to cite source IDs such as `[S1]`, and the code appends a Sources section if the model forgets to include one.

## Known Limitations

- Search quality depends on Brave or DuckDuckGo availability.
- Some websites block scraping or return little readable HTML.
- Fallback search helps reliability, but it does not guarantee results if both providers fail.
- The writer can only use the search snippets and scraped page text it receives.
- Long pages are trimmed to 4,000 characters each.
- Facts are extracted with simple deterministic text splitting, not a perfect claim extraction model.
- Source scores are simple heuristics, not a guarantee that a source is correct.
- The planner fallback is simple if the LLM returns malformed output.
- The evaluator is intentionally simple and may ask for redundant or broad follow-up queries.
- Citations are source-level citations, not sentence-span or quote-level citations.
- Cancellation is cooperative. If a request is already inside a search, scrape, or LLM call, it stops at the next safe checkpoint.
- SQLite cache is local and simple. It is not a full job queue or production observability system.

## Suggested Next Improvements

- More robust scraping for difficult pages.
- LLM-assisted fact extraction from each source.
- Sentence-span or quote-level citations.
- A separate factual-support evaluator pass.
- Optional query rewriting.
- Configurable result counts and scrape limits.
- Searchable run history and report reopening from SQLite.
