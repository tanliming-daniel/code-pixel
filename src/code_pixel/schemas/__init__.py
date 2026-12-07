"""Contracts for shot planning. Time intervals are half-open, in frames."""
from dataclasses import dataclass
from enum import Enum
import re


class Mode(str, Enum):
    CODE = "code"
    PIXEL = "pixel"
    HYBRID = "hybrid"


@dataclass(frozen=True)
class Option:
    mode: Mode
    cost: int
    builds: tuple[str, ...]
    generated_frames: int


@dataclass(frozen=True)
class Shot:
    id: str
    start: int
    end: int
    event: str
    camera: str
    assets: tuple[str, ...]
    depends_on: tuple[str, ...]
    preserve: tuple[str, ...]
    options: tuple[Option, ...]


@dataclass(frozen=True)
class Decision:
    shot: str
    choice: Option
    new_assets: tuple[str, ...]
    setup: int

    @property
    def cost(self):
        return self.setup + self.choice.cost


@dataclass(frozen=True)
class Review:
    passed: bool
    issues: tuple[str, ...] = ()


@dataclass(frozen=True)
class Result:
    shot: str
    artifact: str
    actual_cost: int
    observations: dict


def count(value, name):
    if type(value) is not int or value < 0:
        raise ValueError(f"{name} must be a nonnegative integer")
    return value


def validate(script, board, assets):
    if not count(board["fps"], "fps") or not board["shots"]:
        raise ValueError("Expected positive fps and nonempty storyboard")
    for name, asset in assets.items():
        count(asset["setup"], name)
        if not asset["version"]:
            raise ValueError(f"Missing asset version: {name}")
    shots, seen, events = [], set(), set()
    cursor = 0
    for row in board["shots"]:
        key = row["id"]
        if not re.fullmatch(r"S[0-9]+", key) or key in seen:
            raise ValueError(f"Invalid or repeated shot: {key}")
        start, end = (count(row[k], k) for k in ("start", "end"))
        if start != cursor or end <= start:
            raise ValueError(f"Timeline gap, overlap or empty shot: {key}")
        if not set(row["depends_on"]) <= seen or not set(row["assets"]) <= assets.keys():
            raise ValueError(f"Invalid dependency or asset: {key}")
        if row["event"] not in script["events"]:
            raise ValueError(f"Unknown event: {key}")
        options = []
        for raw in row["options"]:
            mode = Mode(raw["mode"])
            builds = tuple(raw["builds"])
            frames = count(raw["generated_frames"], key)
            if not set(builds) <= set(row["assets"]) or len(builds) != len(set(builds)):
                raise ValueError(f"Invalid asset requirements: {key}")
            if (frames > end - start or (mode == Mode.CODE) != (frames == 0)
                    or (mode == Mode.PIXEL and frames != end - start)):
                raise ValueError(f"Inconsistent generated duration: {key}")
            options.append(Option(mode, count(raw["cost"], key), builds, frames))
        if not options or len({o.mode for o in options}) != len(options):
            raise ValueError(f"Missing or duplicate mode: {key}")
        shots.append(Shot(key, start, end, row["event"], row["camera"],
                          tuple(row["assets"]), tuple(row["depends_on"]),
                          tuple(row["preserve"]), tuple(options)))
        seen.add(key)
        events.add(row["event"])
        cursor = end
    if cursor != count(script["duration_frames"], "duration") or events != script["events"].keys():
        raise ValueError("Storyboard duration or event coverage differs from script")
    return tuple(shots)
