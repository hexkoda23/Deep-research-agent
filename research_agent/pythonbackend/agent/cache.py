from __future__ import annotations

from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import sqlite3
import threading
import time

from .logging_utils import get_logger
from .models import ScrapedPage, SearchResult


logger = get_logger("cache")
PROJECT_DIR = Path(__file__).resolve().parents[2]
DEFAULT_CACHE_ROOT = PROJECT_DIR / "cache"
DEFAULT_DB_PATH = DEFAULT_CACHE_ROOT / "research_agent.sqlite3"

_CACHE_LOCK = threading.RLock()
_STATS = {"hits": 0, "misses": 0, "writes": 0}


def cache_stats() -> dict[str, int]:
    with _CACHE_LOCK:
        return dict(_STATS)


def reset_cache_stats() -> None:
    with _CACHE_LOCK:
        _STATS["hits"] = 0
        _STATS["misses"] = 0
        _STATS["writes"] = 0


def _record_hit() -> None:
    with _CACHE_LOCK:
        _STATS["hits"] += 1


def _record_miss() -> None:
    with _CACHE_LOCK:
        _STATS["misses"] += 1


def _record_write() -> None:
    with _CACHE_LOCK:
        _STATS["writes"] += 1


def _key_digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _normalized_query(query: str) -> str:
    return " ".join(query.lower().split())


def _normalized_url(url: str) -> str:
    return url.strip().rstrip("/")


def _json_loads(value: str | None, fallback):
    if not value:
        return fallback
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return fallback


