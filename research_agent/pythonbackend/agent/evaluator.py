import json
import re

from .knowledge_base import format_knowledge_base_for_prompt
from .config import Settings, load_settings
from .llm import call_llm
from .models import EvaluationResult, KnowledgeBase, SearchBatch


class EvaluatorError(RuntimeError):
    pass


def _extract_json_object(text: str) -> dict | None:
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{[\s\S]*\}", text)
        if not match:
            return None
        try:
            parsed = json.loads(match.group(0))
        except json.JSONDecodeError:
            return None
    return parsed if isinstance(parsed, dict) else None


def _format_search_context(search_results: list[SearchBatch]) -> str:
    lines = []
    for batch in search_results:
        provider = f" via {batch.provider}" if batch.provider else ""
        lines.append(f"Query{provider}: {batch.query}")
        for result in batch.results:
            lines.append(f"- {result.title}\n  URL: {result.url}\n  Snippet: {result.snippet}")
        if not batch.results:
            lines.append(f"- No results found. Error: {batch.error or 'none'}")
    return "\n".join(lines)


def _parse_evaluation(raw: str, round_number: int, max_queries: int) -> EvaluationResult:
    payload = _extract_json_object(raw)
    if payload is None:
        raise EvaluatorError("The evaluator returned malformed JSON.")

    needs_more = bool(payload.get("needs_more_research"))
    reason = str(payload.get("reason") or "").strip()
    raw_queries = payload.get("queries") or []
    if not isinstance(raw_queries, list):
        raw_queries = []

    queries = []
    for query in raw_queries:
        if isinstance(query, str) and query.strip():
            queries.append(query.strip())

    if not needs_more:
        queries = []

    return EvaluationResult(
        round_number=round_number,
        needs_more_research=needs_more,
        reason=reason or "No reason provided.",
        queries=queries[:max_queries],
    )


def evaluate_research_coverage(
    question: str,
    searched_queries: list[str],
    search_results: list[SearchBatch],
    knowledge_base: KnowledgeBase,
    round_number: int,
    max_queries: int = 3,
    settings: Settings | None = None,
) -> EvaluationResult:
    settings = settings or load_settings()
    system_prompt = (
        "You are a research coverage evaluator. Answer this question: "
        "\"Is there anything important missing?\" Return only JSON with keys "
        "needs_more_research, reason, and queries. If important context is missing, "
        f"set needs_more_research to true and provide up to {max_queries} focused web search queries. "
        "If the collected evidence is enough to write a useful answer, set needs_more_research to false "
        "and return an empty queries array."
    )

    user_prompt = f"""
Original research question:
{question}

Queries already searched:
{chr(10).join(f"- {query}" for query in searched_queries)}

Search results collected:
{_format_search_context(search_results)}

Structured knowledge base:
{format_knowledge_base_for_prompt(knowledge_base, max_facts=50)}

Return JSON only, like:
{{
  "needs_more_research": true,
  "reason": "The current evidence is missing pricing and go-to-market examples.",
  "queries": ["example follow-up query one", "example follow-up query two"]
}}
"""

    raw = call_llm(system_prompt, user_prompt.strip(), settings=settings, model=settings.evaluator_model)
    return _parse_evaluation(raw, round_number=round_number, max_queries=max_queries)
