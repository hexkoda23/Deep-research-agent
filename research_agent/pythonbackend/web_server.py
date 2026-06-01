from __future__ import annotations

from dataclasses import dataclass, field
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
from pathlib import Path
import threading
import time
import uuid

from pythonbackend.agent.cache import configure_cache
from pythonbackend.agent.config import ConfigError, load_settings
from pythonbackend.agent.orchestrator import OUTPUT_DIR, ResearchCancelled, run_research


ROOT_DIR = Path(__file__).resolve().parents[1]
WEB_DIR = Path(__file__).resolve().parent / "web"
HOST = "127.0.0.1"
PORT = 8765
MAX_UI_ITERATIONS = 5
MODEL_NAME_PATTERN = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._:/-"


@dataclass
class RunState:
    id: str
    question: str
    run_config: dict = field(default_factory=dict)
    status: str = "queued"
    logs: list[str] = field(default_factory=list)
    answer: str | None = None
    error: str | None = None
    markdown_path: str | None = None
    debug_path: str | None = None
    log_path: str | None = None
    sources: list[dict] = field(default_factory=list)
    facts: list[dict] = field(default_factory=list)
    failed_pages: list[dict] = field(default_factory=list)
    facts_count: int = 0
    iterations_run: int | None = None
    cancel_event: threading.Event = field(default_factory=threading.Event, repr=False)
    created_at: float = field(default_factory=time.time)
    started_at: float | None = None
    finished_at: float | None = None


RUNS: dict[str, RunState] = {}
RUNS_LOCK = threading.Lock()


class RunLogHandler(logging.Handler):
    def __init__(self, run_id: str):
        super().__init__()
        self.run_id = run_id

    def emit(self, record: logging.LogRecord) -> None:
        message = self.format(record)
        with RUNS_LOCK:
            state = RUNS.get(self.run_id)
            if state:
                state.logs.append(message)
                state.logs = state.logs[-800:]


def _json_response(handler: BaseHTTPRequestHandler, status: int, payload: dict) -> None:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def _text_response(handler: BaseHTTPRequestHandler, status: int, text: str, content_type: str) -> None:
    body = text.encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", content_type)
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def _read_json_body(handler: BaseHTTPRequestHandler) -> dict:
    length = int(handler.headers.get("Content-Length", "0") or "0")
    raw = handler.rfile.read(length) if length else b"{}"
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _safe_output_file(filename: str) -> Path | None:
    root = OUTPUT_DIR.resolve()
    path = (root / filename).resolve()
    if root == path.parent and path.exists() and path.is_file():
        return path
    return None


def _configured_cache():
    settings = load_settings()
    return configure_cache(
        enabled=settings.cache_enabled,
        ttl_seconds=settings.cache_ttl_hours * 3600,
    )


def _output_link(path: str | None) -> str | None:
    if not path:
        return None
    return f"/outputs/{Path(path).name}"


def _history_record_to_json(record: dict) -> dict:
    settings_json = record.get("settings_json") or "{}"
    try:
        run_config = json.loads(settings_json)
    except json.JSONDecodeError:
        run_config = {}
    return {
        "id": record.get("id"),
        "question": record.get("question"),
        "status": record.get("status"),
        "created_at": record.get("created_at"),
        "started_at": record.get("started_at"),
        "finished_at": record.get("finished_at"),
        "run_config": run_config if isinstance(run_config, dict) else {},
        "answer_preview": record.get("answer_preview"),
        "error": record.get("error"),
        "files": {
            "markdown": _output_link(record.get("markdown_path")),
            "debug": _output_link(record.get("debug_path")),
            "log": _output_link(record.get("log_path")),
        },
    }


def _parse_model_name(value: object, field_name: str) -> str | None:
    model = str(value or "").strip()
    if not model:
        return None
    if len(model) > 120:
        raise ValueError(f"{field_name} is too long.")
    if any(char not in MODEL_NAME_PATTERN for char in model):
        raise ValueError(f"{field_name} contains unsupported characters.")
    return model


