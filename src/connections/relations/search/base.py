"""What every search relation offers the search loop.

A search relation has an initial state for a matrix, the steps enabled at a
state, a way to make one, and a projection to the tableau (D35). -||- is the
search relation whose state is the tableau; DFS adds mu.
"""

from __future__ import annotations

from typing import Protocol, TypeVar

from connections.relations.proof.inferences import Step
from connections.relations.proof.tableau import Tableau

State = TypeVar("State")


class SearchRelation(Protocol[State]):
    def initial(self) -> State: ...

    def enabled(self, state: State, /) -> list[Step]: ...

    def step(self, state: State, step: Step, /) -> None: ...

    def tableau(self, state: State, /) -> Tableau: ...


__all__ = ["SearchRelation", "State"]
