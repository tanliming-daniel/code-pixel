import argparse
import json
import os
from pathlib import Path
import time

from ...pipeline import read
from .worker import jobs, tick
from .h3 import H3


def main():
    cli = argparse.ArgumentParser(description="Consume Code artifacts for optional Pixel generation")
    cli.add_argument("plan", type=Path)
    cli.add_argument("--bindings", type=Path)
    cli.add_argument("--fps", type=int)
    cli.add_argument("--state", type=Path, required=True)
    cli.add_argument("--out", type=Path, default=Path("runs/pixel"))
    cli.add_argument("--execute", action="store_true", help="Allow real H3 requests")
    cli.add_argument("--watch", action="store_true", help="Keep watching for new Code versions")
    cli.add_argument("--interval", type=float, default=5)
    cli.add_argument("--strategy", choices=("fixed", "agentic"), default="fixed")
    cli.add_argument("--vision", action="store_true", help="Allow inspection images for LLM")
    cli.add_argument("--replay", type=Path, help="Local scripted actions and MP4 candidates")
    cli.add_argument("--max-turns", type=int, default=6)
    cli.add_argument("--max-generations", type=int, default=2)
    cli.add_argument("--max-seconds", type=float, default=30)
    cli.add_argument("--timeout", type=float, default=1200)
    args = cli.parse_args()
    if args.replay and (args.execute or args.strategy != "agentic"):
        cli.error("--replay requires --strategy agentic without --execute")
    if args.interval < 1:
        cli.error("Polling interval must be at least one second")
    fps = args.fps
    plan = read(args.plan)
    if isinstance(plan, list) and fps is None:
        fps = read(args.plan.parent.parent / "storyboard.json")["fps"]
    if args.strategy == "agentic":
        from .cli import run
        try:
            return run(args, plan, fps)
        except (ValueError, KeyError, TypeError, OSError) as exc:
            cli.error(str(exc))
    tasks = list(jobs(plan, read(args.bindings) if args.bindings else {}, fps))
    client = H3(os.environ.get("MINIMAX_H3_BASE_URL", ""),
                os.environ.get("MINIMAX_H3_MODEL", "/root/nas/models/MiniMax-H3")) if args.execute else None
    previous = None
    while True:
        report = tick(tasks, args.state, args.out, client)
        if report != previous:
            print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)
            previous = report
        statuses = {item["status"] for item in report.values()}
        if not args.watch and (not client or not statuses.intersection({"queued", "pending", "running", "in_progress"})):
            if statuses & {"failed", "error", "submission_unknown", "blocked"}:
                raise SystemExit(1)
            break
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
