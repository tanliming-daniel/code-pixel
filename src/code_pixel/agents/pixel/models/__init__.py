"""Chat Completions transport and offline policy playback."""
import base64
import json
import os
import secrets
import subprocess
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from code_pixel.agents.pixel.context import fingerprint


class ChatModel:
    def __init__(self):
        base = os.environ.get("LLM_BASE_URL", "").rstrip("/")
        self.model = os.environ.get("LLM_MODEL", "")
        if not self.model or not urlsplit(base).hostname or urlsplit(base).scheme not in ("https", "http"):
            raise ValueError("Set LLM_BASE_URL and LLM_MODEL for a multimodal model")
        self.url = base + "/chat/completions"
        self.key = os.environ.get("LLM_API_KEY")
        self.identity = fingerprint([self.url, self.model])
        self._vision_checked = None

    def require_vision(self):
        """Check multi-image input once per live client, without uploading user media."""
        if self._vision_checked is True:
            return
        if self._vision_checked is False:
            raise ValueError("Multimodal check failed. Verify LLM_MODEL and restart.")
        # Avoid repeated billable probes across shots or watch ticks after an error.
        self._vision_checked = False
        palette = ["red", "blue", "green", "yellow"]
        colors = secrets.SystemRandom().sample(palette, 2)
        images = []
        for i, color in enumerate(colors):
            cmd = [os.getenv("FFMPEG", "ffmpeg"), "-nostdin", "-loglevel", "error",
                   "-f", "lavfi", "-i", f"color=c={color}:s=128x128", "-frames:v", "1",
                   "-f", "image2pipe", "-vcodec", "mjpeg", "-"]
            frame = subprocess.run(cmd, capture_output=True, timeout=15)
            if frame.returncode or not frame.stdout:
                raise ValueError("FFmpeg could not prepare the multimodal input check")
            images.append((f"image {i + 1}", frame.stdout))
        answer = self.respond('Identify the solid colors in order. Return only JSON '
                              '{"colors":["first","second"]} using lowercase names.',
                              {"choices": palette}, images)
        if answer != {"colors": colors}:
            raise ValueError("Multi-image check failed. LLM_MODEL must support visual input.")
        self._vision_checked = True

    def respond(self, instruction, context, images):
        text = json.dumps(context, ensure_ascii=False)
        content = text
        if images:
            content = [dict(type="text", text=text)]
            for label, data in images:
                url = "data:image/jpeg;base64," + base64.b64encode(data).decode()
                content.extend([dict(type="text", text=label), dict(type="image_url", image_url={"url": url})])
        body = {"model": self.model, "messages": [
            {"role": "system", "content": instruction}, {"role": "user", "content": content}]}
        headers = {"Content-Type": "application/json"}
        if self.key:
            headers["Authorization"] = "Bearer " + self.key
        with urlopen(Request(self.url, json.dumps(body).encode(), headers), timeout=90) as r:
            answer = json.load(r)["choices"][0]["message"]["content"]
        if not isinstance(answer, str):
            raise ValueError("Expected JSON text")
        return json.loads(answer.strip().removeprefix("```json").removesuffix("```"))


class ReplayModel:
    def require_vision(self):
        """Offline playback uses recorded observations."""

    def __init__(self, records):
        self.records = records
        self.identity = fingerprint(records)

    def respond(self, instruction, context, images):
        key = context["intent"]["shot"]
        values = self.records[key][context["phase"]]
        index = context["index"]
        if index >= len(values):
            raise ValueError("Replay exhausted")
        return values[index]
