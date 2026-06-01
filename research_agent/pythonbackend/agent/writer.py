import re

from .knowledge_base import format_knowledge_base_for_prompt, trim_knowledge_base_for_writer
from .config import Settings, load_settings
from .llm import call_llm
from .models import KnowledgeBase


def _source_sort_key(source_id: str) -> int:
    match = re.search(r"\d+", source_id)
    return int(match.group(0)) if match else 0


def _build_sources_section(answer: str, knowledge_base: KnowledgeBase) -> str:
    cited_ids = sorted(set(re.findall(r"\[(S\d+)\]", answer)), key=_source_sort_key)
    source_lookup = {source.id: source for source in knowledge_base.sources}
    sources = [source_lookup[source_id] for source_id in cited_ids if source_id in source_lookup]
    if not sources:
        sources = knowledge_base.sources

    lines = ["## Sources"]
    for source in sources:
        lines.append(f"- [{source.id}] [{source.title}]({source.url})")
    return "\n".join(lines)


def _ensure_sources_section(answer: str, knowledge_base: KnowledgeBase) -> str:
    if re.search(r"(?im)^#{1,3}\s+sources\s*$", answer):
        return answer.strip()
    return f"{answer.strip()}\n\n{_build_sources_section(answer, knowledge_base)}"


def write_final_answer(
    question: str,
    subquestions: list[str],
    knowledge_base: KnowledgeBase,
    settings: Settings | None = None,
) -> str:
    settings = settings or load_settings()
    focused_kb = trim_knowledge_base_for_writer(
        knowledge_base,
        min_source_score=settings.min_source_score,
        max_sources=settings.max_writer_sources + (4 if len(subquestions) >= settings.medium_subquestions else 0),
        max_facts=settings.max_writer_facts + (30 if len(subquestions) >= settings.medium_subquestions else 0),
    )
    successful_sources = [source for source in focused_kb.sources if source.scraped]
    evidence_note = (
        "The knowledge base has limited scraped evidence. Use available source-backed facts carefully, "
        "cite them, and clearly say when evidence is limited."
        if len(successful_sources) < 2 or len(focused_kb.facts) < 5
        else "Use the knowledge-base facts as the only evidence."
    )
    length_instruction = (
        "This is a difficult, multi-part question. Write a long, detailed report with deep sections, "
        "practical recommendations, caveats, and clear synthesis across the sub-questions. Do not be brief."
        if len(subquestions) >= settings.medium_subquestions
        else "This is a simpler question. Write a clear, concise but useful answer."
    )

    system_prompt = (
        "You are a careful research writer. Write a useful Markdown answer grounded only in the provided "
        "structured knowledge base. Every factual claim should be supported with source citations like [S1] "
        "or [S2]. Do not cite fact IDs in the final answer; cite source IDs. Do not invent facts. If evidence "
        "is limited or a source could not be scraped, say so. End with a Sources section that maps each cited "
        "source ID to its title and URL."
    )

    user_prompt = f"""
Original research question:
{question}

Planner sub-questions:
{chr(10).join(f"- {item}" for item in subquestions)}

Evidence instruction:
{evidence_note}

Depth instruction:
{length_instruction}

Structured knowledge base:
{format_knowledge_base_for_prompt(focused_kb)}

Write the final answer in Markdown with useful headings. Synthesize across facts instead of summarizing each source one by one. Use citations like [S1] after claims they support.
"""

    answer = call_llm(
        system_prompt,
        user_prompt.strip(),
        settings=settings,
        model=settings.writer_model,
        max_tokens=settings.writer_max_tokens,
    )
    return _ensure_sources_section(answer, focused_kb)
