"""The contract every site parser follows.

A parser module exposes `parse(html: str) -> list[Model]`. It must be pure: no network,
no file access, no hardcoded data. It should raise (rather than guess) when the page
does not have the structure it expects, so breakage is loud.
"""

from collections.abc import Sequence
from typing import Protocol

from pydantic import BaseModel


class Parser(Protocol):
    def __call__(self, html: str) -> Sequence[BaseModel]: ...


class ParseError(ValueError):
    """The page is missing structure the parser relies on."""
