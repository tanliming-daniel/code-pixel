import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from code_pixel.pipeline import run, read
from code_pixel.planning import plan
from code_pixel.schemas import validate
from code_pixel.state import affected
from evaluation.audit import audit

EXAMPLE = Path("examples/turntable")


class FrameworkTests(unittest.TestCase):
    def setUp(self):
        self.script = read(EXAMPLE / "script.json")
        self.assets = read(EXAMPLE / "assets.json")
        self.board = read(EXAMPLE / "storyboard.json")
        self.shots = self.validate()
        self.config = read("configs/default.json")
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name) / "trial"

    def validate(self):
        return validate(self.script, self.board, self.assets)

    def test_future_reuse_changes_first_decision(self):
        def first(shots):
            return plan(shots, self.assets, "global", 100)[0].choice.mode
        self.assertEqual(first(self.shots[:1]), "pixel")
        self.assertEqual(first(self.shots), "code")
        greedy = plan(self.shots, self.assets, "greedy", 100)
        self.assertEqual(greedy[0].choice.mode, "pixel")
        self.assertEqual(sum(d.cost for d in greedy), 59)

    def test_budget_and_reuse(self):
        for strategy in ("fixed", "global"):
            result = plan(self.shots, self.assets, strategy, 42)
            self.assertEqual(sum(d.setup for d in result), 15)
            self.assertEqual(sum(d.cost for d in result), 42)
            with self.assertRaises(ValueError):
                plan(self.shots, self.assets, strategy, 41)

    def test_invalid_timeline_and_references(self):
        for field, bad in (("id", "S01"), ("start", 0), ("assets", ["bad"]),
                           ("depends_on", ["S03"]), ("options", [])):
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.board = read(EXAMPLE / "storyboard.json")
                self.board["shots"][1][field] = bad
                self.validate()

    def test_dependency_propagation(self):
        self.assertEqual(affected(self.shots, {"listener"}),
                         {"S02", "S03", "S04", "S05", "S06", "S07", "S08"})

    def test_resume_rebuilds_without_duplicate_trace(self):
        metrics = run(EXAMPLE, self.config, self.out)
        self.assertIsNone(metrics["actual_cost"])
        self.assertEqual(metrics["generated_seconds"], 13)
        audit(self.out)
        with self.assertRaises(FileExistsError):
            run(EXAMPLE, self.config, self.out)
        with self.assertRaises(ValueError):
            run(EXAMPLE, dict(self.config, seed=99), self.out, resume=True)
        run(EXAMPLE, self.config, self.out, resume=True)
        trace = (self.out / "trace.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual([json.loads(x)["shot"] for x in trace], [s.id for s in self.shots])

    def test_corrupt_cost_detected(self):
        run(EXAMPLE, self.config, self.out)
        path = self.out / "plans/000.json"
        rows = read(path)
        rows[1]["setup"] += 1
        path.write_text(json.dumps(rows), encoding="utf-8")
        with self.assertRaises(ValueError):
            audit(self.out)

    def test_no_partial_output_on_failure(self):
        for config in (dict(self.config, budget=1), dict(self.config, backend="live")):
            with self.assertRaises(ValueError):
                run(EXAMPLE, config, self.out)
            self.assertFalse(self.out.exists())
