"""The surfaces a decision is shown on: which candidates an agent offers.

A surface is an agent memory under a profile's options. ``id`` is
iterative deepening, ``dfs`` the same search without the depth gate, and
``all`` the memoryless agent over the whole surface A(s), undo included.
For one state the candidate sets nest, id within dfs within all, so ``all``
is the strictest test of what a network can tell apart.
"""

from __future__ import annotations

from dataclasses import replace

from connections.agent import (
    Agent,
    AgentOptions,
    Chooser,
    OnlineDFSAgent,
    OnlineIDAgent,
)
from imitation.performance import AllActionsMarkovAgent

SURFACES: tuple[str, ...] = ("id", "dfs", "all")


def surface_agent(
    surface: str,
    choose: Chooser,
    options: AgentOptions,
    *,
    initial_depth: int,
) -> Agent:
    """The agent that shows ``surface``'s candidates to ``choose``.

    ``initial_depth`` matters only to ``id``. Replay sets it to cover the
    proof, since the decisions are conditioned on the shown candidates, not
    on how deep the search was allowed to look; ``imitation`` does the same.
    """

    if surface == "id":
        return OnlineIDAgent(choose, replace(options, initial_depth=initial_depth))
    if surface == "dfs":
        return OnlineDFSAgent(choose, options)
    if surface == "all":
        return AllActionsMarkovAgent(choose, options)
    raise ValueError(f"unknown surface {surface!r}; expected one of {SURFACES}")


__all__ = ["SURFACES", "surface_agent"]
