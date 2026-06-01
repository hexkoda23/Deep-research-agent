# Codebase Guide (For Sharing)

Give this file to anyone who receives the project. It explains **what to share**, **how to run it**, and **which files to read in what order** to understand the implementation.

## What To Share

Share the entire `research_agent/` folder **except** secrets and local artifacts:

| Include | Exclude |
|---------|---------|
| All `.py` files | `.env` (API keys) |
| `pythonbackend/web/*` | `.venv/` |
| `requirements.txt` | `cache/` |
| `.env.example` | `outputs/` (optional: include one sample run) |
| `README.md`, `FLOW.md`, `CODEBASE.md` | `__pycache__/`, `*.pyc` |
| `DEFENSE_GUIDE.md`, `PRD.md` (optional) | |

### Good ways to distribute

1. **GitHub repo** — push `research_agent/` as the repo root (or monorepo subfolder with a root README pointing here).
2. **Zip** — zip the folder after deleting `.venv`, `cache`, and `outputs`, or run:

   ```powershell
   cd research_agent
   Compress-Archive -Path * -DestinationPath ..\research_agent-share.zip -Force
   ```

   Remove `.env` from the zip if it was included by mistake.

3. **Live demo** — clone on your machine, run `python ui.py`, walk through `FLOW.md` while showing `outputs/*_debug.json` after a run.

### Optional: include one sample run

To help reviewers see real output without running APIs, copy one run into `sample_outputs/`:

```text
sample_outputs/
  research_example.md
  research_example_debug.json
  research_example.log
```

Do not commit API keys or private research content you do not want public.

---

## Reading Order (30–45 minute code tour)

Read in this order the first time you open the repo:

| Step | File | Why |
|------|------|-----|
| 1 | `main.py` | CLI entry: passes question to orchestrator |
| 2 | `ui.py` | UI entry: starts HTTP server |
| 3 | `pythonbackend/agent/orchestrator.py` | **Main loop**: plan → search → scrape → KB → evaluate → write |
| 4 | `pythonbackend/agent/models.py` | Data shapes: sources, facts, search batches |
| 5 | `pythonbackend/agent/planner.py` | LLM → adaptive sub-questions |
| 6 | `pythonbackend/agent/tools.py` | Search + scrape (+ cache hooks) |
| 7 | `pythonbackend/agent/cache.py` | SQLite cache for search/scrape/LLM/run history |
| 8 | `pythonbackend/agent/knowledge_base.py` | Scoring, fact extraction, writer trim |
| 9 | `pythonbackend/agent/evaluator.py` | “Anything missing?” loop |
| 10 | `pythonbackend/agent/writer.py` | Final Markdown + citations |
| 11 | `pythonbackend/agent/llm.py` | OpenAI-compatible client + retries |
| 12 | `pythonbackend/agent/config.py` | Environment settings |
| 13 | `pythonbackend/web_server.py` | REST API for the UI |
| 14 | `pythonbackend/web/app.js` | Browser polling + evidence panels |

Supporting docs:

- **`FLOW.md`** — runtime behavior and diagrams (best for demos).
- **`DEFENSE_GUIDE.md`** — design rationale and phase history (best for Q&A).
- **`PRD.md`** — product requirements (optional).

---

## Architecture At A Glance

```text
                    ┌─────────────┐     ┌─────────────┐
                    │   main.py   │     │    ui.py    │
                    │    (CLI)    │     │  (browser)  │
                    └──────┬──────┘     └──────┬──────┘
                           │                   │
                           │            web_server.py
                           │                   │
                           └─────────┬─────────┘
                                     ▼
                          orchestrator.run_research()
                                     │
         ┌───────────────────────────┼───────────────────────────┐
         ▼                           ▼                           ▼
    planner.py                   tools.py                  knowledge_base.py
   (sub-questions)          search + scrape + cache        (scores + facts)
         │                           │                           │
         └───────────────────────────┼───────────────────────────┘
                                     ▼
                              evaluator.py
                         (more queries or stop)
                                     ▼
                               writer.py
                         (Markdown + [S1] cites)
                                     ▼
                          outputs/*.md, *_debug.json, *.log
```

---

## Entry Points

