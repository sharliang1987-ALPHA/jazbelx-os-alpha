import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "alpha-layer/config/includes.chroot/usr/lib/alpha/agent"))

from alpha.neural_core.generation import GenerationError, generate_tokens, select_next_token
from alpha.neural_core.tensor import Tensor


class GenerationTests(unittest.TestCase):
    def test_greedy_and_tie_break_are_deterministic(self):
        self.assertEqual(select_next_token((1.0, 3.0, 2.0)), 1)
        self.assertEqual(select_next_token((3.0, 3.0)), 0)

    def test_sampling_seed_and_filters(self):
        first = select_next_token((0.0, 1.0, 2.0), strategy="sample",
                                  top_k=2, top_p=0.8, rng=__import__("random").Random(17))
        second = select_next_token((0.0, 1.0, 2.0), strategy="sample",
                                   top_k=2, top_p=0.8, rng=__import__("random").Random(17))
        self.assertEqual(first, second)
        self.assertIn(first, (1, 2))

    def test_generation_stops_on_eos_and_returns_prompt(self):
        calls = []
        def forward(tokens):
            calls.append(tokens)
            vocab = 4
            chosen = 2 if len(calls) == 1 else 3
            return Tensor((1, len(tokens), vocab),
                          tuple(0.0 for _ in range((len(tokens) - 1) * vocab)) +
                          tuple(5.0 if i == chosen else 0.0 for i in range(vocab)))
        result = generate_tokens((1,), forward, max_new_tokens=5, eos_token_id=2)
        self.assertEqual(result, (1, 2))
        self.assertEqual(len(calls), 1)

    def test_generation_calls_forward_for_each_new_token(self):
        def forward(tokens):
            vocab = 3
            return Tensor((1, len(tokens), vocab),
                          tuple(0.0 for _ in range((len(tokens) - 1) * vocab)) + (0.0, 0.0, 4.0))
        self.assertEqual(generate_tokens((0,), forward, max_new_tokens=3), (0, 2, 2, 2))

    def test_invalid_inputs_and_model_shapes_rejected(self):
        with self.assertRaises(GenerationError):
            generate_tokens((), lambda _: None)
        with self.assertRaises(GenerationError):
            select_next_token((float("nan"),))
        with self.assertRaises(GenerationError):
            generate_tokens((0,), lambda _: Tensor((1, 1, 2), (0.0, 1.0)), top_p=0.0)
        with self.assertRaises(GenerationError):
            generate_tokens((0,), lambda _: Tensor((1, 2, 2), (0.0, 1.0, 0.0, 1.0)), max_new_tokens=1)


if __name__ == "__main__":
    unittest.main()
