"""Decision, recovery and integration checks. No remote API or video runtime required."""
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase
from unittest.mock import Mock, patch

from code_pixel.pipeline import read
from code_pixel.state import write
from code_pixel.agents.pixel import tools
from code_pixel.agents.pixel.agent import PixelAgent
from code_pixel.agents.pixel.context import intents
from code_pixel.agents.pixel.contracts import Limits, validate_action
from code_pixel.agents.pixel.models import ChatModel, ReplayModel
from code_pixel.agents.pixel.providers import ReplayVideo

EX = Path(__file__).parent / "example"
MP4 = b"0000ftypmp42"
GENERATE = dict(action="generate", input="reference", refs=["S03.video"], prompt="Add hands")
ACCEPT = dict(verdict="accept", issue="Edge contact and tail look consistent",
              evidence=["candidate@0.000", "base@0.000", "candidate@4.900", "base@4.900"])


def samples(path, label, times):
    return [(f"{label}@{t:.3f}", b"jpeg") for t in times]


class AgentTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.state = self.root / "state.json"
        self.out = self.root / "out"
        self.tasks = list(intents(read(EX / "agentic.json")))
        self.data = read(EX / "replay-state.json")
        (self.root / "v3").mkdir()
        (self.root / "v3/Code-03.mp4").write_bytes(MP4)
        write(self.state, self.data)
        self.provider = Mock(url="http://localhost", model="mock")
        self.provider.submit.return_value = "id1"
        self.provider.poll.return_value = ("completed", MP4)
        self.model = Mock(identity="multimodal")
        self.decision = Mock(return_value=GENERATE)
        self.review = Mock(return_value=ACCEPT)
        phases = {"decision": self.decision, "review": self.review}
        self.model.respond.side_effect = lambda prompt, ctx, images: phases[ctx["phase"]](prompt, ctx, images)
        for name, fn in (("frames", samples), ("duration", lambda p: 5.0)):
            mock = patch.object(tools, name, side_effect=fn)
            mock.start()
            self.addCleanup(mock.stop)

    def agent(self, limits=Limits()):
        return PixelAgent(self.state, self.out, self.model, self.provider, limits)

    def step(self, agent=None):
        return (agent or self.agent()).tick(self.tasks)["S03"]["status"]

    def test_existing_planner_without_prescribed_prompt(self):
        base = Path("examples/turntable")
        board, script = read(base / "storyboard.json"), read(base / "script.json")
        rows = [{"shot": s["id"], "choice": s["options"][0], "depends_on": s["depends_on"]}
                for s in board["shots"]]
        tasks = list(intents(rows, fps=60, board=board, script=script))
        self.assertEqual([t["shot"] for t in tasks], ["S02", "S03", "S06"])
        self.assertEqual(tasks[1]["start"], 720)
        self.assertEqual(tasks[1]["base"], "S03.video")
        self.assertEqual(tasks[1]["intent"], script["events"]["E03"])

    def test_wait_inspect_resume_and_accept(self):
        self.state.unlink()
        self.assertEqual(self.step(), "waiting")
        self.model.require_vision.assert_not_called()
        self.model.respond.assert_not_called()
        write(self.state, self.data)
        self.decision.side_effect = [dict(action="inspect", asset="S03.video", times=[0, 1]), GENERATE]
        self.assertEqual(self.step(), "submitted")
        self.assertEqual(len(self.decision.call_args.args[2]), 2)
        self.assertEqual(self.step(), "accepted")
        self.assertEqual(self.step(), "accepted")
        self.provider.submit.assert_called_once()
        self.review.assert_called_once()
        self.assertEqual([call.args[1]["phase"] for call in self.model.respond.call_args_list],
                         ["decision", "decision", "review"])

    def test_failed_inspection_can_be_revised(self):
        tools.frames.side_effect = ValueError("Missing sample")
        self.decision.side_effect = [dict(action="inspect", asset="S03.video", times=[1]),
                                          dict(action="stop", reason="Needs source check")]
        self.assertEqual(self.step(), "stopped")
        result = read(self.out / "pixel.json")["S03"]
        self.assertEqual(result["reason"], "Needs source check")
        self.assertNotIn("candidate", result)
        self.assertEqual(self.decision.call_args.args[1]["history"][-2],
                         {"inspection_error": "Missing sample"})
        self.provider.submit.assert_not_called()

    def test_required_image_can_be_selected_as_last_frame(self):
        self.tasks = list(intents(read(EX / "plan.json")))[:1]
        self.assertEqual(self.agent().tick(self.tasks)["S02"]["status"], "waiting")
        self.data["code"]["S04"] = dict(status="ready", version="1", artifacts={"first_frame": "end.png"})
        (self.root / "end.png").write_bytes(b"img")
        write(self.state, self.data)
        self.decision.return_value = dict(GENERATE, input="last", refs=["S04.first_frame"])
        result = self.agent().tick(self.tasks)
        self.assertEqual(result["S02"]["status"], "submitted")
        job, files = self.provider.submit.call_args.args
        self.assertEqual((job["input"], job["seconds"], files), ("last", 4, [(".png", b"img")]))

    def test_invalid_action_repaired_before_request(self):
        self.decision.side_effect = [dict(GENERATE, refs=["../../secret"]), GENERATE]
        self.assertEqual(self.step(), "submitted")
        self.provider.submit.assert_called_once()
        self.assertIn("invalid_action", self.decision.call_args.args[1]["history"][0])

    def test_invalid_loop_stops(self):
        self.decision.return_value = dict(GENERATE, input="text", refs=[])
        self.assertEqual(self.step(self.agent(Limits(turns=2))), "turn_limit")
        self.provider.submit.assert_not_called()

    def test_retry_budget_and_seed(self):
        self.review.return_value = dict(ACCEPT, verdict="retry")
        self.assertEqual([self.step() for _ in range(3)], ["submitted", "submitted", "budget_exhausted"])
        self.assertEqual([c.args[0]["seed"] for c in self.provider.submit.call_args_list], [42, 43])

    def test_budget_includes_older_revisions(self):
        self.assertEqual(self.step(), "submitted")
        self.data["code"]["S03"]["version"] = "new"
        write(self.state, self.data)
        (self.root / "v3/Code-03.mp4").write_bytes(MP4 + b"new")
        self.assertEqual(self.step(self.agent(Limits(seconds=5))), "blocked")
        self.provider.submit.assert_called_once()
        self.provider.poll.assert_called_once()

    def test_restart_after_recorded_submission(self):
        agent = self.agent()
        request = agent.ledger.request

        def interrupted(job, files):
            request(job, files)
            raise OSError("Process lost before session checkpoint")

        agent.ledger.request = interrupted
        self.assertEqual(self.step(agent), "error")
        self.assertEqual(self.step(), "submitted")
        self.assertEqual(self.step(), "accepted")
        self.provider.submit.assert_called_once()
        self.decision.assert_called_once()

    def test_bad_reference_blocked_before_submission(self):
        tools.duration.side_effect = lambda path: 1.0
        self.assertEqual(self.step(), "blocked")
        self.provider.submit.assert_not_called()

    def test_ambiguous_post_never_resubmitted(self):
        self.provider.submit.side_effect = TimeoutError()
        self.step()
        self.assertEqual(self.step(), "submission_unknown")
        self.assertEqual(self.step(), "submission_unknown")
        self.provider.submit.assert_called_once()

    def test_stale_result_never_published(self):
        def changed(*args):
            self.data["code"]["S03"]["version"] = "next"
            write(self.state, self.data)
            return ACCEPT
        self.review.side_effect = changed
        self.step()
        self.assertEqual(self.step(), "stale")
        self.assertNotIn("candidate", read(self.out / "pixel.json")["S03"])

    def test_no_ungrounded_acceptance(self):
        self.review.return_value = dict(ACCEPT, evidence=["candidate@99.0"])
        self.step()
        self.assertEqual(self.step(), "unverified")

    def test_no_acceptance_without_tail_comparison(self):
        self.review.return_value = dict(ACCEPT, evidence=["candidate@0.000", "base@0.000"])
        self.step()
        self.assertEqual(self.step(), "unverified")

    def test_restart_can_resume_polling_without_new_submission(self):
        self.provider.poll.side_effect = [TimeoutError(), TimeoutError(), TimeoutError(),
                                          ("completed", MP4)]
        agent = self.agent()
        self.assertEqual([self.step(agent) for _ in range(4)],
                         ["submitted", "queued", "queued", "poll_error"])
        self.assertEqual(self.step(), "accepted")
        self.provider.submit.assert_called_once()

    def test_text_only_model_blocked_before_generation(self):
        self.model.require_vision.side_effect = ValueError("Multi-image check failed")
        self.assertEqual(self.step(), "error")
        self.model.respond.assert_not_called()
        self.provider.submit.assert_not_called()

    def test_replay_stops_at_local_compositing(self):
        fixture = self.root / "replay.json"
        write(fixture, read(EX / "replay.json"))
        for version in ("v3", "v4"):
            (self.root / version).mkdir(exist_ok=True)
            (self.root / version / "hands.mp4").write_bytes(MP4)
        video = ReplayVideo(fixture)
        model = ReplayModel(video.records["shots"])
        agent = PixelAgent(self.state, self.out, model, video)
        self.assertEqual([self.step(agent) for _ in range(3)], ["submitted", "submitted", "needs_composite"])
        self.assertTrue(read(self.out / "pixel.json")["S03"]["simulated"])

    def test_wrong_input_mode(self):
        with self.assertRaises(ValueError):
            validate_action(dict(GENERATE, input="first"), {"S03.video": {"type": "video"}}, self.tasks[0])


