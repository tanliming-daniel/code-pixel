"""Multipart client for the self-hosted MiniMax-H3 deployment."""
import json
import mimetypes
import os
import re
import uuid
from urllib.request import Request, urlopen
from urllib.parse import urlsplit


class H3:
    def __init__(self, url, model="/root/nas/models/MiniMax-H3"):
        if urlsplit(url).scheme not in ("http", "https") or not urlsplit(url).hostname:
            raise ValueError("Set MINIMAX_H3_BASE_URL to the deployment URL")
        self.url = url.rstrip("/")
        self.model = model

    def request(self, path, body=None, content_type=None):
        headers = {}
        if content_type:
            headers["Content-Type"] = content_type
        if key := os.getenv("MINIMAX_H3_API_KEY"):
            headers["Authorization"] = f"Bearer {key}"
        with urlopen(Request(self.url + "/v1/videos" + path, body, headers), timeout=120) as r:
            return r.read()

    def submit(self, job, files):
        mode = job["input"]
        extra = {"task": {"text": "t2va", "reference": "ref2va",
                          "first": "fl2va", "last": "fl2va", "pair": "fl2va"}[mode],
                 "duration": job["seconds"]}
        if mode in ("first", "last", "pair"):
            extra["frame_indices"] = {"first": [0], "last": [-1], "pair": [0, -1]}[mode]
        fields = {"model": self.model, "prompt": job["prompt"], "aspect_ratio": "16:9",
                  "seed": str(job.get("seed", 42)), "extra_params": json.dumps(extra)}
        boundary = uuid.uuid4().hex
        chunks = []
        for key, value in fields.items():
            chunks.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode())
        field = "input_reference" if mode in ("first", "last") else "input_references"
        for i, (suffix, data) in enumerate(files):
            mime = mimetypes.guess_type("asset" + suffix)[0] or "application/octet-stream"
            chunks.extend([f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; '
                           f'filename="ref{i}{suffix}"\r\nContent-Type: {mime}\r\n\r\n'.encode(),
                           data, b"\r\n"])
        chunks.append(f"--{boundary}--\r\n".encode())
        response = self.request("", b"".join(chunks), f"multipart/form-data; boundary={boundary}")
        return json.loads(response)["id"]

    def poll(self, task):
        if not re.fullmatch(r"[A-Za-z0-9_-]+", task):
            raise ValueError("Invalid task ID")
        info = json.loads(self.request("/" + task))
        if info["status"] != "completed":
            return info["status"], None
        data = self.request("/" + task + "/content")
        if data[4:8] != b"ftyp":
            raise ValueError("Expected MP4 response")
        return "completed", data
