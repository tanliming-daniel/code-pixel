"""Offline replacement for provider side effects during replay."""
from .context import fingerprint
from ...pipeline import read


class ReplayVideo:
    simulated = True
    model = "offline-replay"

    def __init__(self, fixture):
        self.root = fixture.resolve().parent
        self.records = read(fixture)
        self.url = "replay:" + fingerprint([str(self.root), self.records])

    def submit(self, job, files):
        return job["shot"] + "-" + str(job["seed"])

    def poll(self, task):
        name = self.records["videos"].get(task)
        if not name:
            return "failed", None
        path = (self.root / name).resolve()
        if not path.is_relative_to(self.root) or path.suffix.lower() != ".mp4":
            raise ValueError("Invalid replay video")
        return "completed", path.read_bytes()
