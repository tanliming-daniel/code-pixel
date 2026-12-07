"""Loopback-only integration test; no external model or credentials."""
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase
from unittest.mock import patch

from code_pixel.agents.pixel.h3 import H3
from code_pixel.agents.pixel.worker import jobs, tick
from code_pixel.pipeline import read
from code_pixel.state import write


class HttpTest(TestCase):
    @patch.dict("os.environ", {"MINIMAX_H3_API_KEY": ""})
    def test_one_request_after_publication(self):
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
        tasks = list(jobs(read(example / "plan.json"), {}, None))
        with TemporaryDirectory() as tmp, HTTPServer(("127.0.0.1", 0), Handler) as http:
            thread = Thread(target=http.serve_forever, daemon=True)
            thread.start()
            try:
                client = H3(f"http://127.0.0.1:{http.server_port}")
                state = Path(tmp) / "state.json"
                out = Path(tmp) / "pixel"
                def step():
                    return tick(tasks, state, out, client)["S03"]
                self.assertEqual(step()["status"], "waiting")
                (Path(tmp) / "base.mp4").write_bytes(b"source-plate")
                write(state, {"code": {"S03": {"status": "ready", "version": "1",
                                               "artifacts": {"video": "base.mp4"}}}})
                self.assertEqual(step()["status"], "queued")
                self.assertEqual(step()["status"], "in_progress")
                done = step()
                self.assertEqual(done["status"], "completed")
                self.assertEqual(step(), done)
                self.assertEqual((out / done["video"]).read_bytes(), fake_video)
                self.assertEqual([c[0] for c in calls], [
                    "/v1/videos", "/v1/videos/local_001", "/v1/videos/local_001",
                    "/v1/videos/local_001/content"])
                self.assertIn(b"source-plate", calls[0][1])
            finally:
                http.shutdown()
                thread.join()
