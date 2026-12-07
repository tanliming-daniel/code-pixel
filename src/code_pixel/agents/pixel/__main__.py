import argparse
from pathlib import Path

from .cli import run


def main():
    cli = argparse.ArgumentParser(description="Pixel Agent uses one multimodal model for decisions and review")
    cli.add_argument("plan", type=Path)
    cli.add_argument("--bindings", type=Path)
    cli.add_argument("--fps", type=int)
    cli.add_argument("--state", type=Path, required=True)
    cli.add_argument("--out", type=Path, default=Path("runs/pixel"))
    cli.add_argument("--watch", action="store_true", help="Keep watching for new Code versions")
    cli.add_argument("--interval", type=float, default=5)
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--execute", action="store_true", help="Allow multimodal model and H3 requests")
    mode.add_argument("--replay", type=Path, help="Local scripted actions and MP4 candidates")
    cli.add_argument("--max-turns", type=int, default=6)
    cli.add_argument("--max-generations", type=int, default=2)
    cli.add_argument("--max-seconds", type=float, default=30)
    cli.add_argument("--timeout", type=float, default=1200)
    args = cli.parse_args()
    if args.interval < 1:
        cli.error("Polling interval must be at least one second")
    try:
        run(args)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    main()
