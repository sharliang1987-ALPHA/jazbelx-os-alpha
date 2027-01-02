"""Integration tests for ALPHA architecture + tokenizer + checkpoint loading."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "alpha-layer/config/includes.chroot/usr/lib/alpha/agent"))

from alpha.neural_core.model import ModelLoadError, load_decoder_model
from alpha.neural_core.tokenizer import ByteTokenizer


def write_checkpoint(path, config):
    from alpha.neural_core.architecture import expected_parameter_shapes
    params = []
    for name, shape in expected_parameter_shapes(config).items():
        count = 1
        for dim in shape:
            count *= dim
        params.append({"name": name, "shape": list(shape), "data": [0.0] * count})
    payload = {
        "schema": "alpha.training-checkpoint.v1",
        "epoch": 0,
        "global_step": 0,
        "corpus_fingerprint": "integration-corpus",
        "parameters": params,
        "optimizer": {},
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                           ensure_ascii=False, allow_nan=False).encode("utf-8")
    path.write_text(json.dumps({**payload, "sha256": hashlib.sha256(canonical).hexdigest()}),
                    encoding="utf-8")


class DecoderModelLoadTests(unittest.TestCase):
    def _fixture(self, directory, **changes):
        tokenizer = ByteTokenizer()
        config = {
            "schema": "alpha.neural-architecture.v1",
            "model_id": "alpha-test",
            "tokenizer_fingerprint": tokenizer.fingerprint,
            "vocab_size": tokenizer.vocab_size,
            "hidden_size": 4,
            "num_layers": 1,
            "num_heads": 2,
            "intermediate_size": 8,
            "max_sequence_length": 32,
        }
        config.update(changes)
        arch = Path(directory) / "architecture.json"
        checkpoint = Path(directory) / "checkpoint.json"
        arch.write_text(json.dumps(config), encoding="utf-8")
        write_checkpoint(checkpoint, config)
        return arch, checkpoint

    def test_loads_and_runs_local_forward(self):
        with tempfile.TemporaryDirectory() as directory:
            arch, checkpoint = self._fixture(directory)
            model = load_decoder_model(arch, checkpoint)
            logits = model.forward((257, 65, 66))
            self.assertEqual(logits.shape, (1, 3, 259))
            self.assertEqual(model.tokenizer.fingerprint, model.config["tokenizer_fingerprint"])

    def test_rejects_tokenizer_mismatch(self):
        with tempfile.TemporaryDirectory() as directory:
            arch, checkpoint = self._fixture(directory, tokenizer_fingerprint="0" * 64)
            with self.assertRaises(ModelLoadError):
                load_decoder_model(arch, checkpoint)

    def test_rejects_context_overflow(self):
        with tempfile.TemporaryDirectory() as directory:
            arch, checkpoint = self._fixture(directory)
            model = load_decoder_model(arch, checkpoint)
            with self.assertRaises(ModelLoadError):
                model.forward((65,) * 33)


if __name__ == "__main__":
    unittest.main()
