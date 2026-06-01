from dataclasses import dataclass, field


@dataclass
class SearchResult:
    title: str
    url: str
    snippet: str = ""


@dataclass
class SearchBatch:
    query: str
    provider: str
    results: list[SearchResult]
    error: str | None = None


@dataclass
class ScrapedPage:
    url: str
    title: str | None
    text: str
    success: bool
    error: str | None = None
    status_code: int | None = None
    content_type: str | None = None


@dataclass
class EvaluationResult:
    round_number: int
    needs_more_research: bool
    reason: str
    queries: list[str]


@dataclass
class KnowledgeSource:
    id: str
    title: str
    url: str
    domain: str
    query: str
    snippet: str
    scraped: bool
    score: int = 0
    quality_label: str = "unknown"
    quality_reasons: list[str] = field(default_factory=list)
    error: str | None = None


@dataclass
class KnowledgeFact:
    id: str
    source_id: str
    text: str


@dataclass
class KnowledgeBase:
    sources: list[KnowledgeSource]
    facts: list[KnowledgeFact]
