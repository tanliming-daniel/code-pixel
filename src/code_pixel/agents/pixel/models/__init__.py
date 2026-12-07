"""Chat Completions transport and offline policy playback."""
import base64
import json
import os
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from code_pixel.agents.pixel.context import fingerprint


class ChatModel:
    def __init__(self, prefix, *, vision):
        base = os.environ.get(prefix + "_BASE_URL", "").rstrip("/")
        self.model = os.environ.get(prefix + "_MODEL", "")
        if not self.model or not urlsplit(base).hostname or urlsplit(base).scheme not in ("https", "http"):
            raise ValueError(f"Set {prefix}_BASE_URL and {prefix}_MODEL")
        self.url = base + "/chat/completions"
        self.key = os.environ.get(prefix + "_API_KEY")
        self.vision = vision
        self.identity = fingerprint([self.url, self.model, vision])

    def respond(self, instruction, context, images):
        text = json.dumps(context, ensure_ascii=False)
        content = text
        if images:
            if not self.vision:
                raise ValueError("This model does not accept images")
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
    vision = True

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
