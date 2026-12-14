"""Steps back to states: a recorded search made again, step by step."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from connections.relations.proof.inferences import Step
from connections.relations.search.base import SearchRelation


def replay(relation: SearchRelation[Any], steps: Iterable[Step]) -> Any:
    """The state a sequence of steps reaches from the initial state.

    The search relations are deterministic, so this is the state the search
    that recorded the steps reached.
    """

    state = relation.initial()
    for step in steps:
        relation.step(state, step)
    return state


__all__ = ["replay"]
