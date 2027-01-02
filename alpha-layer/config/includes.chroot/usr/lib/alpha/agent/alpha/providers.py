"""Local-only inference adapter for the ALPHA neural runtime.

ALPHA never forwards prompts, memory, or tool context to cloud providers.
The configured endpoint must be a local loopback inference service.
"""
import httpx
from .config import Settings


class ProviderError(RuntimeError):
    pass


async def complete(settings: Settings, messages: list[dict[str, str]]) -> tuple[str, str]:
    if settings.provider != "local":
        raise ProviderError("ALPHA supports local inference only; external providers are disabled.")

    base_url = settings.local_base_url.rstrip("/")
    model = settings.local_model
    if not model:
        raise ProviderError("A local model must be configured.")

    try:
        async with httpx.AsyncClient(timeout=settings.request_timeout_seconds) as client:
            response = await client.post(
                f"{base_url}/chat/completions",
                json={"model": model, "messages": messages, "temperature": 0.2},
            )
            response.raise_for_status()
            payload = response.json()
            answer = payload["choices"][0]["message"]["content"]
            if not isinstance(answer, str) or not answer.strip():
                raise ProviderError("The local model returned an empty response.")
            return answer.strip(), "local"
    except ProviderError:
        raise
    except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as exc:
        raise ProviderError("The local inference engine is unavailable or returned an invalid response.") from exc