| You want… | Start here |
|-----------|------------|
| Run from terminal | `python main.py "Your question"` |
| Run with UI | `python ui.py` → `http://127.0.0.1:8765` |
| Trace one full run | `orchestrator.run_research()` |
| Change search/scrape | `tools.py`, `cache.py` |
| Change quality scoring | `knowledge_base.py` → `_score_source()` |
| Change loop behavior | `orchestrator.py` → `while pending_queries` |
| Change UI | `pythonbackend/web/index.html`, `app.js`, `styles.css` |
| Change API routes | `web_server.py` → `ResearchUIHandler` |

---

## Main Function: `run_research()`

Location: `pythonbackend/agent/orchestrator.py`

High-level steps:

1. Load settings from `.env` (`config.load_settings()`).
2. Configure SQLite cache (`cache.configure_cache()`).
3. **Plan** — estimate difficulty, then `generate_subquestions(question)` → 3, 5, or 7 queries.
4. **Loop** (up to `MAX_ITERATIONS`):
   - **Search** each new query via `web_search()` (cache-aware).
   - **Scrape** unique URLs in parallel via `scrape_page()` (cache-aware).
   - **Build KB** — `build_knowledge_base(search_batches, scraped_pages)`.
   - **Evaluate** — `evaluate_research_coverage(...)` → more queries or stop. LLM responses can come from cache.
5. **Write** — `write_final_answer(...)` using trimmed high-quality evidence.
6. **Save** — Markdown, debug JSON, log under `outputs/`.

Cancellation: UI sets a `threading.Event`; orchestrator checks `_check_cancel()` between steps.

---

## Data Flow (Types)

Defined in `models.py`:

| Type | Meaning |
|------|---------|
| `SearchResult` | One search hit (title, url, snippet) |
| `SearchBatch` | One query + provider + list of results |
| `ScrapedPage` | One fetched page (text or error) |
| `KnowledgeSource` | Scored source `S1`, `S2`, … |
| `KnowledgeFact` | Extracted claim `F1` linked to `source_id` |
| `KnowledgeBase` | `sources` + `facts` passed to evaluator/writer |
| `EvaluationResult` | Whether to search more + follow-up queries |

Debug JSON mirrors this structure so you can inspect a run without re-running.

---

## HTTP API (UI)

Base URL: `http://127.0.0.1:8765`

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/` | Web UI |
| GET | `/api/status` | LLM/search/cache config |
| POST | `/api/runs` | Start research `{ "question": "...", "options": {} }` |
| GET | `/api/runs/{id}` | Poll logs, evidence, answer |
| POST | `/api/runs/{id}/cancel` | Cancel run |
| GET | `/api/cache` | Cache stats |
| POST | `/api/cache/clear` | Clear disk cache |
| GET | `/outputs/{filename}` | View saved run files |

---

## Configuration

Copy `.env.example` → `.env`. Minimum for a real run:

```env
GROQ_API_KEY=your_key
# or OPENAI_API_KEY=your_key

SEARCH_PROVIDER=auto
CACHE_ENABLED=true
```

See `README.md` for all variables.

---

## Verify A Fresh Clone

```bash
cd research_agent
python -m venv .venv
.venv\Scripts\activate          # Windows
pip install -r requirements.txt
copy .env.example .env          # then add API keys
python -c "from pythonbackend.agent.config import load_settings; print(load_settings())"
python ui.py
```

Expected: browser opens UI, status pills show LLM/search/cache; a test run produces files in `outputs/`.

---

## Common Questions

**Where is the “agent brain”?**  
`orchestrator.py` — it wires planner, tools, KB, evaluator, and writer.

**Where are citations enforced?**  
`writer.py` system prompt + `_ensure_sources_section()`; facts reference `source_id` in `knowledge_base.py`.

**Why both CLI and UI?**  
Same `run_research()` — CLI for scripts, UI for demos and inspection.

**What file proves a run worked?**  
`outputs/research_*_debug.json` — full trace for reviewers.

---

## Suggested Repo Layout On GitHub

```text
research-agent/          ← repo root
  README.md              ← install + quick start (can mirror research_agent/README.md)
  research_agent/        ← or flatten: put CODEBASE files at root
    CODEBASE.md          ← this file
    FLOW.md
    main.py
    ...
```

If the repo root **is** `research_agent/`, link to `CODEBASE.md` and `FLOW.md` from the top of `README.md` under a **Documentation** section.
