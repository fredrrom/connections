"""The performance element: choosers for connections' agents.

A learned agent is a different chooser. ``ModelChooser`` preprocesses the
candidates it is shown, asks the model for an index, and returns that
candidate -- composed into ``MarkovAgent``, ``OnlineDFSAgent`` or
``OnlineIDAgent`` it makes each of them a learned performance element
without subclassing. ``MarkovAgent`` shows the whole surface A(s), undo
included, for the memoryless policy that can learn to backtrack.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from typing import Protocol

from connections.agent import Agent, AgentOptions, Chooser, MarkovAgent
from connections.environment.actions import Action
from connections.environment.state import State

from imitation.representation.preprocess import GraphPreprocessor
from imitation.representation.schema import GraphInput


class ActionModel(Protocol):
    """Scores one decision: a graph input in, an index into its rows out."""

    def __call__(self, model_input: GraphInput) -> int: ...


@dataclass(frozen=True, slots=True)
class ModelChooser:
    """A learned chooser: preprocess the shown candidates, index back.

    A singleton candidate list short-circuits without a model call -- the
    search agents hand the chooser forced moves, backtracks among them, and
    a forced move carries no decision. An index outside the shown list is an
    error, never wrapped: the model's label space is exactly what it was
    shown.
    """

    preprocess: GraphPreprocessor
    model: ActionModel

    def __call__(self, state: State, actions: Sequence[Action]) -> Action:
        if len(actions) == 1:
            return actions[0]
        index = self.model(self.preprocess(state, actions))
        if not 0 <= index < len(actions):
            raise IndexError(
                f"model chose index {index} among {len(actions)} candidates"
            )
        return actions[index]


# The whole-surface agent lived here as ``AllActionsMarkovAgent`` until it
# moved to connections as ``MarkovAgent``. The alias keeps pickled recipes
# loading. The surface key keeps the old name, so datasets recorded on this
# surface stay compatible, and the narrow agent's old key (``MarkovAgent``,
# now ``FirstGoalAgent``) can never match it.
AllActionsMarkovAgent = MarkovAgent
_SURFACE_NAMES: dict[object, str] = {MarkovAgent: "AllActionsMarkovAgent"}


@dataclass(frozen=True, slots=True)
class PerformanceRecipe:
    """The single source of truth for the action surface.

    Acting, replay and pickled strategies all build their agents here, from
    the same agent class, options and preprocessor -- which is the whole
    label-space-consistency argument: the chooser interface is where
    candidates are shown, and every side shows them the same way.
    ``surface_key`` names that surface; datasets refuse to mix keys.
    ``initial_depth`` stays out of the key because replay normalizes it to
    cover the proof, and the contract is conditioned on the shown list, not
    on how deep the search was allowed to look.
    """

    agent_class: Callable[..., Agent]
    options: AgentOptions = AgentOptions()
    preprocess: GraphPreprocessor = GraphPreprocessor()

    def __post_init__(self) -> None:
        if self.options.start != self.preprocess.start:
            raise ValueError(
                "the agent's start mode and the preprocessor's must agree: "
                f"{self.options.start!r} != {self.preprocess.start!r}"
            )

    def with_chooser(
        self, choose: Chooser, *, initial_depth: int | None = None
    ) -> Agent:
        options = self.options
        if initial_depth is not None:
            options = replace(options, initial_depth=initial_depth)
        return self.agent_class(choose, options)

    def surface_key(self) -> str:
        options = self.options
        return "/".join(
            (
                _SURFACE_NAMES.get(
                    self.agent_class,
                    getattr(self.agent_class, "__qualname__", repr(self.agent_class)),
                ),
                f"cut={options.cut}",
                f"scut={options.scut}",
                f"comp={options.comp}",
                f"backtrack={options.backtrack}",
                f"factorization={options.factorization}",
                f"regularity={options.regularity}",
                f"start={options.start}",
                f"{self.preprocess.name}.v{self.preprocess.version}",
            )
        )


__all__ = [
    "ActionModel",
    "AllActionsMarkovAgent",
    "ModelChooser",
    "PerformanceRecipe",
]
