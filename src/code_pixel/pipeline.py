"""Plan-only workflow. No network requests, model inference or media writes."""
import json
import subprocess
from dataclasses import asdict
from pathlib import Path

from .planning import plan
from .schemas import validate
from .state import write


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def revision():
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"], stderr=subprocess.DEVNULL, text=True
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def run(example, config, output, *, resume=False):
    folder = Path(output)
    if config["backend"] != "dry-run":
        raise ValueError("Only dry-run is available")
    sources = {k: read(Path(example) / f"{k}.json") for k in ("script", "storyboard", "assets")}
    script, board, assets = (sources[k] for k in ("script", "storyboard", "assets"))
    shots = validate(script, board, assets)
    decisions = plan(shots, assets, config["strategy"], config["budget"])
    snapshot = dict(config=config, inputs=sources, git_head=revision())
    if resume:
        if read(folder / "snapshot.json") != snapshot:
            raise ValueError("Inputs, revision or config changed. Use a new output directory.")
    else:
        folder.mkdir(parents=True, exist_ok=False)
        write(folder / "snapshot.json", snapshot)
    for name, data in sources.items():
        write(folder / f"{name}.json", data)
    write(folder / "config.json", dict(config, git_head=snapshot["git_head"]))
    records = []
    for shot, decision in zip(shots, decisions):
        record = dict(**asdict(decision), estimated_cost=decision.cost,
                      preserve=shot.preserve, depends_on=shot.depends_on,
                      versions={a: assets[a]["version"] for a in shot.assets},
                      alternatives=[asdict(o) for o in shot.options if o != decision.choice])
        records.append(record)
        write(folder / "shots" / shot.id / "plan.json", record)
    write(folder / "plans/000.json", records)
    write(folder / "trace.jsonl", [
        dict(event="planned", strategy=config["strategy"], **r) for r in records
    ], lines=True)
    metrics = {
        "status": "planned", "strategy": config["strategy"],
        "estimated_cost": sum(d.cost for d in decisions),
        "setup_cost": sum(d.setup for d in decisions),
        "generated_seconds": sum(d.choice.generated_frames for d in decisions) / board["fps"],
        "duration_seconds": script["duration_frames"] / board["fps"],
        "actual_cost": None, "visual_quality": None,
    }
    write(folder / "metrics.json", metrics)
    return metrics
