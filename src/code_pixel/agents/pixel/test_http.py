"""Loopback-only integration test; no external model or credentials."""
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase
from unittest.mock import Mock, patch

from code_pixel.agents.pixel.h3 import H3
from code_pixel.agents.pixel.agent import PixelAgent
from code_pixel.agents.pixel.context import intents
from code_pixel.pipeline import read
from code_pixel.state import write


class HttpTest(TestCase):
    @patch.dict("os.environ", {"MINIMAX_H3_API_KEY": ""})
    @patch("code_pixel.agents.pixel.tools.duration", return_value=5)
    @patch("code_pixel.agents.pixel.tools.frames", side_effect=lambda p, label, ts: [
        (f"{label}@{t:.3f}", b"jpeg") for t in ts])
    def test_one_request_after_publication(self, frames, duration):
        calls = []
        fake_video = b"0000ftypmp42"

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply(self, data):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self):
                calls.append((self.path, self.rfile.read(int(self.headers["Content-Length"]))))
                self.reply(b'{"id":"local_001"}')

            def do_GET(self):
                calls.append((self.path, None))
                if self.path.endswith("/content"):
                    self.reply(fake_video)
                elif len(calls) == 2:
                    self.reply(b'{"status":"in_progress"}')
                else:
                    self.reply(b'{"status":"completed"}')

        example = Path(__file__).parent / "example"
        tasks = list(intents(read(example / "plan.json")))
        with TemporaryDirectory() as tmp, HTTPServer(("127.0.0.1", 0), Handler) as http:
            thread = Thread(target=http.serve_forever, daemon=True)
            thread.start()
            try:
                client = H3(f"http://127.0.0.1:{http.server_port}")
                state = Path(tmp) / "state.json"
                out = Path(tmp) / "pixel"
                model = Mock(identity="mock-vl")
                model.respond.side_effect = [
                    dict(action="generate", input="reference", refs=["S03.video"], prompt="Add hands"),
                    dict(verdict="accept", issue="Matched", evidence=["candidate@0.000", "base@0.000"]),
                ]
                agent = PixelAgent(state, out, model, client)

                def step():
                    return agent.tick(tasks)["S03"]

                self.assertEqual(step()["status"], "waiting")
                (Path(tmp) / "base.mp4").write_bytes(b"source-plate")
                write(state, {"code": {"S03": {"status": "ready", "version": "1",
                                               "artifacts": {"video": "base.mp4"}}}})
                self.assertEqual(step()["status"], "submitted")
                self.assertEqual(step()["status"], "in_progress")
                done = step()
                self.assertEqual(done["status"], "accepted")
                self.assertEqual(step(), done)
                self.assertEqual((out / done["candidate"]).read_bytes(), fake_video)
                self.assertEqual([c[0] for c in calls], [
                    "/v1/videos", "/v1/videos/local_001", "/v1/videos/local_001",
                    "/v1/videos/local_001/content"])
                self.assertIn(b"source-plate", calls[0][1])
            finally:
                http.shutdown()
                thread.join()
