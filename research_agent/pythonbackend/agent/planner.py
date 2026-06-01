import json
import re

from .config import Settings, load_settings
from .llm import call_llm


class PlannerError(RuntimeError):
    pass


def _fallback_subquestions(question: str, target_count: int = 3) -> list[str]:
    questions = [
        f"What context and recent trends are most relevant to this question: {question}",
        f"What strategies, examples, or evidence directly address this question: {question}",
        f"What risks, constraints, and practical next steps should be considered for this question: {question}",
        f"What market, customer, competitor, or ecosystem forces shape this question: {question}",
        f"What examples, case studies, or benchmarks can clarify this question: {question}",
        f"What implementation roadmap, operating model, or decision criteria should be used for this question: {question}",
        f"What failure modes, trade-offs, and unresolved unknowns should be investigated for this question: {question}",
    ]
    return questions[:target_count]


def _extract_json_array(text: str) -> list[str] | None:
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\[[\s\S]*\]", text)
        if not match:
            return None
        try:
            parsed = json.loads(match.group(0))
        except json.JSONDecodeError:
            return None

    if not isinstance(parsed, list):
        return None

    questions = [item.strip() for item in parsed if isinstance(item, str) and item.strip()]
    return questions or None


def _extract_bullets(text: str) -> list[str]:
    questions = []
    for line in text.splitlines():
        line = line.strip()
        line = re.sub(r"^[-*]\s+", "", line)
        line = re.sub(r"^\d+[.)]\s+", "", line)
        if line.endswith("?") and len(line) > 10:
            questions.append(line)
    return questions


def generate_subquestions(question: str, settings: Settings | None = None, target_count: int = 3) -> list[str]:
    settings = settings or load_settings()
    target_count = max(3, min(target_count, settings.max_subquestions))
    system_prompt = (
        f"You are a research planner. Return exactly {target_count} focused sub-questions that would help "
        "answer the user's research question with current, web-searchable evidence. Prefer "
        "angles that cover context, evidence, and practical implications. Return only a JSON "
        "array of strings."
    )
    user_prompt = (
        f"Research question:\n{question}\n\n"
        "Today's context year: 2026.\n"
        f"Return exactly {target_count} sub-questions."
    )

    raw = call_llm(system_prompt, user_prompt, settings=settings, model=settings.planner_model)
    subquestions = _extract_json_array(raw) or _extract_bullets(raw)

    if len(subquestions) >= target_count:
        return subquestions[:target_count]

    if len(subquestions) == 0:
        return _fallback_subquestions(question, target_count)

    fallback = _fallback_subquestions(question, target_count)
    combined = subquestions + [item for item in fallback if item not in subquestions]
    if len(combined) < target_count:
        raise PlannerError(f"The planner could not produce exactly {target_count} sub-questions.")
    return combined[:target_count]
