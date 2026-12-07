"""Model-facing interfaces. The fixture pipeline loads approved inputs directly."""
from typing import Protocol

from code_pixel.schemas import Result, Review, Shot


class Writer(Protocol):
    def write(self, brief: str) -> dict: ...


class Director(Protocol):
    def storyboard(self, script: dict, assets: dict) -> dict: ...


class Reviewer(Protocol):
    def review(self, shot: Shot, result: Result, history: tuple[Result, ...]) -> Review: ...
