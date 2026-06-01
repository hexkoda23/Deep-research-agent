# Deep Research

Local deep research agent — plans sub-questions, searches the web, scrapes sources, builds a scored knowledge base, evaluates coverage, and writes a cited Markdown report.

## Project location

All application code lives in **`research_agent/`**.

## Quick start

```bash
cd research_agent
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
# Edit .env with your API keys
python ui.py
```

Open [http://127.0.0.1:8765](http://127.0.0.1:8765)

CLI:

```bash
cd research_agent
python main.py "What are the best strategies for launching a creator marketplace in 2026?"
```

## Documentation (for you and for sharing)

| Doc | Use when |
|-----|----------|
| [research_agent/README.md](research_agent/README.md) | Install, configure, run |
| [research_agent/FLOW.md](research_agent/FLOW.md) | Explain **runtime flow** (demo, diagram) |
| [research_agent/CODEBASE.md](research_agent/CODEBASE.md) | Share the **code** (what to zip, what to read, entry points) |
| [research_agent/DEFENSE_GUIDE.md](research_agent/DEFENSE_GUIDE.md) | Design decisions and phase history |

**Sharing with others:** send them `research_agent/` (without `.env`, `.venv`, `cache/`) plus links to `CODEBASE.md` and `FLOW.md`.
