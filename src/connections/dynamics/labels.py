"""The labels of the transitions: the inferences and their undos (D37).

A node is named by its path: the (clause, literal) positions of the matrix
from the root down, the root being the empty path. A goal has at most one
inference acting on it, so an inference is named by its goal and what it
uses, and a clause copy by the goal of the inference that attached it.
These names mean the same in every tableau over the matrix, so a label
fixes the step it names.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TypeAlias

Position: TypeAlias = tuple[int, int]
Path: TypeAlias = tuple[Position, ...]
ROOT: Path = ()


@dataclass(frozen=True, slots=True)
class Start:
    """Attach a copy of a start clause below the root."""

    clause: int

    @property
    def goal(self) -> Path:
        return ROOT


@dataclass(frozen=True, slots=True)
class Extension:
    """Attach a copy of ``clause`` below ``goal``, connecting its ``literal``."""

    goal: Path
    clause: int
    literal: int


@dataclass(frozen=True, slots=True)
class Reduction:
    """Close ``goal`` against a complementary ``ancestor``."""

    goal: Path
    ancestor: Path


@dataclass(frozen=True, slots=True)
class Factorization:
    """Close ``goal`` against a solved ``node`` with the same literal."""

    goal: Path
    node: Path


Inference: TypeAlias = Start | Extension | Reduction | Factorization


@dataclass(frozen=True, slots=True)
class Undo:
    """Remove ``inference`` from the tableau."""

    inference: Inference


Label: TypeAlias = Inference | Undo

__all__ = [
    "ROOT",
    "Extension",
    "Factorization",
    "Inference",
    "Label",
    "Path",
    "Position",
    "Reduction",
    "Start",
    "Undo",
]
