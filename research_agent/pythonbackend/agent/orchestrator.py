from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from dataclasses import replace
import logging
import sys
import threading

from .cache import configure_cache, reset_cache_stats
from .config import ConfigError, Settings, load_settings
from .evaluator import EvaluatorError, evaluate_research_coverage
from .knowledge_base import build_knowledge_base
from .llm import LLMError
from .logging_utils import configure_logging, get_logger
from .models import KnowledgeBase, ScrapedPage, SearchBatch
from .planner import PlannerError, generate_subquestions
from .tools import SearchError, scrape_page, web_search
from .utils import save_json, save_markdown, timestamp_slug
from .writer import write_final_answer


PROJECT_DIR = Path(__file__).resolve().parents[2]
OUTPUT_DIR = PROJECT_DIR / "outputs"


class ResearchCancelled(RuntimeError):
    pass


def _check_cancel(cancel_event: threading.Event | None) -> None:
    if cancel_event and cancel_event.is_set():
        raise ResearchCancelled("Research run was cancelled by the user.")


def _query_key(query: str) -> str:
    return " ".join(query.lower().split())


def _url_key(url: str) -> str:
    return url.strip().rstrip("/")


def _estimate_subquestion_count(question: str, settings: Settings) -> int:
    words = question.split()
    lowered = question.lower()
    complexity_terms = {
        "strategy",
        "strategies",
        "market",
        "compare",
        "analysis",
        "roadmap",
        "launch",
        "build",
        "technical",
        "legal",
        "financial",
        "business model",
        "competitive",
        "risk",
        "risks",
        "implementation",
        "everything",
        "detailed",
        "defend",
        "2026",
    }
    score = 0
    if len(words) >= 18:
        score += 2
    elif len(words) >= 12:
        score += 1
    score += sum(1 for term in complexity_terms if term in lowered)
    if " and " in lowered or "," in question or ";" in question:
        score += 1

    if score >= 6 or len(words) >= 30:
        return settings.max_subquestions
    if score >= 3 or len(words) >= 18:
        return settings.medium_subquestions
    return settings.min_subquestions


def _scrape_urls_parallel(
    urls: list[str],
    settings: Settings,
    scraped_pages: list[ScrapedPage],
    cancel_event: threading.Event | None = None,
) -> None:
    logger = get_logger("orchestrator")
    if not urls:
        return

    workers = min(settings.scrape_workers, len(urls))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(scrape_page, url, settings=settings): url for url in urls}
        for future in as_completed(futures):
            _check_cancel(cancel_event)
            url = futures[future]
            try:
                page = future.result()
            except Exception as exc:
                page = ScrapedPage(url=url, title=None, text="", success=False, error=str(exc))
            scraped_pages.append(page)
            if page.success:
                logger.info("Scraped successfully url=%s chars=%s", page.url, len(page.text))
            else:
                logger.warning("Scrape failed url=%s error=%s", page.url, page.error)


def _run_search_round(
    queries: list[str],
    settings: Settings,
    search_batches: list[SearchBatch],
    scraped_pages: list[ScrapedPage],
    scraped_url_keys: set[str],
    cancel_event: threading.Event | None = None,
) -> None:
    logger = get_logger("orchestrator")
    urls_to_scrape: list[str] = []

    for query in queries:
        _check_cancel(cancel_event)
        try:
            provider, results = web_search(query, max_results=settings.max_results_per_query, settings=settings)
            batch = SearchBatch(query=query, provider=provider, results=results)
        except SearchError as exc:
            logger.error("Search failed for query=%s error=%s", query, exc)
            batch = SearchBatch(query=query, provider="", results=[], error=str(exc))

        search_batches.append(batch)
        logger.info("Found %s results for query=%s", len(batch.results), query)

        for result in batch.results:
            key = _url_key(result.url)
            if key in scraped_url_keys:
                continue
            scraped_url_keys.add(key)
            urls_to_scrape.append(result.url)

    _scrape_urls_parallel(urls_to_scrape, settings, scraped_pages, cancel_event=cancel_event)


