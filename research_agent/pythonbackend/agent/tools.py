from pathlib import Path
from urllib.parse import quote_plus
from urllib.parse import urlparse

from .cache import get_cache
from .config import Settings, load_settings
from .logging_utils import get_logger
from .models import ScrapedPage, SearchResult
from .utils import clean_whitespace


logger = get_logger("tools")

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/125.0 Safari/537.36"
)


class SearchError(RuntimeError):
    pass


def _valid_url(url: str) -> bool:
    parsed = urlparse(url)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def _search_brave(query: str, max_results: int, settings: Settings) -> list[SearchResult]:
    if not settings.brave_api_key:
        raise SearchError("BRAVE_API_KEY is not set.")

    try:
        import requests
    except ImportError as exc:
        raise SearchError("The requests package is not installed. Run: pip install -r requirements.txt") from exc

    try:
        response = requests.get(
            "https://api.search.brave.com/res/v1/web/search",
            params={"q": query, "count": max_results},
            headers={
                "Accept": "application/json",
                "X-Subscription-Token": settings.brave_api_key,
            },
            timeout=settings.request_timeout,
        )
        if response.status_code == 429:
            retry_after = response.headers.get("Retry-After")
            suffix = f" Retry after {retry_after}s." if retry_after else ""
            raise SearchError(f"Brave Search rate limited the request.{suffix}")
        response.raise_for_status()
        payload = response.json()
    except requests.Timeout as exc:
        raise SearchError("Brave Search timed out.") from exc
    except requests.RequestException as exc:
        raise SearchError(f"Brave Search failed: {exc}") from exc
    except ValueError as exc:
        raise SearchError("Brave Search returned invalid JSON.") from exc

    results = []
    for item in payload.get("web", {}).get("results", [])[:max_results]:
        url = item.get("url") or ""
        if not _valid_url(url):
            continue
        results.append(
            SearchResult(
                title=item.get("title") or "Untitled",
                url=url,
                snippet=item.get("description") or "",
            )
        )
    return results


def _search_duckduckgo(query: str, max_results: int) -> list[SearchResult]:
    try:
        try:
            from ddgs import DDGS
        except ImportError:
            from duckduckgo_search import DDGS

        with DDGS() as ddgs:
            raw_results = list(ddgs.text(query, max_results=max_results))
    except ImportError as exc:
        raise SearchError("Install ddgs to use DuckDuckGo search: pip install -r requirements.txt") from exc
    except Exception as exc:
        raise SearchError(f"DuckDuckGo search failed: {exc}") from exc

    results = []
    for item in raw_results[:max_results]:
        url = item.get("href") or item.get("url") or ""
        if not _valid_url(url):
            continue
        results.append(
            SearchResult(
                title=item.get("title") or "Untitled",
                url=url,
                snippet=item.get("body") or item.get("snippet") or "",
            )
        )
    return results


def _search_duckduckgo_html(query: str, max_results: int, settings: Settings) -> list[SearchResult]:
    try:
        from bs4 import BeautifulSoup
        import requests
    except ImportError as exc:
        raise SearchError("Install requests and beautifulsoup4 to use HTML search fallback.") from exc

    url = f"https://duckduckgo.com/html/?q={quote_plus(query)}"
    try:
        response = requests.get(
            url,
            headers={"User-Agent": USER_AGENT, "Accept": "text/html"},
            timeout=settings.request_timeout,
        )
        response.raise_for_status()
    except requests.Timeout as exc:
        raise SearchError("DuckDuckGo HTML search timed out.") from exc
    except requests.RequestException as exc:
        raise SearchError(f"DuckDuckGo HTML search failed: {exc}") from exc

    soup = BeautifulSoup(response.text, "html.parser")
    results = []
    for item in soup.select(".result")[:max_results]:
        link = item.select_one(".result__a")
        if not link:
            continue
        href = link.get("href") or ""
        snippet_el = item.select_one(".result__snippet")
        if not _valid_url(href):
            continue
        results.append(
            SearchResult(
                title=clean_whitespace(link.get_text(" ", strip=True)) or "Untitled",
                url=href,
                snippet=clean_whitespace(snippet_el.get_text(" ", strip=True)) if snippet_el else "",
            )
        )

    return results


def _provider_order(settings: Settings) -> list[str]:
    if settings.search_provider == "auto":
        providers = ["brave", "duckduckgo"] if settings.brave_api_key else ["duckduckgo", "brave"]
    elif settings.search_provider == "brave":
        providers = ["brave", "duckduckgo", "duckduckgo_html"]
    else:
        providers = ["duckduckgo", "duckduckgo_html", "brave"]

    if "duckduckgo_html" not in providers:
        providers.append("duckduckgo_html")

    return [provider for provider in providers if provider != "brave" or settings.brave_api_key]


