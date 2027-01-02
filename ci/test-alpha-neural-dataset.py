"""Tests for deterministic, document-isolated ALPHA corpus preparation."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "alpha-layer/config/includes.chroot/usr/lib/alpha/agent"))

from alpha.neural_core.dataset import DatasetError, prepare_corpus


class CorpusDatasetTests(unittest.TestCase):
    def test_examples_are_next_token_pairs_and_have_fixed_length(self):
        result = prepare_corpus(
            [("doc-a", "abcdefghijklmnop")],
            sequence_length=4, validation_fraction=0, test_fraction=0,
        )
        self.assertEqual(len(result.train), 4)
        for item in result.train:
            self.assertEqual(len(item.input_ids), 4)
            self.assertEqual(len(item.target_ids), 4)
            self.assertEqual(item.input_ids[1:], item.target_ids[:-1])

    def test_split_is_deterministic(self):
        docs = [(f"doc-{i}", "texto suficientemente largo para varias ventanas") for i in range(30)]
        first = prepare_corpus(docs, sequence_length=8, seed="fixed")
        second = prepare_corpus(docs, sequence_length=8, seed="fixed")
        self.assertEqual(first, second)

    def test_documents_never_mix_between_examples(self):
        docs = [("a", "A" * 40), ("b", "B" * 40)]
        result = prepare_corpus(docs, sequence_length=8, validation_fraction=0, test_fraction=0)
        self.assertEqual({item.document_id for item in result.train}, {"a", "b"})
        for item in result.train:
            marker = ord("A") if item.document_id == "a" else ord("B")
            self.assertTrue(all(token in (marker, 257, 258) for token in item.input_ids))

    def test_duplicate_or_invalid_documents_are_rejected(self):
        with self.assertRaises(DatasetError):
            prepare_corpus([("same", "one"), ("same", "two")], sequence_length=2)
        with self.assertRaises(DatasetError):
            prepare_corpus([("", "text")], sequence_length=2)
        with self.assertRaises(DatasetError):
            prepare_corpus([("id", " ")], sequence_length=2)

    def test_invalid_split_configuration_is_rejected(self):
        for kwargs in (
            {"sequence_length": 0},
            {"sequence_length": 2, "validation_fraction": 0.8, "test_fraction": 0.2},
            {"sequence_length": 2, "validation_fraction": -0.1},
        ):
            with self.assertRaises(DatasetError):
                prepare_corpus([("id", "text")], **kwargs)

    def test_fingerprint_changes_with_content_or_seed(self):
        base = prepare_corpus([("id", "original text")], sequence_length=4)
        changed = prepare_corpus([("id", "changed text")], sequence_length=4)
        seeded = prepare_corpus([("id", "original text")], sequence_length=4, seed="other")
        self.assertNotEqual(base.fingerprint, changed.fingerprint)
        self.assertNotEqual(base.fingerprint, seeded.fingerprint)


if __name__ == "__main__":
    unittest.main()