def run_research(
    question: str,
    extra_log_handler: logging.Handler | None = None,
    settings_overrides: dict | None = None,
    cancel_event: threading.Event | None = None,
) -> tuple[str, Path, Path, Path]:
    settings = load_settings()
    if settings_overrides:
        allowed = {field.name for field in Settings.__dataclass_fields__.values()}
        clean_overrides = {key: value for key, value in settings_overrides.items() if key in allowed}
        settings = replace(settings, **clean_overrides)

    configure_cache(
        enabled=settings.cache_enabled,
        ttl_seconds=settings.cache_ttl_hours * 3600,
    )
    reset_cache_stats()

    timestamp = timestamp_slug()
    log_path = OUTPUT_DIR / f"research_{timestamp}.log"
    logger = configure_logging(settings.log_level, log_path, extra_handler=extra_log_handler)

    logger.info("Original question: %s", question)
    logger.info(
        "Run settings: max_iterations=%s planner_model=%s evaluator_model=%s writer_model=%s",
        settings.max_iterations,
        settings.planner_model,
        settings.evaluator_model,
        settings.writer_model,
    )
    _check_cancel(cancel_event)
    logger.info("Planning research")
    subquestion_count = _estimate_subquestion_count(question, settings)
    logger.info("Adaptive planner target: %s sub-questions", subquestion_count)
    subquestions = generate_subquestions(question, settings=settings, target_count=subquestion_count)
    _check_cancel(cancel_event)

    logger.info("Generated sub-questions")
    for index, subquestion in enumerate(subquestions, start=1):
        logger.info("%s. %s", index, subquestion)

    search_batches: list[SearchBatch] = []
    scraped_pages: list[ScrapedPage] = []
    scraped_url_keys: set[str] = set()
    knowledge_base: KnowledgeBase | None = None
    evaluation_results = []
    searched_query_keys = set()
    pending_queries = list(subquestions)
    iteration = 0

    while pending_queries and iteration < settings.max_iterations:
        _check_cancel(cancel_event)
        iteration += 1
        logger.info("Search round %s/%s", iteration, settings.max_iterations)

        round_queries = []
        for query in pending_queries:
            key = _query_key(query)
            if key in searched_query_keys:
                continue
            searched_query_keys.add(key)
            round_queries.append(query)

        if not round_queries:
            logger.info("No new queries to search")
            pending_queries = []
            break

        _run_search_round(
            round_queries,
            settings,
            search_batches,
            scraped_pages,
            scraped_url_keys,
            cancel_event=cancel_event,
        )
        _check_cancel(cancel_event)
        knowledge_base = build_knowledge_base(search_batches, scraped_pages)
        high_quality_sources = sum(1 for source in knowledge_base.sources if source.score >= 50)
        logger.info(
            "Knowledge base now has %s sources (%s high quality) and %s facts",
            len(knowledge_base.sources),
            high_quality_sources,
            len(knowledge_base.facts),
        )

        if high_quality_sources >= 5 and len(knowledge_base.facts) >= 18:
            logger.info("Strong evidence collected; evaluator may stop early if coverage is sufficient")

        logger.info("Evaluating coverage")
        _check_cancel(cancel_event)
        try:
            evaluation = evaluate_research_coverage(
                question=question,
                searched_queries=[batch.query for batch in search_batches],
                search_results=search_batches,
                knowledge_base=knowledge_base,
                round_number=iteration,
                settings=settings,
            )
        except (EvaluatorError, LLMError) as exc:
            logger.error("Evaluation failed, moving to writer with current evidence: %s", exc)
            pending_queries = []
            break

        evaluation_results.append(evaluation)
        _check_cancel(cancel_event)
        if not evaluation.needs_more_research:
            logger.info("Evaluator says coverage is sufficient: %s", evaluation.reason)
            pending_queries = []
            break

        new_queries = []
        for query in evaluation.queries:
            key = _query_key(query)
            if key not in searched_query_keys:
                new_queries.append(query)

        if not new_queries:
            logger.warning("Evaluator asked for more research but did not provide new queries")
            pending_queries = []
            break

        logger.info("Evaluator found missing coverage: %s", evaluation.reason)
        for query in new_queries:
            logger.info("New query: %s", query)

        pending_queries = new_queries

    if pending_queries and iteration >= settings.max_iterations:
        logger.warning("Reached max iterations (%s). Moving to writer with current evidence", settings.max_iterations)

    if not any(batch.results for batch in search_batches):
        raise SearchError("No search results were collected. Check your search provider and network connection.")

    if knowledge_base is None:
        knowledge_base = build_knowledge_base(search_batches, scraped_pages)

    if not knowledge_base.facts:
        logger.warning("Knowledge base has no extracted facts. Final answer must say evidence is limited.")

    _check_cancel(cancel_event)
    logger.info("Writing final answer")
    final_answer = write_final_answer(question, subquestions, knowledge_base, settings=settings)
    _check_cancel(cancel_event)

    markdown_path = OUTPUT_DIR / f"research_{timestamp}.md"
    debug_path = OUTPUT_DIR / f"research_{timestamp}_debug.json"

    save_markdown(markdown_path, final_answer)
    save_json(
        debug_path,
        {
            "original_question": question,
            "subquestions": subquestions,
            "search_results": search_batches,
            "scraped_results": scraped_pages,
            "knowledge_base": knowledge_base,
            "evaluation_results": evaluation_results,
            "iterations_run": iteration,
            "settings": {
                "max_iterations": settings.max_iterations,
                "planner_model": settings.planner_model,
                "evaluator_model": settings.evaluator_model,
                "writer_model": settings.writer_model,
                "cache_enabled": settings.cache_enabled,
                "subquestion_count": subquestion_count,
            },
            "cache": configure_cache(
                enabled=settings.cache_enabled,
                ttl_seconds=settings.cache_ttl_hours * 3600,
            ).summary(),
            "log_path": str(log_path),
            "final_answer": final_answer,
        },
    )

    logger.info("Saved output to %s", markdown_path)
    logger.info("Saved debug JSON to %s", debug_path)
    logger.info("Saved run log to %s", log_path)
    return final_answer, markdown_path, debug_path, log_path


def main(argv: list[str] | None = None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    question = " ".join(argv).strip()

    if not question:
        print('Usage: python main.py "Your research question here"')
        return 1

    try:
        final_answer, _, _, _ = run_research(question)
    except (ConfigError, LLMError, PlannerError, SearchError, EvaluatorError) as exc:
        print(f"\nError: {exc}")
        return 1
    except KeyboardInterrupt:
        print("\nInterrupted.")
        return 130
    except Exception as exc:
        print(f"\nUnexpected error: {exc}")
        return 1

    print("\nFinal answer:\n")
    print(final_answer)
    return 0
