"""Launch NEON DEPTHS."""
from __future__ import annotations

import argparse
import sys

from game import __version__
from game.core.data import CONTENT
from game.core.rng import parse_seed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="neon-depths",
        description="NEON DEPTHS — a deterministic truecolor terminal roguelike.",
    )
    parser.add_argument("--seed", metavar="SEED",
                        help="explicit seed: an integer, 0x hex, or any text to hash")
    parser.add_argument("--daily", action="store_true",
                        help="use the shared daily seed")
    parser.add_argument("--class", dest="class_id", metavar="CLASS",
                        choices=sorted(CONTENT.classes),
                        help="class for an immediately started run")
    parser.add_argument("--colorblind", action="store_true",
                        help="use the colourblind-safe palette")
    parser.add_argument("--version", action="version", version=f"NEON DEPTHS {__version__}")
    args = parser.parse_args(argv)

    seed = None
    if args.seed is not None:
        try:
            seed = int(args.seed, 0)
        except ValueError:
            seed = parse_seed(args.seed)

    if not sys.stdin.isatty():
        # Textual can still run headless in tests; a person piping output should
        # get a useful diagnosis rather than a hung alternate screen.
        print("NEON DEPTHS needs an interactive terminal. Use run.sh from a TTY.",
              file=sys.stderr)
        return 2

    from game.ui.app import run
    run(seed=seed, class_id=args.class_id, daily=args.daily,
        colorblind=args.colorblind)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
