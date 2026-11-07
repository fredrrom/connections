"""A memoryless agent over the first goal that has actions."""

from __future__ import annotations

from connections.agent.base import Agent, AgentOptions, AgentStatus
from connections.agent.base import Chooser
from connections.environment.actions import Action
from connections.environment.dynamics import Dynamics
from connections.environment.state import State


class FirstGoalAgent(Agent):
    """Chooses among the actions of the first fringe goal that has any.

    No memory and no undo: the fringe is scanned in order and only the first
    goal with an admissible action is shown. This is not the paper's
    memoryless policy, which chooses over all of A(s) (``MarkovAgent``); it
    keeps runs made with it reproducible (the surface ``first-goal``, which
    was called ``markov`` until ``MarkovAgent`` took the whole surface).
    """

    def __init__(self, choose: Chooser, options: AgentOptions | None = None) -> None:
        super().__init__(options)
        self.choose = choose

    def __call__(self, state: State) -> Action | None:
        if state.tableau.root.closed:
            self.status = AgentStatus.CLOSED
            return None
        for goal in state.fringe:
            actions = Dynamics.apply_actions(
                state,
                goal,
                factorization=self.options.factorization,
                start=self.options.start,
                regularity=self.options.regularity,
            ).ordered()
            if actions:
                self.status = AgentStatus.SEARCHING
                return self.choose(state, actions)
        self.status = AgentStatus.GAVE_UP
        return None


__all__ = ["FirstGoalAgent"]
