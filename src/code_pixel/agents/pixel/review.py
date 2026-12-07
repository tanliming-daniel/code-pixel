"""Collect grounded observations separately from the decision model."""
from . import tools
from .contracts import validate_review
from .policy import REVIEW


def review(model, intent, paths, video, attempt, prompt):
    seconds = tools.duration(video)
    if abs(seconds - intent["seconds"]) > 0.35:
        return dict(verdict="manual", issue="Duration mismatch", evidence=[], seconds=seconds)
    if model is None:
        return dict(verdict="manual", issue="No visual reviewer", evidence=[], seconds=seconds)
    start, end = [(n - intent["start"]) / intent["fps"] for n in intent["edit_window"]]
    # Sample the actual edit window more densely than the protected tail.
    end = min(end, seconds)
    if end <= start:
        return dict(verdict="manual", issue="Edit window outside candidate", evidence=[])
    tail = min(seconds, intent["seconds"]) - .1
    times = sorted({round(min(t, seconds - .1), 3) for t in
                    [0, start, *(start + (end-start)*i/6 for i in range(1, 6)),
                     max(start, end - .08), (end + tail) / 2, tail, seconds - .1]})
    images = tools.frames(video, "candidate", times)
    if intent["base"]:
        source = paths[intent["base"]]
        last = tools.duration(source) - .1
        images += tools.frames(source, "base", [t for t in times if t <= last])
    labels = [k for k, _ in images]
    context = dict(intent=intent, phase="review", index=attempt, frames=labels, prompt=prompt,
                   seconds=seconds)
    result = validate_review(model.respond(REVIEW, context, images), labels)
    if result["verdict"] == "accept" and intent["base"]:
        evidence = set(result["evidence"])
        paired = [t for t in times if f"candidate@{t:.3f}" in evidence
                  and f"base@{t:.3f}" in evidence]
        if not any(start <= t < end for t in paired) or (end < tail and not any(t >= end for t in paired)):
            raise ValueError("Acceptance requires paired edit and protected-tail evidence")
    return dict(result, seconds=seconds, sampled=labels)
