import re
from urllib.parse import urlparse

from .models import KnowledgeBase, KnowledgeFact, KnowledgeSource, ScrapedPage, SearchBatch, SearchResult
from .utils import clean_whitespace


REPUTABLE_DOMAINS = {
    "shopify.com",
    "stripe.com",
    "forbes.com",
    "emarketer.com",
    "meltwater.com",
    "sciencedirect.com",
    "tiktok.com",
    "youtube.com",
    "instagram.com",
    "wix.com",
    "paddle.com",
    "grandviewresearch.com",
}

SPAM_SIGNALS = {
    "casino",
    "betting",
    "coupon",
    "apk",
    "torrent",
    "adult",
    "xxx",
    "viagra",
}


def _normalize_url(url: str) -> str:
    return url.strip().rstrip("/")


def _domain(url: str) -> str:
    parsed = urlparse(url)
    domain = parsed.netloc.lower()
    return domain[4:] if domain.startswith("www.") else domain


def _fact_key(text: str) -> str:
    return re.sub(r"\W+", " ", text).lower().strip()


def _token_set(text: str) -> set[str]:
    stopwords = {
        "what",
        "are",
        "the",
        "and",
        "for",
        "with",
        "from",
        "that",
        "this",
        "how",
        "can",
        "into",
        "best",
        "most",
        "effective",
    }
    return {token for token in re.findall(r"[a-z0-9]+", text.lower()) if len(token) > 3 and token not in stopwords}


def _quality_label(score: int) -> str:
    if score >= 75:
        return "high"
    if score >= 50:
        return "medium"
    if score >= 25:
        return "low"
    return "poor"


def _score_source(result: SearchResult, page: ScrapedPage | None, query: str) -> tuple[int, str, list[str]]:
    domain = _domain(result.url)
    title = result.title or ""
    snippet = result.snippet or ""
    page_text = page.text if page and page.text else ""
    haystack = f"{title} {snippet} {result.url} {page_text[:1000]}".lower()
    score = 40
    reasons = []

    if page and page.success:
        score += 25
        reasons.append("scraped successfully")
    else:
        score -= 25
        reasons.append(page.error if page and page.error else "not scraped")

    text_len = len(page_text)
    if text_len >= 3000:
        score += 20
        reasons.append("substantial readable text")
    elif text_len >= 1000:
        score += 12
        reasons.append("useful readable text")
    elif text_len >= 300:
        score += 5
        reasons.append("some readable text")
    elif page and page.success:
        score -= 15
        reasons.append("very short readable text")

    if any(year in haystack for year in ("2026", "2025", "2024")):
        score += 12
        reasons.append("recent signal")

    if domain.endswith(".gov") or domain.endswith(".edu"):
        score += 20
        reasons.append("institutional domain")
    elif any(domain == trusted or domain.endswith(f".{trusted}") for trusted in REPUTABLE_DOMAINS):
        score += 15
        reasons.append("known reputable domain")

    if any(signal in domain for signal in ("docs.", "support.", "developers.", "resources.")):
        score += 8
        reasons.append("primary or resource-style page")

    query_terms = _token_set(query)
    source_terms = _token_set(f"{title} {snippet}")
    overlap = len(query_terms & source_terms)
    if overlap >= 4:
        score += 10
        reasons.append("strong query match")
    elif overlap >= 2:
        score += 5
        reasons.append("partial query match")

    if any(signal in haystack for signal in SPAM_SIGNALS):
        score -= 30
        reasons.append("spam-like signal")

    if len(result.url) > 180:
        score -= 5
        reasons.append("very long URL")

    score = max(0, min(100, score))
    return score, _quality_label(score), reasons[:5]


def _trim_fact(text: str, max_chars: int = 450) -> str:
    text = clean_whitespace(text)
    if len(text) <= max_chars:
        return text
    trimmed = text[:max_chars].rsplit(" ", 1)[0].strip()
    return f"{trimmed}..."


def _split_long_text(text: str) -> list[str]:
    sentences = re.split(r"(?<=[.!?])\s+", text)
    chunks = []
    current = ""
    for sentence in sentences:
        sentence = sentence.strip()
        if not sentence:
            continue
        if len(current) + len(sentence) + 1 <= 450:
            current = f"{current} {sentence}".strip()
        else:
            if current:
                chunks.append(current)
            current = sentence
    if current:
        chunks.append(current)
    return chunks


def _fact_priority(text: str) -> int:
    score = 0
    lowered = text.lower()
    if re.search(r"\d", text):
        score += 3
    if "%" in text or "$" in text:
        score += 2
    if any(token in lowered for token in ("because", "according", "research", "report", "strategy", "market")):
        score += 2
    if len(text.split()) >= 14:
        score += 1
    return score