def web_search(query: str, max_results: int = 3, settings: Settings | None = None) -> tuple[str, list[SearchResult]]:
    settings = settings or load_settings()
    cache = get_cache()
    if settings.cache_enabled:
        cached = cache.get_search(query, max_results)
        if cached is not None:
            return cached

    errors = []

    for provider in _provider_order(settings):
        try:
            logger.info("Searching provider=%s query=%s", provider, query)
            if provider == "brave":
                results = _search_brave(query, max_results, settings)
            elif provider == "duckduckgo":
                results = _search_duckduckgo(query, max_results)
            else:
                results = _search_duckduckgo_html(query, max_results, settings)
            logger.info("Search provider=%s returned %s results", provider, len(results))
            if settings.cache_enabled:
                cache.set_search(query, max_results, provider, results)
            return provider, results
        except SearchError as exc:
            logger.warning("Search provider=%s failed: %s", provider, exc)
            errors.append(f"{provider}: {exc}")

    raise SearchError("All search providers failed. " + " | ".join(errors))


def _page_title(soup) -> str | None:
    if soup.title and soup.title.string:
        return clean_whitespace(soup.title.string)
    h1 = soup.find("h1")
    if h1:
        title = clean_whitespace(h1.get_text(" ", strip=True))
        return title or None
    return None


def _extract_text(soup, max_chars: int) -> str:
    for tag in soup(["script", "style", "noscript", "nav", "footer", "header", "form", "aside", "svg"]):
        tag.decompose()

    root = soup.find("article") or soup.find("main") or soup.body or soup
    parts = []
    seen = set()
    for tag in root.find_all(["h1", "h2", "h3", "p"], recursive=True):
        text = clean_whitespace(tag.get_text(" ", strip=True))
        if len(text) < 30 and tag.name == "p":
            continue
        if text and text not in seen:
            seen.add(text)
            parts.append(text)

    if not parts:
        fallback = clean_whitespace(root.get_text("\n", strip=True))
        return fallback[:max_chars]

    return clean_whitespace("\n\n".join(parts))[:max_chars]


def _return_scrape(page: ScrapedPage, settings: Settings) -> ScrapedPage:
    if settings.cache_enabled:
        get_cache().set_scrape(page)
    return page


def scrape_page(url: str, settings: Settings | None = None) -> ScrapedPage:
    settings = settings or load_settings()
    cache = get_cache()
    if settings.cache_enabled:
        cached = cache.get_scrape(url)
        if cached is not None:
            return cached

    try:
        from bs4 import BeautifulSoup
        import requests
    except ImportError:
        return _return_scrape(
            ScrapedPage(
            url=url,
            title=None,
            text="",
            success=False,
            error="Missing scraping dependency. Run: pip install -r requirements.txt",
            ),
            settings,
        )

    try:
        logger.info("Scraping url=%s", url)
        response = requests.get(
            url,
            headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml"},
            timeout=(settings.request_timeout, settings.request_timeout),
            allow_redirects=True,
        )
        status_code = response.status_code
        content_type = response.headers.get("Content-Type", "").lower()
        if status_code == 429:
            return _return_scrape(
                ScrapedPage(
                    url=url,
                    title=None,
                    text="",
                    success=False,
                    error="Rate limited by source site (HTTP 429)",
                    status_code=status_code,
                    content_type=content_type,
                ),
                settings,
            )
        response.raise_for_status()
    except requests.Timeout:
        return _return_scrape(ScrapedPage(url=url, title=None, text="", success=False, error="Request timed out"), settings)
    except requests.TooManyRedirects:
        return _return_scrape(ScrapedPage(url=url, title=None, text="", success=False, error="Too many redirects"), settings)
    except requests.RequestException as exc:
        status_code = exc.response.status_code if getattr(exc, "response", None) is not None else None
        content_type = exc.response.headers.get("Content-Type") if getattr(exc, "response", None) is not None else None
        return _return_scrape(
            ScrapedPage(
                url=url,
                title=None,
                text="",
                success=False,
                error=str(exc),
                status_code=status_code,
                content_type=content_type,
            ),
            settings,
        )

    if content_type and "text/html" not in content_type and "application/xhtml+xml" not in content_type:
        return _return_scrape(
            ScrapedPage(
                url=url,
                title=None,
                text="",
                success=False,
                error=f"Non-HTML content: {content_type}",
                status_code=status_code,
                content_type=content_type,
            ),
            settings,
        )

    try:
        soup = BeautifulSoup(response.text, "html.parser")
        title = _page_title(soup)
        text = _extract_text(soup, settings.max_chars_per_page)
    except Exception as exc:
        return _return_scrape(
            ScrapedPage(
                url=url,
                title=None,
                text="",
                success=False,
                error=f"HTML parsing failed: {exc}",
                status_code=status_code,
                content_type=content_type,
            ),
            settings,
        )

    if not text:
        return _return_scrape(
            ScrapedPage(
                url=url,
                title=title,
                text="",
                success=False,
                error="No readable text found",
                status_code=status_code,
                content_type=content_type,
            ),
            settings,
        )

    return _return_scrape(
        ScrapedPage(
            url=url,
            title=title,
            text=text,
            success=True,
            error=None,
            status_code=status_code,
            content_type=content_type,
        ),
        settings,
    )


def local_docs(path: str | Path | None = None) -> list[str]:
    if not path:
        return []
    root = Path(path)
    if not root.exists():
        logger.warning("Local docs path does not exist: %s", root)
        return []
    docs = []
    for file_path in root.rglob("*.md"):
        try:
            docs.append(file_path.read_text(encoding="utf-8"))
        except OSError as exc:
            logger.warning("Failed to read local doc %s: %s", file_path, exc)
    return docs
