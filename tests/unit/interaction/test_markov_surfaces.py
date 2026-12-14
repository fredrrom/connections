"""What the two memoryless agents show their chooser."""

from __future__ import annotations

from connections.agent import FirstGoalAgent, MarkovAgent
from connections.environment.actions import ApplyAction, UndoAction
from connections.environment.dynamics import Dynamics
from connections.environment.state import State
from connections.environment.tableau import Tableau
from connections.syntax.formula import Atom
from connections.problem.matrix import Clause, Literal, Matrix


def _lit(name: str, *, neg: bool = False) -> Literal:
    return Literal(atom=Atom(name), polarity=not neg)


def _after_start() -> State:
    """{P, Q} started, so the fringe holds two goals, each with an extension."""
    matrix = Matrix(
        (
            Clause((_lit("p"), _lit("q"))),
            Clause((_lit("p", neg=True),)),
            Clause((_lit("q", neg=True),)),
        )
    )
    state = State(matrix=matrix, tableau=Tableau())
    start = Dynamics.apply_actions(state, state.fringe[0]).ordered()[0]
    return Dynamics.transition(state, start)


def _shown(agent_class) -> list:
    shown = []

    def record(_state, actions):
        shown.extend(actions)
        return actions[0]

    agent_class(record)(_after_start())
    return shown


def test_the_markov_agent_shows_every_goal_and_the_undos():
    shown = _shown(MarkovAgent)
    goals = {a.goal_id for a in shown if isinstance(a, ApplyAction)}
    assert len(goals) == 2, "both open goals offer their extensions"
    assert any(isinstance(a, UndoAction) for a in shown), "backtracking is a candidate"


def test_the_first_goal_agent_shows_only_the_first_goal():
    shown = _shown(FirstGoalAgent)
    assert all(isinstance(a, ApplyAction) for a in shown), "no undo"
    assert len({a.goal_id for a in shown}) == 1
