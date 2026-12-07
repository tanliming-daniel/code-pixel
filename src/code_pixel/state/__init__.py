"""Dependency propagation and atomic run snapshots."""
import json
from pathlib import Path
from tempfile import NamedTemporaryFile


def affected(shots, changed_assets):
    impacted = set()
    for shot in shots:
        if changed_assets.intersection(shot.assets) or impacted.intersection(shot.depends_on):
            impacted.add(shot.id)
    return impacted


def write(path: Path, data, *, lines=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", dir=path.parent, delete=False, encoding="utf-8") as f:
        if lines:
            for item in data:
                f.write(json.dumps(item, ensure_ascii=False) + "\n")
        else:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
    Path(f.name).replace(path)
