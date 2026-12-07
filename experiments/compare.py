"""Run all planning policies against the same fixture."""
import argparse
from pathlib import Path

from code_pixel.pipeline import read, run
from code_pixel.planning import STRATEGIES
from code_pixel.state import write


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("output", type=Path)
    cli.add_argument("--example", default="examples/turntable")
    cli.add_argument("--config", default="configs/default.json")
    args = cli.parse_args()
    config = read(args.config)
    args.output.mkdir(parents=True, exist_ok=False)
    summary = []
    for strategy in STRATEGIES:
        try:
            row = run(args.example, dict(config, strategy=strategy), args.output / strategy)
        except ValueError as exc:
            row = dict(strategy=strategy, status="rejected", reason=str(exc))
        summary.append(row)
        print(row)
    write(args.output / "summary.json", summary)


if __name__ == "__main__":
    main()