def _parse_run_options(payload: dict) -> dict:
    raw_options = payload.get("options")
    options = raw_options if isinstance(raw_options, dict) else payload
    overrides = {}

    raw_iterations = options.get("max_iterations")
    if raw_iterations not in (None, ""):
        try:
            max_iterations = int(raw_iterations)
        except (TypeError, ValueError) as exc:
            raise ValueError("max_iterations must be a number.") from exc
        if max_iterations < 1 or max_iterations > MAX_UI_ITERATIONS:
            raise ValueError(f"max_iterations must be between 1 and {MAX_UI_ITERATIONS}.")
        overrides["max_iterations"] = max_iterations

    for key in ("planner_model", "evaluator_model", "writer_model"):
        model = _parse_model_name(options.get(key), key)
        if model:
            overrides[key] = model

    return overrides


def _load_debug_summary(debug_path: str | Path) -> dict:
    summary = {
        "sources": [],
        "facts": [],
        "failed_pages": [],
        "facts_count": 0,
        "iterations_run": None,
    }

    try:
        data = json.loads(Path(debug_path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return summary

    knowledge_base = data.get("knowledge_base") if isinstance(data, dict) else {}
    knowledge_base = knowledge_base if isinstance(knowledge_base, dict) else {}
    sources = knowledge_base.get("sources") or []
    facts = knowledge_base.get("facts") or []
    scraped_pages = data.get("scraped_results") or []

    facts_by_source: dict[str, int] = {}
    for fact in facts:
        if not isinstance(fact, dict):
            continue
        source_id = str(fact.get("source_id") or "")
        if source_id:
            facts_by_source[source_id] = facts_by_source.get(source_id, 0) + 1

    summary["facts_count"] = len([fact for fact in facts if isinstance(fact, dict)])
    summary["iterations_run"] = data.get("iterations_run")
    source_titles = {}
    for source in sources:
        if not isinstance(source, dict):
            continue
        source_id = str(source.get("id") or "")
        source_titles[source_id] = source.get("title") or "Untitled"
        summary["sources"].append(
            {
                "id": source_id,
                "title": source.get("title") or "Untitled",
                "url": source.get("url") or "",
                "domain": source.get("domain") or "",
                "query": source.get("query") or "",
                "scraped": bool(source.get("scraped")),
                "score": int(source.get("score") or 0),
                "quality_label": source.get("quality_label") or "unknown",
                "quality_reasons": source.get("quality_reasons") or [],
                "error": source.get("error"),
                "facts_count": facts_by_source.get(source_id, 0),
            }
        )

    for fact in facts:
        if not isinstance(fact, dict):
            continue
        source_id = str(fact.get("source_id") or "")
        summary["facts"].append(
            {
                "id": fact.get("id") or "",
                "source_id": source_id,
                "source_title": source_titles.get(source_id, "Unknown source"),
                "text": fact.get("text") or "",
            }
        )

    for page in scraped_pages:
        if not isinstance(page, dict) or page.get("success"):
            continue
        summary["failed_pages"].append(
            {
                "url": page.get("url") or "",
                "title": page.get("title"),
                "error": page.get("error") or "Unknown scrape error",
                "status_code": page.get("status_code"),
                "content_type": page.get("content_type"),
            }
        )

    return summary


def _run_to_json(state: RunState) -> dict:
    elapsed = None
    if state.started_at:
        end = state.finished_at or time.time()
        elapsed = round(end - state.started_at, 1)

    return {
        "id": state.id,
        "question": state.question,
        "status": state.status,
        "run_config": state.run_config,
        "logs": state.logs,
        "answer": state.answer,
        "error": state.error,
        "elapsed_seconds": elapsed,
        "files": {
            "markdown": _output_link(state.markdown_path),
            "debug": _output_link(state.debug_path),
            "log": _output_link(state.log_path),
        },
        "evidence": {
            "sources": state.sources,
            "facts": state.facts,
            "failed_pages": state.failed_pages,
            "facts_count": state.facts_count,
            "iterations_run": state.iterations_run,
        },
    }


def _start_run(question: str, run_config: dict) -> RunState:
    run_id = uuid.uuid4().hex[:12]
    state = RunState(id=run_id, question=question, run_config=run_config)
    with RUNS_LOCK:
        RUNS[run_id] = state
    try:
        _configured_cache().record_run_started(run_id, question, run_config)
    except ConfigError:
        pass

    thread = threading.Thread(target=_run_worker, args=(run_id,), daemon=True)
    thread.start()
    return state


def _run_worker(run_id: str) -> None:
    with RUNS_LOCK:
        state = RUNS[run_id]
        state.status = "cancelling" if state.cancel_event.is_set() else "running"
        state.started_at = time.time()
        state.logs.append("Run started")

    handler = RunLogHandler(run_id)

    try:
        with RUNS_LOCK:
            state = RUNS[run_id]
            question = state.question
            run_config = dict(state.run_config)
            cancel_event = state.cancel_event

        answer, markdown_path, debug_path, log_path = run_research(
            question,
            extra_log_handler=handler,
            settings_overrides=run_config,
            cancel_event=cancel_event,
        )
        if cancel_event.is_set():
            raise ResearchCancelled("Research run was cancelled by the user.")
        debug_summary = _load_debug_summary(debug_path)
        with RUNS_LOCK:
            state = RUNS[run_id]
            state.status = "completed"
            state.answer = answer
            state.markdown_path = str(markdown_path)
            state.debug_path = str(debug_path)
            state.log_path = str(log_path)
            state.sources = debug_summary["sources"]
            state.facts = debug_summary["facts"]
            state.failed_pages = debug_summary["failed_pages"]
            state.facts_count = debug_summary["facts_count"]
            state.iterations_run = debug_summary["iterations_run"]
            state.finished_at = time.time()
            state.logs.append("Run completed")
        try:
            _configured_cache().record_run_finished(
                run_id,
                status="completed",
                markdown_path=str(markdown_path),
                debug_path=str(debug_path),
                log_path=str(log_path),
                answer=answer,
            )
        except ConfigError:
            pass
    except ResearchCancelled:
        with RUNS_LOCK:
            state = RUNS[run_id]
            state.status = "cancelled"
            state.finished_at = time.time()
            state.logs.append("Run cancelled")
        try:
            _configured_cache().record_run_finished(run_id, status="cancelled")
        except ConfigError:
            pass
    except Exception as exc:
        with RUNS_LOCK:
            state = RUNS[run_id]
            state.status = "failed"
            state.error = str(exc)
            state.finished_at = time.time()
            state.logs.append(f"Run failed: {exc}")
        try:
            _configured_cache().record_run_finished(run_id, status="failed", error=str(exc))
        except ConfigError:
            pass


def _status_payload() -> dict:
    try:
        settings = load_settings()
    except ConfigError as exc:
        return {"ok": False, "error": str(exc)}

    is_groq = "groq.com" in settings.openai_base_url.lower()
    is_custom_local = settings.openai_base_url.rstrip("/") != "https://api.openai.com/v1" and not is_groq
    llm_ready = bool(settings.openai_api_key) or is_custom_local
    cache = _configured_cache()
    cache_summary = cache.summary()

    return {
        "ok": True,
        "llm_ready": llm_ready,
        "openai_base_url": settings.openai_base_url,
        "openai_model": settings.openai_model,
        "planner_model": settings.planner_model,
        "evaluator_model": settings.evaluator_model,
        "writer_model": settings.writer_model,
        "search_provider": settings.search_provider,
        "brave_ready": bool(settings.brave_api_key),
        "max_iterations": settings.max_iterations,
        "request_timeout": settings.request_timeout,
        "log_level": settings.log_level,
        "max_ui_iterations": MAX_UI_ITERATIONS,
        "cache_enabled": settings.cache_enabled,
        "cache_stats": cache_summary.get("stats") or {},
        "cache_summary": cache_summary,
    }


def _cancel_run(run_id: str) -> tuple[int, dict]:
    with RUNS_LOCK:
        state = RUNS.get(run_id)
        if not state:
            return HTTPStatus.NOT_FOUND, {"error": "Run not found"}
        if state.status in {"completed", "failed", "cancelled"}:
            return HTTPStatus.OK, _run_to_json(state)

        state.cancel_event.set()
        state.status = "cancelling"
        state.logs.append("Cancellation requested")
        return HTTPStatus.OK, _run_to_json(state)


class ResearchUIHandler(BaseHTTPRequestHandler):
    server_version = "ResearchAgentUI/1.0"

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]

        if path == "/":
            html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
            _text_response(self, HTTPStatus.OK, html, "text/html; charset=utf-8")
            return

        if path == "/app.js":
            text = (WEB_DIR / "app.js").read_text(encoding="utf-8")
            _text_response(self, HTTPStatus.OK, text, "application/javascript; charset=utf-8")
            return

        if path == "/styles.css":
            text = (WEB_DIR / "styles.css").read_text(encoding="utf-8")
            _text_response(self, HTTPStatus.OK, text, "text/css; charset=utf-8")
            return

        if path == "/api/status":
            _json_response(self, HTTPStatus.OK, _status_payload())
            return

        if path == "/api/cache":
            try:
                cache = _configured_cache()
            except ConfigError as exc:
                _json_response(self, HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return
            _json_response(self, HTTPStatus.OK, cache.summary())
            return

        if path == "/api/history":
            try:
                cache = _configured_cache()
            except ConfigError as exc:
                _json_response(self, HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return
            runs = [_history_record_to_json(record) for record in cache.list_runs(limit=25)]
            _json_response(self, HTTPStatus.OK, {"runs": runs})
            return

        if path.startswith("/api/runs/"):
            run_id = path.rsplit("/", 1)[-1]
            with RUNS_LOCK:
                state = RUNS.get(run_id)
                payload = _run_to_json(state) if state else None
            if not payload:
                _json_response(self, HTTPStatus.NOT_FOUND, {"error": "Run not found"})
            else:
                _json_response(self, HTTPStatus.OK, payload)
            return

        if path.startswith("/outputs/"):
            filename = path.rsplit("/", 1)[-1]
            file_path = _safe_output_file(filename)
            if not file_path:
                _json_response(self, HTTPStatus.NOT_FOUND, {"error": "File not found"})
                return
            content_type = "text/markdown; charset=utf-8" if file_path.suffix == ".md" else "text/plain; charset=utf-8"
            _text_response(self, HTTPStatus.OK, file_path.read_text(encoding="utf-8"), content_type)
            return

        _json_response(self, HTTPStatus.NOT_FOUND, {"error": "Not found"})

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        parts = path.strip("/").split("/")

        if len(parts) == 4 and parts[:2] == ["api", "runs"] and parts[3] == "cancel":
            status, payload = _cancel_run(parts[2])
            _json_response(self, status, payload)
            return

        if path == "/api/cache/clear":
            try:
                cache = _configured_cache()
            except ConfigError as exc:
                _json_response(self, HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return
            removed = cache.clear()
            _json_response(self, HTTPStatus.OK, {"removed": removed, "cache": cache.summary()})
            return

        if path != "/api/runs":
            _json_response(self, HTTPStatus.NOT_FOUND, {"error": "Not found"})
            return

        payload = _read_json_body(self)
        question = str(payload.get("question") or "").strip()
        if not question:
            _json_response(self, HTTPStatus.BAD_REQUEST, {"error": "Question is required"})
            return

        try:
            run_config = _parse_run_options(payload)
        except ValueError as exc:
            _json_response(self, HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        state = _start_run(question, run_config)
        _json_response(self, HTTPStatus.ACCEPTED, _run_to_json(state))

    def log_message(self, format: str, *args) -> None:
        return


def run_server(host: str = HOST, port: int = PORT) -> None:
    WEB_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer((host, port), ResearchUIHandler)
    try:
        print(f"Research Agent UI running at http://{host}:{port}")
        print("Press Ctrl+C to stop.")
    except OSError:
        pass
    server.serve_forever()


if __name__ == "__main__":
    run_server()
