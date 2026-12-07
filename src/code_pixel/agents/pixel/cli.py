"""Explicit opt-in CLI, isolated from the legacy fixed-binding command."""
import json
import os
import shutil
import time

from ...pipeline import read
from .agent import PixelAgent
from .context import intents, snapshot
from .contracts import Limits
from .h3 import H3
from .ledger import PENDING
from .models import ChatModel, ReplayModel
from .providers import ReplayVideo


def run(args, plan, fps):
    board, script = None, None
    if isinstance(plan, list):
        root = args.plan.parent.parent
        if (root / "storyboard.json").exists():
            board = read(root / "storyboard.json")
        if (root / "script.json").exists():
            script = read(root / "script.json")
    tasks = list(intents(plan, read(args.bindings) if args.bindings else {}, fps, board, script))
    limits = Limits(args.max_turns, args.max_generations, args.max_seconds)
    agent = None
    if (args.execute or args.replay) and not shutil.which(os.getenv("FFMPEG", "ffmpeg")):
        raise ValueError("Set FFMPEG to the executable path for media checks and review")
    if args.replay:
        provider = ReplayVideo(args.replay)
        brain = ReplayModel(provider.records["shots"])
        agent = PixelAgent(args.state, args.out / "replay", brain, provider, brain, limits)
    elif args.execute:
        brain = ChatModel("LLM", vision=args.vision)
        reviewer = ChatModel("VLM", vision=True) if os.getenv("VLM_MODEL") else None
        provider = H3(os.getenv("MINIMAX_H3_BASE_URL", ""),
                      os.getenv("MINIMAX_H3_MODEL", "/root/nas/models/MiniMax-H3"))
        agent = PixelAgent(args.state, args.out / "agentic", brain, provider, reviewer, limits)
    previous = None
    started = time.monotonic()
    while True:
        if agent is None:
            report = {t["shot"]: snapshot(t, args.state)[0] for t in tasks}
        else:
            report = agent.tick(tasks)
        if report != previous:
            print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)
            previous = report
        if not args.watch:
            statuses = {r["status"] for r in report.values()}
            if not statuses.intersection(PENDING | {"submitted", "stale"}):
                if statuses - {"ready", "waiting", "accepted", "needs_composite", "needs_source", "fallback"}:
                    raise SystemExit(1)
                return
            if time.monotonic() - started >= args.timeout:
                raise SystemExit("Timed out. Re-run with the same output directory to resume.")
        time.sleep(.01 if args.replay and not args.watch else args.interval)
