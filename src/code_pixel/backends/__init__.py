"""Adapter boundaries for Blender, Three.js, video models and compositors."""
from typing import Protocol

from code_pixel.schemas import Decision, Result, Shot


class Renderer(Protocol):
    def render(self, shot: Shot, decision: Decision, assets: dict) -> Result: ...


class VideoGenerator(Protocol):
    def generate(self, shot: Shot, prompt: str, references: tuple[str, ...]) -> Result: ...


class Compositor(Protocol):
    def composite(self, shot: Shot, layers: tuple[Result, ...]) -> Result: ...

    def assemble(self, shots: tuple[Result, ...], fps: int) -> str: ...
