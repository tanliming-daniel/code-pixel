"""Bounded decision loop with checkpointed observations and deferred generation."""
from dataclasses import asdict
from pathlib import Path
from subprocess import TimeoutExpired

from ...pipeline import read
from ...state import write
from . import tools
from .context import fingerprint, snapshot
from .contracts import DecisionModel, Limits, VideoProvider, validate_action
from .ledger import Ledger, PENDING
from .policy import DECIDE, REVIEW
from .review import review


class PixelAgent:
    def __init__(self, state: Path, out: Path, brain: DecisionModel,
                 provider: VideoProvider, reviewer: DecisionModel | None = None,
                 limits=Limits()):
        self.state, self.out = state, out
        self.brain, self.reviewer, self.limits = brain, reviewer, limits
        self.ledger = Ledger(out, provider, limits)
        self.policy = fingerprint([brain.identity, getattr(reviewer, "identity", None),
                                   self.ledger.endpoint, DECIDE, REVIEW, asdict(limits)])

    def tick(self, tasks):
        self.ledger.reconcile()
        report = {}
        tasks = list(tasks)
        for intent in tasks:
            try:
                ready, paths = snapshot(intent, self.state)
                if ready["status"] != "ready":
                    result = ready
                else:
                    result = self.run(intent, ready, paths)
                    result = dict(result, sources=ready)
            except (OSError, ValueError, KeyError, TypeError, IndexError, TimeoutExpired) as exc:
                result = {"status": "error", "reason": str(exc)}
            report[intent["shot"]] = result
        # A later shot may spend minutes in model calls. Recheck all sources at publication.
        for intent in tasks:
            shot = intent["shot"]
            sources = report[shot].get("sources")
            if sources:
                try:
                    if snapshot(intent, self.state)[0] != sources:
                        report[shot] = dict(status="stale", sources=sources)
                except (OSError, ValueError, KeyError, TypeError) as exc:
                    report[shot] = dict(status="stale", reason=str(exc))
            if getattr(self.ledger.provider, "simulated", False) is True:
                report[shot]["simulated"] = True
        write(self.out / "pixel.json", report)
        return report

    def run(self, intent, ready, paths):
        shot = intent["shot"]
        revision = fingerprint([intent, ready, self.policy])
        folder = self.out / "sessions" / shot / revision
        path = folder / "checkpoint.json"
        if path.exists():
            session = read(path)
        else:
            session = dict(intent=intent, inputs=ready, turns=0, attempts=[], history=[])
            write(path, session)
        history = session["history"]

        def finish(status, **details):
            session["result"] = dict(status=status, **details)
            write(path, session)
            return session["result"]

        if session.get("result", {}).get("candidate"):
            artifact = self.out / session["result"]["candidate"]
            if not artifact.is_file() or not artifact.stat().st_size:
                return {"status": "unverified", "reason": "Cached candidate missing"}
        while "result" not in session:
            if "pending" in session:
                key = session["pending"]
                task, video = self.ledger.result(shot, key)
                status = task["status"]
                if status in PENDING or status in ("submission_unknown", "poll_error"):
                    return dict(status=status, request=key)
                if status != "completed":
                    return finish("failed", request=key)
                candidate = video.relative_to(self.out).as_posix()
                if not video.is_file():
                    return finish("unverified", reason="Downloaded candidate missing")
                try:
                    finding = review(self.reviewer, intent, paths, video,
                                     len(session["attempts"]) - 1, session["prompt"])
                except (OSError, ValueError, KeyError, IndexError, TypeError, TimeoutExpired) as exc:
                    return finish("unverified", candidate=candidate, reason=str(exc))
                history.append(dict(review=finding, candidate=candidate))
                del session["pending"]
                verdict = finding["verdict"]
                if verdict != "retry":
                    status = {"accept": "accepted", "manual": "unverified",
                              "composite": "needs_composite", "upstream": "needs_source"}[verdict]
                    return finish(status, candidate=candidate, review=finding)
                if len(session["attempts"]) >= self.limits.submissions:
                    return finish("budget_exhausted", candidate=candidate, review=finding)
                write(path, session)
            if "prepared" in session:
                action = session["prepared"]
                try:
                    tools.check_references(action["refs"], ready["assets"], paths)
                except (ValueError, OSError, TimeoutExpired) as exc:
                    return finish("blocked", reason=str(exc))
                files = [(paths[rid].suffix.lower(), paths[rid].read_bytes()) for rid in action["refs"]]
                if snapshot(intent, self.state)[0] != ready:
                    return {"status": "stale"}
                job = dict(shot=shot, input=action["input"], prompt=action["prompt"],
                           seconds=intent["seconds"], seed=intent["seed"] + len(session["attempts"]))
                try:
                    key = self.ledger.request(job, files)
                except ValueError as exc:
                    return finish("blocked", reason=str(exc))
                del session["prepared"]
                session["attempts"].append(key)
                session.update(pending=key, prompt=action["prompt"])
                write(path, session)
                return dict(status="submitted", request=key)
            if session["turns"] >= self.limits.turns:
                return finish("turn_limit")
            if snapshot(intent, self.state)[0] != ready:
                return {"status": "stale"}
            images = []
            if session.get("inspection") and getattr(self.brain, "vision", False):
                item = session["inspection"]
                try:
                    images = tools.frames(paths[item["asset"]], item["asset"], item["times"])
                except (OSError, ValueError, TimeoutExpired) as exc:
                    del session["inspection"]
                    history.append({"inspection_error": str(exc)})
            context = dict(phase="decision", intent=intent, assets=ready["assets"],
                           index=session["turns"], limits=asdict(self.limits),
                           attempts=len(session["attempts"]), history=history,
                           vision=getattr(self.brain, "vision", False))
            session["turns"] += 1
            write(path, session)
            try:
                action = validate_action(self.brain.respond(DECIDE, context, images),
                                         ready["assets"], intent)
            except (ValueError, KeyError, IndexError, TypeError) as exc:
                history.append({"invalid_action": str(exc)})
                write(path, session)
                continue
            history.append({"action": action})
            if action["action"] == "stop":
                return finish("fallback" if intent["base"] else "manual", reason=action["reason"])
            if action["action"] == "inspect":
                rid = action["asset"]
                media = paths[rid]
                try:
                    if ready["assets"][rid]["type"] == "video":
                        seconds = tools.duration(media)
                        if any(t >= seconds for t in action["times"]):
                            raise ValueError("Timestamp exceeds media duration")
                    else:
                        seconds = None
                        if action["times"] != [0]:
                            raise ValueError("Still images use timestamp 0")
                    session["inspection"] = action
                    history.append(dict(asset=rid, seconds=seconds, times=action["times"],
                                        visual=getattr(self.brain, "vision", False)))
                except (OSError, ValueError, TimeoutExpired) as exc:
                    history.append({"inspection_error": str(exc)})
                write(path, session)
                continue
            session["prepared"] = action
            write(path, session)
        return session["result"]