def extract_fact_candidates(text: str, max_facts: int = 8) -> list[str]:
    facts = []
    seen = set()
    ranked: list[tuple[int, str]] = []
    blocks = [clean_whitespace(block) for block in text.split("\n\n")]

    for block in blocks:
        if not block:
            continue
        candidates = _split_long_text(block) if len(block) > 450 else [block]
        for candidate in candidates:
            candidate = _trim_fact(candidate)
            word_count = len(candidate.split())
            if word_count < 8:
                continue
            key = _fact_key(candidate)
            if not key or key in seen:
                continue
            seen.add(key)
            ranked.append((_fact_priority(candidate), candidate))

    ranked.sort(key=lambda item: item[0], reverse=True)
    for _, candidate in ranked[:max_facts]:
        facts.append(candidate)

    return facts


def build_knowledge_base(
    search_results: list[SearchBatch],
    scraped_pages: list[ScrapedPage],
    max_facts_per_source: int = 8,
) -> KnowledgeBase:
    scraped_by_url = {_normalize_url(page.url): page for page in scraped_pages}
    source_candidates = []
    seen_sources = set()

    for batch in search_results:
        for result in batch.results:
            url_key = _normalize_url(result.url)
            if url_key in seen_sources:
                continue
            seen_sources.add(url_key)

            page = scraped_by_url.get(url_key)
            scraped = bool(page and page.success)
            title = (page.title if page and page.title else result.title) or "Untitled"
            score, quality_label, quality_reasons = _score_source(result, page, batch.query)
            source_candidates.append(
                {
                    "title": title,
                    "url": result.url,
                    "domain": _domain(result.url),
                    "query": batch.query,
                    "snippet": result.snippet,
                    "scraped": scraped,
                    "error": None if scraped else (page.error if page else "Not scraped"),
                    "score": score,
                    "quality_label": quality_label,
                    "quality_reasons": quality_reasons,
                    "page": page,
                }
            )

    source_candidates.sort(
        key=lambda item: (
            item["score"],
            item["scraped"],
            len(item["page"].text) if item["page"] else 0,
        ),
        reverse=True,
    )

    sources = []
    facts = []
    seen_facts = set()

    for candidate in source_candidates:
        source = KnowledgeSource(
            id=f"S{len(sources) + 1}",
            title=candidate["title"],
            url=candidate["url"],
            domain=candidate["domain"],
            query=candidate["query"],
            snippet=candidate["snippet"],
            scraped=candidate["scraped"],
            score=candidate["score"],
            quality_label=candidate["quality_label"],
            quality_reasons=candidate["quality_reasons"],
            error=candidate["error"],
        )
        sources.append(source)

        page = candidate["page"]
        if page and page.success and page.text.strip():
            candidates = extract_fact_candidates(page.text, max_facts=max_facts_per_source)
        elif source.snippet.strip():
            candidates = [source.snippet.strip()]
        else:
            candidates = []

        for fact_candidate in candidates:
            key = _fact_key(fact_candidate)
            if key in seen_facts:
                continue
            seen_facts.add(key)
            facts.append(
                KnowledgeFact(
                    id=f"F{len(facts) + 1}",
                    source_id=source.id,
                    text=fact_candidate,
                )
            )

    return KnowledgeBase(sources=sources, facts=facts)


def format_knowledge_base_for_prompt(knowledge_base: KnowledgeBase, max_facts: int | None = None) -> str:
    lines = ["Sources:"]
    for source in knowledge_base.sources:
        status = "scraped" if source.scraped else f"not scraped: {source.error or 'unknown error'}"
        lines.append(
            f"[{source.id}] {source.title}\n"
            f"URL: {source.url}\n"
            f"Domain: {source.domain}\n"
            f"Quality: {source.score}/100 ({source.quality_label}) - {', '.join(source.quality_reasons)}\n"
            f"Found by query: {source.query}\n"
            f"Status: {status}\n"
            f"Search snippet: {source.snippet}"
        )

    lines.append("\nFacts:")
    facts = knowledge_base.facts if max_facts is None else knowledge_base.facts[:max_facts]
    if not facts:
        lines.append("No source-backed facts were extracted.")
    for fact in facts:
        lines.append(f"[{fact.id}] Source [{fact.source_id}]: {fact.text}")

    return "\n\n".join(lines)


def trim_knowledge_base_for_writer(
    knowledge_base: KnowledgeBase,
    *,
    min_source_score: int = 20,
    max_sources: int = 12,
    max_facts: int = 60,
) -> KnowledgeBase:
    sources = [
        source
        for source in sorted(knowledge_base.sources, key=lambda item: item.score, reverse=True)
        if source.score >= min_source_score
    ][:max_sources]
    if not sources:
        sources = knowledge_base.sources[:max_sources]

    allowed_ids = {source.id for source in sources}
    facts = [fact for fact in knowledge_base.facts if fact.source_id in allowed_ids][:max_facts]
    return KnowledgeBase(sources=sources, facts=facts)
