import argparse
import json
from pathlib import Path

from .pipeline import read, run
from .planning import STRATEGIES


def main():
    cli = argparse.ArgumentParser(description="Plan a fixed storyboard offline")
    cli.add_argument("--example", type=Path, default=Path("examples/turntable"))
    cli.add_argument("--config", type=Path, default=Path("configs/default.json"))
    cli.add_argument("--output", type=Path, required=True)
    cli.add_argument("--strategy", choices=STRATEGIES)
    cli.add_argument("--budget", type=int)
    cli.add_argument("--resume", action="store_true", help="Rebuild the same plan from matching inputs")
    args = cli.parse_args()
    try:
        config = read(args.config)
        for key in ("strategy", "budget"):
            if getattr(args, key) is not None:
                config[key] = getattr(args, key)
        metrics = run(args.example, config, args.output, resume=args.resume)
    except (KeyError, ValueError, TypeError, OSError) as exc:
        cli.error(str(exc))
    print(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    main()
