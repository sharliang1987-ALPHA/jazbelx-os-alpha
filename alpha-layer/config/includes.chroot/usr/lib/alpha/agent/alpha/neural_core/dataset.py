"""Deterministic, local-only corpus preparation for ALPHA Neural Core.

Documents are split before tokenization/packing to prevent adjacent chunks from
one document leaking across train/validation/test partitions.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from typing import Iterable

from .tokenizer import ByteTokenizer


class DatasetError(ValueError):
    """Raised when corpus inputs or split configuration are invalid."""


@dataclass(frozen=True, slots=True)
class TokenExample:
    document_id: str
    input_ids: tuple[int, ...]
    target_ids: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class CorpusSplit:
    train: tuple[TokenExample, ...]
    validation: tuple[TokenExample, ...]
    test: tuple[TokenExample, ...]
    fingerprint: str


def _split_for(document_id: str, seed: str, validation_fraction: float,
               test_fraction: float) -> str:
    digest = hashlib.sha256((seed + "\\0" + document_id).encode("utf-8")).digest()
    bucket = int.from_bytes(digest[:8], "big") / 2**64
    if bucket < test_fraction:
        return "test"
    if bucket < test_fraction + validation_fraction:
        return "validation"
    return "train"


def prepare_corpus(
    documents: Iterable[tuple[str, str]],
    *,
    sequence_length: int,
    tokenizer: ByteTokenizer | None = None,
    seed: str = "alpha-corpus-split-v1",
    validation_fraction: float = 0.1,
    test_fraction: float = 0.1,
) -> CorpusSplit:
    """Build next-token examples from local text documents, split by document ID.

    Incomplete final windows are discarded. Each document is packed independently,
    so examples never cross document boundaries. No files or network are accessed.
    """
    if type(sequence_length) is not int or sequence_length <= 0:
        raise DatasetError("sequence_length must be a positive integer")
    if not isinstance(seed, str) or not seed:
        raise DatasetError("seed must be a non-empty string")
    for fraction in (validation_fraction, test_fraction):
        if (isinstance(fraction, bool) or not isinstance(fraction, (int, float))
                or not 0.0 <= fraction < 1.0):
            raise DatasetError("split fractions must be in [0, 1)")
    if validation_fraction + test_fraction >= 1.0:
        raise DatasetError("validation and test fractions must sum to less than 1")

    tokenizer = tokenizer or ByteTokenizer()
    seen: set[str] = set()
    partitions: dict[str, list[TokenExample]] = {
        "train": [], "validation": [], "test": []
    }
    canonical_documents: list[tuple[str, str]] = []

    for document_id, text in documents:
        if not isinstance(document_id, str) or not document_id.strip():
            raise DatasetError("document IDs must be non-empty strings")
        if document_id in seen:
            raise DatasetError("document IDs must be unique")
        if not isinstance(text, str) or not text.strip():
            raise DatasetError("document text must be a non-empty string")
        seen.add(document_id)
        canonical_documents.append((document_id, text))
        tokens = tokenizer.encode(text, add_bos=True, add_eos=True)
        partition = _split_for(
            document_id, seed, float(validation_fraction), float(test_fraction)
        )
        for start in range(0, len(tokens) - sequence_length, sequence_length):
            inputs = tokens[start:start + sequence_length]
            targets = tokens[start + 1:start + sequence_length + 1]
            if len(inputs) == sequence_length and len(targets) == sequence_length:
                partitions[partition].append(
                    TokenExample(document_id, inputs, targets)
                )

    canonical = json.dumps(
        {
            "schema": "alpha.corpus-split.v1",
            "tokenizer": tokenizer.fingerprint,
            "sequence_length": sequence_length,
            "seed": seed,
            "validation_fraction": float(validation_fraction),
            "test_fraction": float(test_fraction),
            "documents": sorted(canonical_documents),
        },
        ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    ).encode("utf-8")
    return CorpusSplit(
        tuple(partitions["train"]),
        tuple(partitions["validation"]),
        tuple(partitions["test"]),
        hashlib.sha256(canonical).hexdigest(),
    )
