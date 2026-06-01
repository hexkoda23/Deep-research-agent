import json
import re

from .config import Settings, load_settings
from .llm import call_llm


class PlannerError(RuntimeError):
    pass


def _fallback_subquestions(question: str) -> list[str]:
    return [
        f"What context and recent trends are most relevant to this question: {question}",
        f"What strategies, examples, or evidence directly address this question: {question}",
        f"What risks, constraints, and practical next steps should be considered for this question: {question}",
    ]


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


def generate_subquestions(question: str, settings: Settings | None = None) -> list[str]:
    settings = settings or load_settings()
    system_prompt = (
        "You are a research planner. Return exactly 3 focused sub-questions that would help "
        "answer the user's research question with current, web-searchable evidence. Prefer "
        "angles that cover context, evidence, and practical implications. Return only a JSON "
        "array of strings."
    )
    user_prompt = (
        f"Research question:\n{question}\n\n"
        "Today's context year: 2026.\n"
        "Return exactly 3 sub-questions."
    )

    raw = call_llm(system_prompt, user_prompt, settings=settings, model=settings.planner_model)
    subquestions = _extract_json_array(raw) or _extract_bullets(raw)

    if len(subquestions) >= 3:
        return subquestions[:3]

    if len(subquestions) == 0:
        return _fallback_subquestions(question)

    fallback = _fallback_subquestions(question)
    combined = subquestions + [item for item in fallback if item not in subquestions]
    if len(combined) < 3:
        raise PlannerError("The planner could not produce exactly 3 sub-questions.")
    return combined[:3]
