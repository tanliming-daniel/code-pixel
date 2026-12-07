"""One pass reads one published Code snapshot. No writes to upstream state."""
import hashlib
import json
import re
from pathlib import Path

from ...state import write
from ...pipeline import read


def jobs(plan, bindings, fps):
    """Accept the existing plans/000.json or a standalone planner shot table."""
    if isinstance(plan, dict):
        fps, plan = plan["fps"], plan["shots"]
    if not isinstance(fps, int) or fps <= 0:
        raise ValueError("Invalid fps")
    modes = {}
    for row in plan:
        key = row["shot"]
        mode = row["choice"]["mode"]
        if (not re.fullmatch(r"S[0-9]+", key) or key in modes
                or mode not in ("code", "hybrid", "pixel")):
            raise ValueError(f"Invalid shot: {key}")
        modes[key] = mode
    for row in plan:
        key = row["shot"]
        if modes[key] == "code":
            continue
        spec = row.get("pixel", bindings.get(key))
        if not spec or not spec["prompt"].strip():
            raise ValueError(f"{key} needs a Pixel prompt and input specification")
        refs = spec.get("refs", [])
        kind = spec["input"]
        counts = {"text": 0, "first": 1, "last": 1, "pair": 2}
        if (kind != "reference" and counts.get(kind) != len(refs)) or (
                kind == "reference" and not 1 <= len(refs) <= 12):
            raise ValueError(f"{key}: invalid reference count or mode")
        # Narrative depends_on edges may refer to Pixel shots. Only Code producers
        # and explicit artifact bindings gate this auxiliary worker.
        deps = set()
        for dep in row.get("depends_on", []):
            if dep not in modes:
                raise ValueError(f"Unknown dependency: {dep}")
            if modes[dep] != "pixel":
                deps.add(dep)
        for ref in refs:
            dep = ref["shot"]
            if modes.get(dep) not in ("code", "hybrid") or not ref["artifact"]:
                raise ValueError(f"{key}: expected a Code artifact from {dep}")
            deps.add(dep)
        if modes[key] == "hybrid":
            deps.add(key)
        frames = row["choice"]["generated_frames"]
        if type(frames) is not int or not 0 < frames <= 15 * fps:
            raise ValueError(f"{key}: expected 0 < duration <= 15s")
        yield dict(shot=key, input=kind, prompt=spec["prompt"], refs=refs,
                   depends_on=sorted(deps), frames=frames, fps=fps,
                   seconds=max(4, frames / fps), seed=spec.get("seed", 42),
                   versions=row.get("versions", {}))


def resolve(job, state, root):
    versions, files = {}, []
    for dep in job["depends_on"]:
        entry = state.get(dep, {})
        if entry.get("status") == "failed":
            return {"status": "blocked", "dependency": dep}, []
        if entry.get("status") != "ready" or not entry.get("version"):
            return {"status": "waiting", "dependency": dep}, []
        versions[dep] = entry["version"]
    for ref in job["refs"]:
        source, role = ref["shot"], ref["artifact"]
        name = state[source].get("artifacts", {}).get(role)
        if not name:
            return {"status": "waiting", "dependency": source, "artifact": role}, []
        path = (root / name).resolve()
        if not path.is_relative_to(root.resolve()):
            raise ValueError("Asset outside shared state directory")
        suffix = path.suffix.lower()
        if suffix not in (".jpg", ".jpeg", ".png", ".webp") and not (
                job["input"] == "reference" and suffix in (".mp4", ".mov")):
            raise ValueError(f"Unsupported {job['input']} input: {suffix}")
        if not path.is_file() or not path.stat().st_size:
            return {"status": "waiting", "dependency": source, "artifact": role}, []
        files.append((suffix, path.read_bytes()))
    return {"status": "ready", "versions": versions}, files


def advance(job, ready, files, out, client):
    inputs = [(ext, hashlib.sha256(data).hexdigest()) for ext, data in files]
    signature = [job, ready, inputs, client.url, client.model]
    digest = hashlib.sha256(json.dumps(signature, sort_keys=True).encode()).hexdigest()
    folder = out / job["shot"] / digest
    ledger, video = folder / "task.json", folder / "video.mp4"
    folder.mkdir(parents=True, exist_ok=True)
    if not ledger.exists():
        # Exclusive claim before POST: a lost response must never trigger a second charge.
        with ledger.open("x", encoding="utf8") as f:
            json.dump({"status": "submission_unknown"}, f)
        write(folder / "request.json", dict(job=job, sources=ready, hashes=inputs, model=client.model))
        task = client.submit(job, files)
        record = {"status": "queued", "id": task}
        write(ledger, record)
        return record
    record = read(ledger)
    if record["status"] in ("submission_unknown", "failed"):
        return record
    if record["status"] == "completed" and video.is_file() and video.stat().st_size:
        return record
    status, data = client.poll(record["id"])
    record = {"id": record["id"], "status": status}
    if status == "completed":
        temp = video.with_suffix(".part")
        temp.write_bytes(data)
        temp.replace(video)
        record["video"] = video.relative_to(out).as_posix()
    write(ledger, record)
    return record


def tick(tasks, state_file: Path, out: Path, client=None):
    state = read(state_file)["code"] if state_file.exists() else {}
    results = {}
    for job in tasks:
        try:
            ready, files = resolve(job, state, state_file.parent)
            if client and ready["status"] == "ready":
                ready = advance(job, ready, files, out, client)
        except (OSError, ValueError, KeyError) as exc:
            ready = {"status": "error", "reason": str(exc)}
        results[job["shot"]] = ready
    if client:
        write(out / "pixel.json", results)
    return results
