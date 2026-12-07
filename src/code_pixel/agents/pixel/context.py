"""Translate a frozen Planner plan or a standalone shot table into local intents."""
import hashlib
import json
import re

from ...pipeline import read


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def intents(plan, bindings=None, fps=None, board=None, script=None):
    if isinstance(plan, dict):
        fps, plan = plan["fps"], plan["shots"]
    if type(fps) is not int or fps < 1:
        raise ValueError("A positive fps is required")
    modes = {}
    for row in plan:
        key = row["shot"]
        mode = row["choice"]["mode"]
        if not re.fullmatch(r"S[0-9]+", key) or key in modes or mode not in ("code", "hybrid", "pixel"):
            raise ValueError(f"Invalid shot {key}")
        modes[key] = mode
    shots = {s["id"]: s for s in (board or {}).get("shots", [])}
    events = (script or {}).get("events", {})
    for row in plan:
        key = row["shot"]
        mode = modes[key]
        if mode == "code":
            continue
        meta = shots.get(key, {})
        spec = row.get("pixel", (bindings or {}).get(key, {}))
        if {"prompt", "input", "refs"}.intersection(spec):
            raise ValueError(f"{key}: specify intent and required/optional asset IDs instead of prompt/input/refs")
        base = spec.get("base", key + ".video") if mode == "hybrid" else None
        required = list(spec.get("required", []))
        optional = list(spec.get("optional", []))
        if base and base not in required:
            required.append(base)
        deps = row.get("depends_on", [])
        if any(d not in modes for d in deps):
            raise ValueError(f"Unknown dependency for {key}")
        for rid in required + optional:
            if not re.fullmatch(r"S[0-9]+\.[a-zA-Z0-9_-]+", rid) or modes.get(rid.split(".")[0]) not in ("code", "hybrid"):
                raise ValueError(f"Invalid Code reference {rid}")
        if mode == "hybrid" and not base:
            raise ValueError("Hybrid requires a base asset")
        if base and not base.startswith(key + "."):
            raise ValueError("Hybrid base must come from the same Code shot")
        if type(spec.get("seed", 42)) is not int:
            raise ValueError("Invalid seed")
        frames = row["choice"]["generated_frames"]
        if type(frames) is not int or not 0 < frames <= 15 * fps:
            raise ValueError("Expected 0 < generation duration <= 15 s")
        start = meta.get("start", row.get("start", 0))
        end = meta.get("end", row.get("end", start + frames))
        window = spec.get("edit_window", [start, start + frames])
        if (len(window) != 2 or any(type(n) is not int for n in [start, end, *window])
                or not 0 <= start <= window[0] < window[1] <= end):
            raise ValueError(f"Invalid timeline: {key}")
        description = spec.get("intent") or row.get("intent") or events.get(meta.get("event"))
        if not isinstance(description, str) or not description.strip():
            raise ValueError(f"Missing intent for {key}")
        yield dict(shot=key, mode=mode, intent=description, preserve=row.get("preserve", []),
                   camera=meta.get("camera", row.get("camera", "")), start=start, end=end,
                   edit_window=window, fps=fps, frames=frames, seconds=max(4, frames / fps),
                   required=required, optional=optional, base=base, seed=spec.get("seed", 42),
                   depends_on=[d for d in deps if modes[d] != "pixel"],
                   versions=row.get("versions", {}))


def snapshot(intent, state_file):
    state = read(state_file)["code"] if state_file.exists() else {}
    assets, paths, versions = {}, {}, {}
    for dep in intent["depends_on"]:
        item = state.get(dep, {})
        if item.get("status") != "ready" or not item.get("version"):
            status = "blocked" if item.get("status") == "failed" else "waiting"
            return dict(status=status, dependency=dep), {}
        versions[dep] = item["version"]
    root = state_file.parent.resolve()
    for rid in dict.fromkeys(intent["required"] + intent["optional"]):
        dep, role = rid.split(".")
        item = state.get(dep, {})
        name = item.get("artifacts", {}).get(role)
        path = (root / name).resolve() if name else None
        if path and not path.is_relative_to(root):
            raise ValueError("Asset outside state directory")
        if (item.get("status") != "ready" or not item.get("version")
                or not path or not path.is_file() or not path.stat().st_size):
            if rid not in intent["required"]:
                continue
            status = "blocked" if item.get("status") == "failed" else "waiting"
            return dict(status=status, dependency=rid), {}
        ext = path.suffix.lower()
        if ext not in (".mp4", ".mov", ".png", ".jpg", ".jpeg", ".webp"):
            raise ValueError(f"Unsupported media {rid}")
        stat = path.stat()
        kind = "video" if ext in (".mp4", ".mov") else "image"
        if rid == intent["base"] and kind != "video":
            raise ValueError("Hybrid base must be a video")
        assets[rid] = dict(type=kind, version=item["version"], size=stat.st_size,
                           modified=stat.st_mtime_ns, location=fingerprint(name))
        paths[rid] = path
    return dict(status="ready", versions=versions, assets=assets), paths
