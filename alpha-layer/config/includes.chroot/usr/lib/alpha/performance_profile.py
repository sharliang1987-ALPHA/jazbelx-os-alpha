#!/usr/bin/env python3
"""Classify local hardware into conservative ALPHA performance profiles."""
from __future__ import annotations


def classify_profile(memory_bytes: int | None, logical_cores: int | None,
                     rotational_storage: bool | None) -> str:
    """Return lite for constrained hardware; never disables capabilities itself."""
    if memory_bytes is not None and memory_bytes <= 4 * 1024**3:
        return "lite"
    if logical_cores is not None and logical_cores <= 2:
        return "lite"
    if rotational_storage is True:
        return "lite"
    return "standard"