class ChatTransportTests(TestCase):
    @patch.dict("os.environ", {"LLM_MODEL": "mock-vl", "LLM_BASE_URL": "http://localhost/v1"})
    @patch("code_pixel.agents.pixel.models.subprocess.run")
    @patch("code_pixel.agents.pixel.models.secrets.SystemRandom.sample", return_value=["red", "blue"])
    def test_multimodal_check(self, sample, run):
        run.return_value = Mock(returncode=0, stdout=b"jpeg")
        client = ChatModel()
        client.respond = Mock(return_value={"colors": ["blue", "red"]})
        with self.assertRaisesRegex(ValueError, "Multi-image"):
            client.require_vision()
        with self.assertRaisesRegex(ValueError, "restart"):
            client.require_vision()
        client.respond.assert_called_once()
        client = ChatModel()
        client.respond = Mock(return_value={"colors": ["red", "blue"]})
        client.require_vision()
        client.require_vision()
        client.respond.assert_called_once()
        self.assertEqual(len(client.respond.call_args.args[2]), 2)


    def test_text_and_image_chat_contract(self):
        calls = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                calls.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps({"choices": [{"message": {"content": json.dumps(GENERATE)}}]}).encode())

        with HTTPServer(("127.0.0.1", 0), Handler) as http:
            thread = Thread(target=http.serve_forever, daemon=True)
            thread.start()
            try:
                for model in ["mock-gpt-vision", "mock-qwen-vl"]:
                    env = {"LLM_BASE_URL": f"http://127.0.0.1:{http.server_port}/v1",
                           "LLM_MODEL": model, "LLM_API_KEY": ""}
                    with patch.dict("os.environ", env):
                        client = ChatModel()
                        self.assertEqual(client.respond("decision", {}, []), GENERATE)
                        self.assertEqual(client.respond("review", {}, [("test", b"jpeg")]), GENERATE)
                        self.assertEqual([body["model"] for _, body in calls[-2:]], [model, model])
                self.assertEqual(calls[0][0], "/v1/chat/completions")
                self.assertIsInstance(calls[0][1]["messages"][1]["content"], str)
                self.assertEqual(calls[1][1]["messages"][1]["content"][-1]["type"], "image_url")
            finally:
                http.shutdown()
                thread.join()
