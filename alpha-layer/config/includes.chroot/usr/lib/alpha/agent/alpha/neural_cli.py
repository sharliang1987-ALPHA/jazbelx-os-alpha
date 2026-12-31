"""Command-line lifecycle for ALPHA's independently trained neural model.

Examples:
  alpha-neural train --corpus train.txt --checkpoint model.pt
  alpha-neural evaluate --corpus heldout.txt --checkpoint model.pt
  alpha-neural generate --checkpoint model.pt --prompt "ALPHA:"
"""
from __future__ import annotations

import argparse
import json
import sys

from .neural_core import NeuralConfig, NeuralCoreError, evaluate, generate, load_checkpoint, train


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="alpha-neural", description="ALPHA neural model lifecycle")
    commands = parser.add_subparsers(dest="command", required=True)

    training = commands.add_parser("train", help="train a new ALPHA model from a UTF-8 corpus")
    training.add_argument("--corpus", required=True)
    training.add_argument("--checkpoint", required=True)
    training.add_argument("--steps", type=int, default=100)
    training.add_argument("--batch-size", type=int, default=8)
    training.add_argument("--learning-rate", type=float, default=3e-4)
    training.add_argument("--seed", type=int, default=7)
    training.add_argument("--device", default="cpu")
    training.add_argument("--context-length", type=int, default=128)
    training.add_argument("--width", type=int, default=128)
    training.add_argument("--layers", type=int, default=2)
    training.add_argument("--heads", type=int, default=4)

    scoring = commands.add_parser("evaluate", help="score a checkpoint on a held-out corpus")
    scoring.add_argument("--corpus", required=True)
    scoring.add_argument("--checkpoint", required=True)
    scoring.add_argument("--device", default="cpu")

    sampling = commands.add_parser("generate", help="generate text using ALPHA checkpoint weights")
    sampling.add_argument("--checkpoint", required=True)
    sampling.add_argument("--prompt", required=True)
    sampling.add_argument("--max-new-tokens", type=int, default=128)
    sampling.add_argument("--temperature", type=float, default=0.8)
    sampling.add_argument("--device", default="cpu")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "train":
            config = NeuralConfig(
                context_length=args.context_length,
                width=args.width,
                layers=args.layers,
                heads=args.heads,
            )
            result = train(
                args.corpus, args.checkpoint, config=config, steps=args.steps,
                batch_size=args.batch_size, learning_rate=args.learning_rate,
                seed=args.seed, device=args.device,
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
        elif args.command == "evaluate":
            model, _ = load_checkpoint(args.checkpoint, device=args.device)
            print(json.dumps(evaluate(model, args.corpus, device=args.device), indent=2))
        else:
            model, _ = load_checkpoint(args.checkpoint, device=args.device)
            print(generate(
                model, args.prompt, max_new_tokens=args.max_new_tokens,
                temperature=args.temperature,
            ))
        return 0
    except (NeuralCoreError, OSError) as exc:
        print(f"alpha-neural: error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
