from __future__ import annotations

from dataclasses import asdict
import hashlib
import json
import threading
import time
from pathlib import Path

from .logging_utils import get_logger
from .models import ScrapedPage, SearchResult


logger = get_logger("cache")
_CACHE_LOCK = threading.Lock()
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


class ResearchCache:
    def __init__(self, root: Path, *, enabled: bool = True, ttl_seconds: int = 172800):
        self.root = root
        self.enabled = enabled
        self.ttl_seconds = max(0, ttl_seconds)
        self.search_dir = root / "search"
        self.scrape_dir = root / "scrape"
        if enabled:
            self.search_dir.mkdir(parents=True, exist_ok=True)
            self.scrape_dir.mkdir(parents=True, exist_ok=True)

    def _path(self, folder: Path, key: str) -> Path:
        return folder / f"{_key_digest(key)}.json"

    def _is_fresh(self, path: Path) -> bool:
        if not path.exists():
            return False
        if self.ttl_seconds == 0:
            return True
        age = time.time() - path.stat().st_mtime
        return age <= self.ttl_seconds

    def _read(self, path: Path) -> dict | None:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        return payload if isinstance(payload, dict) else None

    def _write(self, path: Path, payload: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(path)
        _record_write()

    def get_search(self, query: str, max_results: int) -> tuple[str, list[SearchResult]] | None:
        if not self.enabled:
            return None
        key = f"search|{max_results}|{' '.join(query.lower().split())}"
        path = self._path(self.search_dir, key)
        if not self._is_fresh(path):
            _record_miss()
            return None
        payload = self._read(path)
        if not payload:
            _record_miss()
            return None
        provider = str(payload.get("provider") or "")
        results = []
        for item in payload.get("results") or []:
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
        return provider, results

    def set_search(self, query: str, max_results: int, provider: str, results: list[SearchResult]) -> None:
        if not self.enabled:
            return
        key = f"search|{max_results}|{' '.join(query.lower().split())}"
        path = self._path(self.search_dir, key)
        payload = {
            "provider": provider,
            "query": query,
            "results": [asdict(result) for result in results],
            "cached_at": time.time(),
        }
        with _CACHE_LOCK:
            self._write(path, payload)
        logger.info("Cache saved search query=%s results=%s", query, len(results))

    def get_scrape(self, url: str) -> ScrapedPage | None:
        if not self.enabled:
            return None
        key = f"scrape|{url.strip().rstrip('/')}"
        path = self._path(self.scrape_dir, key)
        if not self._is_fresh(path):
            _record_miss()
            return None
        payload = self._read(path)
        if not payload:
            _record_miss()
            return None
        page = ScrapedPage(
            url=str(payload.get("url") or url),
            title=payload.get("title"),
            text=str(payload.get("text") or ""),
            success=bool(payload.get("success")),
            error=payload.get("error"),
            status_code=payload.get("status_code"),
            content_type=payload.get("content_type"),
        )
        _record_hit()
        logger.info("Cache hit scrape url=%s success=%s", url, page.success)
        return page

    def set_scrape(self, page: ScrapedPage) -> None:
        if not self.enabled:
            return
        key = f"scrape|{page.url.strip().rstrip('/')}"
        path = self._path(self.scrape_dir, key)
        payload = {**asdict(page), "cached_at": time.time()}
        with _CACHE_LOCK:
            self._write(path, payload)
        logger.info("Cache saved scrape url=%s success=%s", page.url, page.success)

    def clear(self) -> int:
        removed = 0
        for folder in (self.search_dir, self.scrape_dir):
            if not folder.exists():
                continue
            for path in folder.glob("*.json"):
                try:
                    path.unlink()
                    removed += 1
                except OSError:
                    continue
        return removed

    def summary(self) -> dict:
        search_files = list(self.search_dir.glob("*.json")) if self.search_dir.exists() else []
        scrape_files = list(self.scrape_dir.glob("*.json")) if self.scrape_dir.exists() else []
        return {
            "enabled": self.enabled,
            "ttl_hours": round(self.ttl_seconds / 3600, 1),
            "search_entries": len(search_files),
            "scrape_entries": len(scrape_files),
            "stats": cache_stats(),
        }


_CACHE: ResearchCache | None = None


def get_cache(*, root: Path | None = None, enabled: bool = True, ttl_seconds: int = 172800) -> ResearchCache:
    global _CACHE
    if _CACHE is None:
        cache_root = root or Path(__file__).resolve().parents[2] / "cache"
        _CACHE = ResearchCache(cache_root, enabled=enabled, ttl_seconds=ttl_seconds)
    return _CACHE


def configure_cache(*, root: Path | None = None, enabled: bool = True, ttl_seconds: int = 172800) -> ResearchCache:
    global _CACHE
    _CACHE = ResearchCache(
        root or Path(__file__).resolve().parents[2] / "cache",
        enabled=enabled,
        ttl_seconds=ttl_seconds,
    )
    return _CACHE
