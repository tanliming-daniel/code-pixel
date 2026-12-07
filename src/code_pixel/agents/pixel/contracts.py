"""Pixel-local contracts. Only the host resolves media IDs and authorizes effects."""
from dataclasses import dataclass
from typing import Protocol


class MultimodalModel(Protocol):
    """One model handles both shot decisions and visual review."""
    identity: str

    def require_vision(self) -> None: ...

    def respond(self, instruction: str, context: dict, images: list[tuple[str, bytes]]) -> dict: ...


class VideoProvider(Protocol):
    url: str
    model: str

    def submit(self, job: dict, files: list[tuple[str, bytes]]) -> str: ...

    def poll(self, task: str) -> tuple[str, bytes | None]: ...


@dataclass(frozen=True)
class Limits:
    turns: int = 6
    submissions: int = 2
    seconds: float = 30

    def __post_init__(self):
        if not (1 <= self.turns <= 50 and 1 <= self.submissions <= 10 and 0 < self.seconds <= 150):
            raise ValueError("Invalid per-shot limits")


def validate_action(action, assets, intent):
    if not isinstance(action, dict):
        raise ValueError("Expected an action object")
    kind = action.get("action")
    fields = {"inspect": {"asset", "times"}, "generate": {"input", "refs", "prompt"},
              "stop": {"reason"}}
    if not isinstance(kind, str) or kind not in fields or set(action) != fields[kind] | {"action"}:
        raise ValueError("Unknown action or unexpected fields")
    if kind == "inspect":
        times = action["times"]
        if not isinstance(action["asset"], str) or action["asset"] not in assets:
            raise ValueError("Unknown inspection asset")
        if (not isinstance(times, list) or not 1 <= len(times) <= 6
                or any(type(t) not in (float, int) or not 0 <= t <= 15 for t in times)):
            raise ValueError("Expected one to six media timestamps")
    elif kind == "stop":
        if not isinstance(action["reason"], str) or not action["reason"].strip():
            raise ValueError("Missing stop reason")
    else:
        mode, refs = action["input"], action["refs"]
        counts = {"text": 0, "first": 1, "last": 1, "pair": 2}
        if (not isinstance(refs, list) or not isinstance(mode, str)
                or any(not isinstance(k, str) or k not in assets for k in refs)):
            raise ValueError("Use available asset IDs only")
        if mode == "reference":
            if not 1 <= len(refs) <= 12:
                raise ValueError("Invalid reference count")
        elif counts.get(mode) != len(refs):
            raise ValueError("Invalid mode or reference count")
        videos = sum(assets[k]["type"] == "video" for k in refs)
        if videos > 3 or len(refs) - videos > 9 or (videos and mode != "reference"):
            raise ValueError("Unsupported image/video combination")
        if intent["mode"] == "hybrid" and intent["base"] not in refs:
            raise ValueError("Hybrid editing requires the Code video")
        if not isinstance(action["prompt"], str) or not action["prompt"].strip():
            raise ValueError("Missing generation prompt")
    return action


def validate_review(value, labels):
    if not isinstance(value, dict) or set(value) != {"verdict", "issue", "evidence"}:
        raise ValueError("Expected verdict, issue and evidence")
    if value["verdict"] not in ("accept", "retry", "manual", "upstream", "composite"):
        raise ValueError("Invalid verdict")
    evidence = value["evidence"]
    if (not isinstance(value["issue"], str) or not value["issue"].strip()
            or not isinstance(evidence, list)
            or any(not isinstance(k, str) or k not in labels for k in evidence)
            or (value["verdict"] != "manual" and not any(k.startswith("candidate@") for k in evidence))):
        raise ValueError("Verdict requires a reason and observed candidate frame IDs")
    return value
