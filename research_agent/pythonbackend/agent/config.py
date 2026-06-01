from dataclasses import dataclass
import os
from pathlib import Path


DEFAULT_OPENAI_BASE_URL = "https://api.openai.com/v1"
GROQ_OPENAI_BASE_URL = "https://api.groq.com/openai/v1"
DEFAULT_OPENAI_MODEL = "gpt-4o-mini"
DEFAULT_GROQ_MODEL = "llama-3.3-70b-versatile"
DEFAULT_GROQ_SMALL_MODEL = "llama-3.1-8b-instant"
VALID_SEARCH_PROVIDERS = {"auto", "brave", "duckduckgo"}


class ConfigError(RuntimeError):
    pass


@dataclass(frozen=True)
class Settings:
    openai_api_key: str | None
    openai_base_url: str
    openai_model: str
    planner_model: str
    evaluator_model: str
    writer_model: str
    groq_api_key: str | None
    brave_api_key: str | None
    search_provider: str
    request_timeout: int = 15
    max_results_per_query: int = 3
    max_chars_per_page: int = 4000
    max_iterations: int = 5
    llm_max_retries: int = 3
    retry_backoff_seconds: float = 2.0
    log_level: str = "INFO"
    cache_enabled: bool = True
    cache_ttl_hours: int = 168
    scrape_workers: int = 4
    min_source_score: int = 20
    max_writer_sources: int = 12
    max_writer_facts: int = 60
    min_subquestions: int = 3
    medium_subquestions: int = 5
    max_subquestions: int = 7
    writer_max_tokens: int = 4096


def _int_env(name: str, default: int, minimum: int = 1) -> int:
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be an integer.") from exc
    if value < minimum:
        raise ConfigError(f"{name} must be at least {minimum}.")
    return value


def _float_env(name: str, default: float, minimum: float = 0.0) -> float:
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be a number.") from exc
    if value < minimum:
        raise ConfigError(f"{name} must be at least {minimum}.")
    return value


def _bool_env(name: str, default: bool) -> bool:
    raw = (os.getenv(name) or "").strip().lower()
    if not raw:
        return default
    return raw not in {"0", "false", "no", "off"}


def load_settings() -> Settings:
    try:
        from dotenv import load_dotenv
    except ImportError:
        def load_dotenv(*args, **kwargs):
            return False

    load_dotenv()

    project_env = Path(__file__).resolve().parents[2] / ".env"
    if project_env.exists():
        load_dotenv(project_env, override=False)

    search_provider = (os.getenv("SEARCH_PROVIDER") or "auto").strip().lower()
    if search_provider not in VALID_SEARCH_PROVIDERS:
        valid = ", ".join(sorted(VALID_SEARCH_PROVIDERS))
        raise ConfigError(f"SEARCH_PROVIDER must be one of: {valid}")

    openai_api_key = (os.getenv("OPENAI_API_KEY") or "").strip() or None
    groq_api_key = (os.getenv("GROQ_API_KEY") or "").strip() or None
    api_key = openai_api_key or groq_api_key
    default_base_url = GROQ_OPENAI_BASE_URL if groq_api_key and not openai_api_key else DEFAULT_OPENAI_BASE_URL
    default_model = DEFAULT_GROQ_MODEL if groq_api_key and not openai_api_key else DEFAULT_OPENAI_MODEL
    default_small_model = DEFAULT_GROQ_SMALL_MODEL if groq_api_key and not openai_api_key else default_model
    openai_model = (os.getenv("OPENAI_MODEL") or default_model).strip()
    min_subquestions = _int_env("MIN_SUBQUESTIONS", 3, minimum=3)
    medium_subquestions = max(min_subquestions, _int_env("MEDIUM_SUBQUESTIONS", 5, minimum=3))
    max_subquestions = max(medium_subquestions, _int_env("MAX_SUBQUESTIONS", 7, minimum=3))

    return Settings(
        openai_api_key=api_key,
        openai_base_url=(os.getenv("OPENAI_BASE_URL") or default_base_url).strip(),
        openai_model=openai_model,
        planner_model=(os.getenv("PLANNER_MODEL") or default_small_model).strip(),
        evaluator_model=(os.getenv("EVALUATOR_MODEL") or default_small_model).strip(),
        writer_model=(os.getenv("WRITER_MODEL") or openai_model).strip(),
        groq_api_key=groq_api_key,
        brave_api_key=(os.getenv("BRAVE_API_KEY") or "").strip() or None,
        search_provider=search_provider,
        request_timeout=_int_env("REQUEST_TIMEOUT", 15),
        max_chars_per_page=_int_env("MAX_CHARS_PER_PAGE", 4000),
        max_iterations=_int_env("MAX_ITERATIONS", 5),
        llm_max_retries=_int_env("LLM_MAX_RETRIES", 3),
        retry_backoff_seconds=_float_env("RETRY_BACKOFF_SECONDS", 2.0),
        log_level=(os.getenv("LOG_LEVEL") or "INFO").strip().upper(),
        cache_enabled=_bool_env("CACHE_ENABLED", True),
        cache_ttl_hours=_int_env("CACHE_TTL_HOURS", 168, minimum=0),
        scrape_workers=_int_env("SCRAPE_WORKERS", 4, minimum=1),
        min_source_score=_int_env("MIN_SOURCE_SCORE", 20, minimum=0),
        max_writer_sources=_int_env("MAX_WRITER_SOURCES", 12, minimum=1),
        max_writer_facts=_int_env("MAX_WRITER_FACTS", 60, minimum=5),
        min_subquestions=min_subquestions,
        medium_subquestions=medium_subquestions,
        max_subquestions=max_subquestions,
        writer_max_tokens=_int_env("WRITER_MAX_TOKENS", 4096, minimum=512),
    )
