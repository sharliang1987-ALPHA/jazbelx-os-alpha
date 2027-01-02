"""Versioned deterministic UTF-8 byte tokenizer for ALPHA Neural Core.

This is a stable bootstrap tokenizer, not a learned BPE vocabulary. It maps each
UTF-8 byte to one token and reserves three IDs for padding and sequence markers.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json


@dataclass(frozen=True, slots=True)
class ByteTokenizer:
    """ALPHA byte-level tokenizer v1 with a fixed, reproducible vocabulary."""

    version: str = "alpha.byte-tokenizer.v1"
    pad_id: int = 256
    bos_id: int = 257
    eos_id: int = 258

    @property
    def vocab_size(self) -> int:
        return 259

    @property
    def fingerprint(self) -> str:
        payload = {
            "version": self.version,
            "vocab_size": self.vocab_size,
            "pad_id": self.pad_id,
            "bos_id": self.bos_id,
            "eos_id": self.eos_id,
            "mapping": "utf-8-byte-identity",
        }
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
        return hashlib.sha256(canonical).hexdigest()

    def encode(self, text: str, *, add_bos: bool = False, add_eos: bool = False) -> tuple[int, ...]:
        if not isinstance(text, str):
            raise TypeError("text must be a string")
        tokens = tuple(text.encode("utf-8"))
        if add_bos:
            tokens = (self.bos_id,) + tokens
        if add_eos:
            tokens = tokens + (self.eos_id,)
        return tokens

    def decode(self, token_ids: tuple[int, ...] | list[int], *, skip_special: bool = True) -> str:
        output = bytearray()
        for token_id in token_ids:
            if type(token_id) is not int or token_id < 0 or token_id >= self.vocab_size:
                raise ValueError("token id is outside tokenizer vocabulary")
            if token_id < 256:
                output.append(token_id)
            elif not skip_special:
                raise ValueError("special token cannot be decoded as UTF-8 text")
        return output.decode("utf-8", errors="strict")

    def to_dict(self) -> dict[str, object]:
        return {
            "schema_version": "alpha.tokenizer-config.v1",
            "tokenizer_id": "alpha-byte",
            "version": self.version,
            "vocab_size": self.vocab_size,
            "pad_id": self.pad_id,
            "bos_id": self.bos_id,
            "eos_id": self.eos_id,
            "fingerprint": self.fingerprint,
        }
