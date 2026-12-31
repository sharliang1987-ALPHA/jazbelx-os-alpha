"""Explicit ALPHA-native provider selection.

No remote fallback is permitted. The native symbolic engine is deterministic
and bounded; optional model adapters are not selected by the default runtime.
"""
from .config import Settings


class ProviderError(RuntimeError):
    pass


async def complete(settings: Settings, messages: list[dict[str, str]]) -> tuple[str, str]:
    if settings.provider == "native":
        from .native_reasoner import complete as native_complete
        return await native_complete(messages, settings)
    raise ProviderError(
        "The configured ALPHA reasoning engine is unavailable. "
        "External and third-party model providers are disabled in this build."
    )
