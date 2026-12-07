import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from code_pixel.agents.pixel.h3 import H3
from code_pixel.agents.pixel.worker import jobs, tick
from code_pixel.pipeline import read
from code_pixel.state import write

EX = Path(__file__).parent / "example"


class PixelTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.state = self.root / "state.json"
        self.data = read(EX / "state.json")
        self.tasks = list(jobs(read(EX / "plan.json"), {}, None))
        self.client = H3("http://localhost")
        self.client.request = Mock(return_value=b'{"id":"job1"}')
        self.out = self.root / "output"

    def step(self):
        write(self.state, self.data)
        before = self.state.read_bytes()
        result = tick(self.tasks, self.state, self.out, self.client)
        self.assertEqual(before, self.state.read_bytes())
        return result

    def asset(self, name):
        path = self.root / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(b"test media")

    def test_ready_transition_resume_and_invalidation(self):
        self.assertEqual(set(self.step()), {"S02", "S03"})
        self.client.request.assert_not_called()
        self.asset("S04/first.png")
        self.assertEqual(self.step()["S02"]["status"], "queued")
        payload = self.client.request.call_args.args[1]
        self.assertIn(b'name="input_reference"', payload)
        self.assertIn(b'"frame_indices": [-1]', payload)
        self.assertIn(b'"duration": 4', payload)
        self.client.request.side_effect = [b'{"status":"completed"}', b'0000ftypmp42']
        result = self.step()
        self.assertTrue((self.out / result["S02"]["video"]).exists())
        self.assertEqual(self.step(), result)
        self.assertEqual(self.client.request.call_count, 3)
        self.data["code"]["S04"]["version"] = "v2"
        self.client.request.side_effect = None
        self.assertEqual(self.step()["S02"]["status"], "queued")
        self.assertEqual(self.client.request.call_count, 4)

    def test_hybrid_waits_for_own_code_only(self):
        self.asset("S03/base.mp4")
        self.assertEqual(self.step()["S03"]["status"], "waiting")
        self.data["code"]["S03"]["status"] = "ready"
        self.assertEqual(self.step()["S03"]["status"], "queued")
        self.assertIn(b'name="input_references"', self.client.request.call_args.args[1])
        self.assertIn(b'"task": "ref2va"', self.client.request.call_args.args[1])

    def test_failed_input_and_uncertain_post(self):
        self.data["code"]["S03"]["status"] = "failed"
        self.asset("S04/first.png")
        self.client.request.side_effect = TimeoutError("unknown outcome")
        result = self.step()
        self.assertEqual(result["S03"]["status"], "blocked")
        self.assertEqual(self.step()["S02"]["status"], "submission_unknown")
        self.client.request.assert_called_once()

    def test_readonly_preview(self):
        self.asset("S04/first.png")
        write(self.state, self.data)
        self.assertEqual(tick(self.tasks, self.state, self.out)["S02"]["status"], "ready")
        self.assertFalse(self.out.exists())

    def test_invalid_references(self):
        plan = read(EX / "plan.json")
        plan["shots"][0]["pixel"]["refs"][0]["shot"] = "S02"
        with self.assertRaises(ValueError):
            list(jobs(plan, {}, None))
        self.data["code"]["S04"]["artifacts"]["first_frame"] = "../escape.png"
        self.assertEqual(self.step()["S02"]["status"], "error")

    def test_h3_modes(self):
        for mode, expected in (("first", [0]), ("last", [-1]), ("pair", [0, -1])):
            job = dict(self.tasks[0], input=mode)
            self.client.submit(job, [(".png", b"x")] * len(expected))
            data = self.client.request.call_args.args[1]
            self.assertIn(json.dumps(expected).encode(), data)
            self.assertEqual(data.count(b'filename='), len(expected))
        self.client.submit(dict(self.tasks[0], input="text"), [])
        self.assertIn(b'"t2va"', self.client.request.call_args.args[1])


if __name__ == "__main__":
    unittest.main()
