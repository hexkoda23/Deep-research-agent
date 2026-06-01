import time

from .cache import get_cache
from .config import DEFAULT_OPENAI_BASE_URL, Settings, load_settings
from .logging_utils import get_logger


logger = get_logger("llm")


class LLMError(RuntimeError):
    pass


def _is_default_openai_base_url(base_url: str) -> bool:
    return base_url.rstrip("/") == DEFAULT_OPENAI_BASE_URL.rstrip("/")


def call_llm(
    system_prompt: str,
    user_prompt: str,
    settings: Settings | None = None,
    model: str | None = None,
    max_tokens: int | None = None,
) -> str:
    try:
        from openai import APIConnectionError, APIError, APITimeoutError, AuthenticationError, OpenAI, OpenAIError
        from openai import RateLimitError
    except ImportError as exc:
        raise LLMError("The openai package is not installed. Run: pip install -r requirements.txt") from exc

    settings = settings or load_settings()
    model_name = model or settings.openai_model
    temperature = 0.2

    if settings.cache_enabled:
        cached = get_cache().get_llm(
            base_url=settings.openai_base_url,
            model=model_name,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        if cached is not None:
            return cached

    api_key = settings.openai_api_key
    if not api_key and _is_default_openai_base_url(settings.openai_base_url):
        raise LLMError(
            "OPENAI_API_KEY is missing. Add it to .env, or set OPENAI_BASE_URL to a local "
            "OpenAI-compatible server such as Ollama or LM Studio."
        )

    client = OpenAI(
        api_key=api_key or "local",
        base_url=settings.openai_base_url,
        timeout=settings.request_timeout,
        max_retries=0,
    )

    for attempt in range(1, settings.llm_max_retries + 1):
        try:
            logger.debug("Calling LLM model=%s attempt=%s", model_name, attempt)
            request = {
                "model": model_name,
                "temperature": temperature,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            }
            if max_tokens:
                request["max_tokens"] = max_tokens
            response = client.chat.completions.create(**request)
            content = response.choices[0].message.content if response.choices else None
            if not content or not content.strip():
                raise LLMError("The LLM returned an empty response.")
            result = content.strip()
            if settings.cache_enabled:
                get_cache().set_llm(
                    base_url=settings.openai_base_url,
                    model=model_name,
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    response=result,
                    temperature=temperature,
                    max_tokens=max_tokens,
                )
            return result
        except AuthenticationError as exc:
            raise LLMError("LLM authentication failed. Check OPENAI_API_KEY and OPENAI_BASE_URL.") from exc
        except RateLimitError as exc:
            if attempt >= settings.llm_max_retries:
                raise LLMError("The LLM API rate limit was reached after retries.") from exc
            delay = settings.retry_backoff_seconds * attempt
            logger.warning("LLM rate limited. Retrying in %.1fs", delay)
            time.sleep(delay)
        except (APIConnectionError, APITimeoutError) as exc:
            if attempt >= settings.llm_max_retries:
                raise LLMError(
                    "Could not connect to the LLM server after retries. Check OPENAI_BASE_URL and server status."
                ) from exc
            delay = settings.retry_backoff_seconds * attempt
            logger.warning("LLM connection/timeout error. Retrying in %.1fs", delay)
            time.sleep(delay)
        except APIError as exc:
            if attempt >= settings.llm_max_retries:
                raise LLMError(f"The LLM API returned an error after retries: {exc}") from exc
            delay = settings.retry_backoff_seconds * attempt
            logger.warning("LLM API error. Retrying in %.1fs", delay)
            time.sleep(delay)
        except OpenAIError as exc:
            raise LLMError(f"The LLM call failed: {exc}") from exc

    raise LLMError("The LLM call failed unexpectedly.")
