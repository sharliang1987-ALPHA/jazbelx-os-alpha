"""Tests for ALPHA's deterministic versioned byte tokenizer."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "alpha-layer/config/includes.chroot/usr/lib/alpha/agent"))

from alpha.neural_core.tokenizer import ByteTokenizer


class ByteTokenizerTests(unittest.TestCase):
    def setUp(self):
        self.tokenizer = ByteTokenizer()

    def test_utf8_round_trip(self):
        text = "ALPHA — inteligencia propia: ñ, 日本語, 🚀"
        self.assertEqual(self.tokenizer.decode(self.tokenizer.encode(text)), text)

    def test_special_tokens(self):
        ids = self.tokenizer.encode("hola", add_bos=True, add_eos=True)
        self.assertEqual(ids[0], self.tokenizer.bos_id)
        self.assertEqual(ids[-1], self.tokenizer.eos_id)
        self.assertEqual(self.tokenizer.decode(ids), "hola")

    def test_special_tokens_can_be_rejected_for_decode(self):
        with self.assertRaises(ValueError):
            self.tokenizer.decode((self.tokenizer.bos_id,), skip_special=False)

    def test_invalid_token_ids_are_rejected(self):
        for ids in ((-1,), (self.tokenizer.vocab_size,), (1.5,)):
            with self.assertRaises(ValueError):
                self.tokenizer.decode(ids)

    def test_vocabulary_contract_and_fingerprint_are_stable(self):
        first = self.tokenizer.to_dict()
        second = ByteTokenizer().to_dict()
        self.assertEqual(first, second)
        self.assertEqual(first["vocab_size"], 259)
        self.assertEqual(len(first["fingerprint"]), 64)
        self.assertEqual(len(self.tokenizer.encode("á")), 2)

    def test_non_string_input_is_rejected(self):
        with self.assertRaises(TypeError):
            self.tokenizer.encode(123)


if __name__ == "__main__":
    unittest.main()
