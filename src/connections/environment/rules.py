from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, TypeAlias

from connections.problem.matrix import Clause
from connections.constraints import ConstraintDelta

FactorizationMode: TypeAlias = Literal["equal", "unify"]

# How regularity, no literal occurring twice on a branch, is enforced.
# "leancop": as leanCoP does, when a goal is acted on, the goal and its open
#   siblings must differ from the literals on its active path under the
#   current substitution; nothing is rechecked when later bindings arrive.
# "path": as in Otten's connection calculus, the goal literals on every branch
#   stay pairwise distinct under every later substitution.
# "branch": as in Letz and Stenz, every literal on every branch stays
#   distinct, the connected literal of each extension included.
RegularityMode: TypeAlias = Literal["leancop", "path", "branch"]


@dataclass(frozen=True, slots=True)
class Start:
    clause: Clause
    constraint_delta: ConstraintDelta = field(default_factory=ConstraintDelta)
    clause_idx: int | None = None
    instance_id: int | None = None


@dataclass(frozen=True, slots=True)
class Factorization:
    source_goal_id: int
    mode: FactorizationMode = "unify"
    constraint_delta: ConstraintDelta = field(default_factory=ConstraintDelta)


@dataclass(frozen=True, slots=True)
class Reduction:
    source_goal_id: int
    constraint_delta: ConstraintDelta = field(default_factory=ConstraintDelta)


@dataclass(frozen=True, slots=True)
class Extension:
    lit_idx: int
    clause: Clause
    constraint_delta: ConstraintDelta = field(default_factory=ConstraintDelta)
    clause_idx: int | None = None
    instance_id: int | None = None


Rule: TypeAlias = Start | Factorization | Reduction | Extension


__all__ = [
    "Extension",
    "Factorization",
    "FactorizationMode",
    "Reduction",
    "RegularityMode",
    "Rule",
    "Start",
]
