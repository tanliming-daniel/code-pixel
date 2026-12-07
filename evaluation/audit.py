"""Independent consistency checks for the saved planning artifacts."""
import sys
from pathlib import Path

from code_pixel.pipeline import read
from code_pixel.schemas import validate


def audit(root):
    assets = read(root / "assets.json")
    board = read(root / "storyboard.json")
    shots = validate(read(root / "script.json"), board, assets)
    rows = read(root / "plans/000.json")
    metrics = read(root / "metrics.json")
    built, cost, frames = set(), 0, 0
    for shot, row, raw in zip(shots, rows, board["shots"], strict=True):
        choice = row["choice"]
        new = set(choice["builds"]) - built
        setup = sum(assets[a]["setup"] for a in new)
        if (shot.id != row["shot"] or set(row["new_assets"]) != new
                or setup != row["setup"] or row["estimated_cost"] != setup + choice["cost"]
                or choice not in raw["options"]):
            raise ValueError(f"Inconsistent plan for {shot.id}")
        cost += setup + choice["cost"]
        frames += choice["generated_frames"]
        built.update(new)
    if (cost != metrics["estimated_cost"] or cost > read(root / "config.json")["budget"]
            or frames / board["fps"] != metrics["generated_seconds"]):
        raise ValueError("Cost, budget or duration mismatch")


if __name__ == "__main__":
    audit(Path(sys.argv[1]))
    print("Plan audit passed")