class ResearchCache:
    def __init__(self, root: Path, *, enabled: bool = True, ttl_seconds: int = 604800):
        self.root = root
        self.enabled = enabled
        self.ttl_seconds = max(0, ttl_seconds)
        self.db_path = root / "research_agent.sqlite3"
        if enabled:
            self.root.mkdir(parents=True, exist_ok=True)
            self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with _CACHE_LOCK, self._connect() as conn:
            conn.executescript(
                """
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS search_cache (
                    key TEXT PRIMARY KEY,
                    query TEXT NOT NULL,
                    max_results INTEGER NOT NULL,
                    provider TEXT NOT NULL,
                    results_json TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    expires_at REAL
                );
                CREATE TABLE IF NOT EXISTS scrape_cache (
                    key TEXT PRIMARY KEY,
                    url TEXT NOT NULL,
                    title TEXT,
                    text TEXT NOT NULL,
                    success INTEGER NOT NULL,
                    error TEXT,
                    status_code INTEGER,
                    content_type TEXT,
                    created_at REAL NOT NULL,
                    expires_at REAL
                );
                CREATE TABLE IF NOT EXISTS llm_cache (
                    key TEXT PRIMARY KEY,
                    model TEXT NOT NULL,
                    base_url TEXT NOT NULL,
                    system_hash TEXT NOT NULL,
                    user_hash TEXT NOT NULL,
                    response TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    expires_at REAL
                );
                CREATE TABLE IF NOT EXISTS run_history (
                    id TEXT PRIMARY KEY,
                    question TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    started_at REAL,
                    finished_at REAL,
                    markdown_path TEXT,
                    debug_path TEXT,
                    log_path TEXT,
                    settings_json TEXT,
                    answer_preview TEXT,
                    error TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_run_history_created_at ON run_history(created_at DESC);
                """
            )

    def _expires_at(self) -> float | None:
        if self.ttl_seconds == 0:
            return None
        return time.time() + self.ttl_seconds

    def _is_row_fresh(self, row: sqlite3.Row | None) -> bool:
        if row is None:
            return False
        expires_at = row["expires_at"]
        return expires_at is None or float(expires_at) >= time.time()

    def _delete_key(self, table: str, key: str) -> None:
        with _CACHE_LOCK, self._connect() as conn:
            conn.execute(f"DELETE FROM {table} WHERE key = ?", (key,))

    def get_search(self, query: str, max_results: int) -> tuple[str, list[SearchResult]] | None:
        if not self.enabled:
            return None
        key = _key_digest(f"search|{max_results}|{_normalized_query(query)}")
        with _CACHE_LOCK, self._connect() as conn:
            row = conn.execute("SELECT * FROM search_cache WHERE key = ?", (key,)).fetchone()
        if not self._is_row_fresh(row):
            if row:
                self._delete_key("search_cache", key)
            _record_miss()
            return None

        results = []
        for item in _json_loads(row["results_json"], []):
            if not isinstance(item, dict):
                continue
            url = str(item.get("url") or "")
            if not url:
                continue
            results.append(
                SearchResult(
                    title=str(item.get("title") or "Untitled"),
                    url=url,
                    snippet=str(item.get("snippet") or ""),
                )
            )
        _record_hit()
        logger.info("Cache hit search query=%s results=%s", query, len(results))
        return str(row["provider"]), results

    def set_search(self, query: str, max_results: int, provider: str, results: list[SearchResult]) -> None:
        if not self.enabled:
            return
        key = _key_digest(f"search|{max_results}|{_normalized_query(query)}")
        payload = json.dumps([asdict(result) for result in results], ensure_ascii=False)
        now = time.time()
        with _CACHE_LOCK, self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO search_cache
                (key, query, max_results, provider, results_json, created_at, expires_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (key, query, max_results, provider, payload, now, self._expires_at()),
            )
        _record_write()
        logger.info("Cache saved search query=%s results=%s", query, len(results))

    def get_scrape(self, url: str) -> ScrapedPage | None:
        if not self.enabled:
            return None
        key = _key_digest(f"scrape|{_normalized_url(url)}")
        with _CACHE_LOCK, self._connect() as conn:
            row = conn.execute("SELECT * FROM scrape_cache WHERE key = ?", (key,)).fetchone()
        if not self._is_row_fresh(row):
            if row:
                self._delete_key("scrape_cache", key)
            _record_miss()
            return None

        page = ScrapedPage(
            url=str(row["url"] or url),
            title=row["title"],
            text=str(row["text"] or ""),
            success=bool(row["success"]),
            error=row["error"],
            status_code=row["status_code"],
            content_type=row["content_type"],
        )
        _record_hit()
        logger.info("Cache hit scrape url=%s success=%s", url, page.success)
        return page

    def set_scrape(self, page: ScrapedPage) -> None:
        if not self.enabled:
            return
        key = _key_digest(f"scrape|{_normalized_url(page.url)}")
        now = time.time()
        with _CACHE_LOCK, self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO scrape_cache
                (key, url, title, text, success, error, status_code, content_type, created_at, expires_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    key,
                    page.url,
                    page.title,
                    page.text,
                    1 if page.success else 0,
                    page.error,
                    page.status_code,
                    page.content_type,
                    now,
                    self._expires_at(),
                ),
            )
        _record_write()
        logger.info("Cache saved scrape url=%s success=%s", page.url, page.success)

    def llm_key(
        self,
        *,
        base_url: str,
        model: str,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
        max_tokens: int | None,
    ) -> str:
        system_hash = _key_digest(system_prompt)
        user_hash = _key_digest(user_prompt)
        return _key_digest(f"llm|{base_url.rstrip('/')}|{model}|{temperature}|{max_tokens}|{system_hash}|{user_hash}")

    def get_llm(
        self,
        *,
        base_url: str,
        model: str,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.2,
        max_tokens: int | None = None,
    ) -> str | None:
        if not self.enabled:
            return None
        key = self.llm_key(
            base_url=base_url,
            model=model,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        with _CACHE_LOCK, self._connect() as conn:
            row = conn.execute("SELECT * FROM llm_cache WHERE key = ?", (key,)).fetchone()
        if not self._is_row_fresh(row):
            if row:
                self._delete_key("llm_cache", key)
            _record_miss()
            return None
        _record_hit()
        logger.info("Cache hit LLM model=%s", model)
        return str(row["response"])

    def set_llm(
        self,
        *,
        base_url: str,
        model: str,
        system_prompt: str,
        user_prompt: str,
        response: str,
        temperature: float = 0.2,
        max_tokens: int | None = None,
    ) -> None:
        if not self.enabled:
            return
        key = self.llm_key(
            base_url=base_url,
            model=model,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        now = time.time()
        with _CACHE_LOCK, self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO llm_cache
                (key, model, base_url, system_hash, user_hash, response, created_at, expires_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    key,
                    model,
                    base_url,
                    _key_digest(system_prompt),
                    _key_digest(user_prompt),
                    response,
                    now,
                    self._expires_at(),
                ),
            )
        _record_write()
        logger.info("Cache saved LLM model=%s", model)

    def record_run_started(self, run_id: str, question: str, settings: dict | None = None) -> None:
        if not self.enabled:
            return
        now = time.time()
        with _CACHE_LOCK, self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO run_history
                (id, question, status, created_at, started_at, settings_json)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (run_id, question, "running", now, now, json.dumps(settings or {}, ensure_ascii=False)),
            )

    def record_run_finished(
        self,
        run_id: str,
        *,
        status: str,
        markdown_path: str | None = None,
        debug_path: str | None = None,
        log_path: str | None = None,
        answer: str | None = None,
        error: str | None = None,
    ) -> None:
        if not self.enabled:
            return
        preview = " ".join((answer or "").split())[:500] if answer else None
        now = time.time()
        with _CACHE_LOCK, self._connect() as conn:
            conn.execute(
                """
                UPDATE run_history
                SET status = ?,
                    finished_at = ?,
                    markdown_path = COALESCE(?, markdown_path),
                    debug_path = COALESCE(?, debug_path),
                    log_path = COALESCE(?, log_path),
                    answer_preview = ?,
                    error = ?
                WHERE id = ?
                """,
                (status, now, markdown_path, debug_path, log_path, preview, error, run_id),
            )

    def list_runs(self, limit: int = 20) -> list[dict]:
        if not self.enabled:
            return []
        with _CACHE_LOCK, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT *
                FROM run_history
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def clear(self) -> int:
        if not self.enabled:
            return 0
        removed = 0
        with _CACHE_LOCK, self._connect() as conn:
            for table in ("search_cache", "scrape_cache", "llm_cache"):
                count = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                conn.execute(f"DELETE FROM {table}")
                removed += int(count)
        return removed

    def _count(self, table: str, *, fresh_only: bool = False) -> int:
        if not self.enabled:
            return 0
        with _CACHE_LOCK, self._connect() as conn:
            if fresh_only:
                row = conn.execute(
                    f"SELECT COUNT(*) FROM {table} WHERE expires_at IS NULL OR expires_at >= ?",
                    (time.time(),),
                ).fetchone()
            else:
                row = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()
        return int(row[0])

    def summary(self) -> dict:
        return {
            "enabled": self.enabled,
            "backend": "sqlite",
            "database": str(self.db_path),
            "ttl_hours": round(self.ttl_seconds / 3600, 1),
            "search_entries": self._count("search_cache"),
            "scrape_entries": self._count("scrape_cache"),
            "llm_entries": self._count("llm_cache"),
            "fresh_search_entries": self._count("search_cache", fresh_only=True),
            "fresh_scrape_entries": self._count("scrape_cache", fresh_only=True),
            "fresh_llm_entries": self._count("llm_cache", fresh_only=True),
            "run_history_entries": self._count("run_history"),
            "stats": cache_stats(),
        }


_CACHE: ResearchCache | None = None


def get_cache(*, root: Path | None = None, enabled: bool = True, ttl_seconds: int = 604800) -> ResearchCache:
    global _CACHE
    if _CACHE is None:
        _CACHE = ResearchCache(root or DEFAULT_CACHE_ROOT, enabled=enabled, ttl_seconds=ttl_seconds)
    return _CACHE


def configure_cache(*, root: Path | None = None, enabled: bool = True, ttl_seconds: int = 604800) -> ResearchCache:
    global _CACHE
    _CACHE = ResearchCache(root or DEFAULT_CACHE_ROOT, enabled=enabled, ttl_seconds=ttl_seconds)
    return _CACHE
