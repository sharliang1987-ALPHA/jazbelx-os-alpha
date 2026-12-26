"""Explicit local/cloud provider selection; never silently uploads prompts."""
import httpx
from .config import Settings


class ProviderError(RuntimeError):
    pass


async def complete(
    settings: Settings,
    messages: list[dict[str, str]],
    *,
    model_override: str | None = None,
) -> tuple[str, str]:
    if settings.provider == "local":
        base_url = settings.local_base_url.rstrip("/")
        model = model_override or settings.local_model
        if not isinstance(model, str) or not model.strip() or len(model) > 200:
            raise ProviderError("A valid local model identifier is required.")
        headers: dict[str, str] = {}
        provider_name = "local"
    elif settings.provider == "cloud":
        if not settings.cloud_enabled:
            raise ProviderError("Cloud provider is disabled.")
        base_url = settings.cloud_base_url.rstrip("/")
        model = settings.cloud_model
        headers = {"Authorization": f"Bearer {settings.cloud_api_key}"}
        provider_name = "cloud"
    else:
        raise ProviderError("Unsupported provider.")

    try:
        async with httpx.AsyncClient(timeout=settings.request_timeout_seconds) as client:
            response = await client.post(
                f"{base_url}/chat/completions",
                headers=headers,
                json={"model": model, "messages": messages, "temperature": 0.2},
            )
            response.raise_for_status()
            payload = response.json()
            answer = payload["choices"][0]["message"]["content"]
            if not isinstance(answer, str) or not answer.strip():
                raise ProviderError("The model returned an empty response.")
            return answer.strip(), provider_name
    except ProviderError:
        raise
    except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as exc:
        raise ProviderError(f"{provider_name} model is unavailable or returned an invalid response.") from exc
