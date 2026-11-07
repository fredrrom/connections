"""The memoryless agent: a chooser over the whole action surface A(s)."""

from __future__ import annotations

from connections.agent.base import Agent, AgentOptions, AgentStatus
from connections.agent.base import Chooser
from connections.environment.actions import Action, UndoAction
from connections.environment.dynamics import Dynamics
from connections.environment.state import State


class MarkovAgent(Agent):
    """Chooses among the whole surface A(s) with no memory at all.

    Every call sees the state fresh: no stack, no bounds, no record of what
    was tried. The candidates are every apply action of every fringe goal,
    in fringe and rule order, then one undo per standing rule application,
    newest first. Backtracking is a candidate like any other, which is what
    lets a learned chooser predict it. This is the paper's memoryless policy
    pi_markov, whose valid actions are all of A(s).
    """

    def __init__(self, choose: Chooser, options: AgentOptions | None = None) -> None:
        super().__init__(options)
        self.choose = choose

    def __call__(self, state: State) -> Action | None:
        if state.tableau.root.closed:
            self.status = AgentStatus.CLOSED
            return None
        apply_actions = tuple(
            action
            for goal in state.fringe
            for action in Dynamics.apply_actions(
                state,
                goal,
                factorization=self.options.factorization,
                start=self.options.start,
                regularity=self.options.regularity,
            ).ordered()
        )
        undo_actions = tuple(
            UndoAction(application_id)
            for application_id in sorted(state.tableau.rule_applications, reverse=True)
        )
        actions = apply_actions + undo_actions
        if not actions:
            self.status = AgentStatus.GAVE_UP
            return None
        self.status = AgentStatus.SEARCHING
        return self.choose(state, actions)


__all__ = ["MarkovAgent"]
