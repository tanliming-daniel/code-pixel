"""Persist one charge claim per unique video request, independently of model turns."""
import hashlib
import json

from ...pipeline import read
from ...state import write
from .context import fingerprint

PENDING = {"queued", "pending", "in_progress", "running"}


class Ledger:
    def __init__(self, out, provider, limits):
        self.root = out / "requests"
        self.provider = provider
        self.limits = limits
        self.endpoint = fingerprint([provider.url, provider.model])
        self.resuming = True

    def request(self, job, files):
        inputs = [(ext, hashlib.sha256(data).hexdigest()) for ext, data in files]
        request = dict(job=job, inputs=inputs, endpoint=self.endpoint)
        key = fingerprint(request)
        folder = self.root / job["shot"] / key
        path = folder / "task.json"
        if path.exists():
            return key
        existing = [read(p) for p in folder.parent.glob("*/task.json")]
        if any(r["status"] == "submission_unknown" for r in existing):
            raise ValueError("Unresolved submission for this shot; reconcile before retry")
        if (len(existing) >= self.limits.submissions or
                sum(r["seconds"] for r in existing) + job["seconds"] > self.limits.seconds):
            raise ValueError("Submission or requested-seconds budget exhausted")
        # Single worker per output directory. Claim survives loss of the POST response.
        folder.mkdir(parents=True, exist_ok=True)
        record = dict(status="submission_unknown", seconds=job["seconds"], endpoint=self.endpoint)
        with path.open("x", encoding="utf8") as f:
            json.dump(record, f)
        write(folder / "request.json", request)
        try:
            task = self.provider.submit(job, files)
            if not isinstance(task, str) or not task:
                raise ValueError("Missing provider ID")
        except (OSError, ValueError, KeyError, TypeError):
            return key
        write(path, dict(record, status="queued", id=task))
        return key

    def reconcile(self):
        """Poll old jobs too, even if their input versions have been superseded."""
        for path in self.root.glob("*/*/task.json"):
            task = read(path)
            if task["endpoint"] != self.endpoint:
                continue
            if self.resuming and task["status"] == "poll_error":
                task.update(status="pending", poll_errors=0)
            if task["status"] not in PENDING:
                continue
            try:
                status, data = self.provider.poll(task["id"])
                if status == "completed":
                    if not data or data[4:8] != b"ftyp":
                        raise ValueError("Not an MP4")
                    tmp = path.with_name("candidate.part")
                    tmp.write_bytes(data)
                    tmp.replace(path.with_name("candidate.mp4"))
                elif status not in PENDING and status != "failed":
                    raise ValueError("Unrecognized job status")
                write(path, dict(task, status=status, poll_errors=0))
            except (OSError, KeyError, ValueError, TypeError):
                errors = task.get("poll_errors", 0) + 1
                if errors >= 3:
                    task["status"] = "poll_error"
                write(path, dict(task, poll_errors=errors))
        self.resuming = False

    def result(self, shot, key):
        folder = self.root / shot / key
        return read(folder / "task.json"), folder / "candidate.mp4"
