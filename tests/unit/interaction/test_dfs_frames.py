"""What the depth-first memory shows its chooser: the top goal frame."""

from __future__ import annotations

from connections.agent import AgentStatus, OnlineDFSAgent
from connections.environment.actions import ApplyAction, UndoAction
from connections.environment.dynamics import Dynamics
from connections.environment.rules import Start
from connections.environment.state import State
from connections.environment.tableau import Tableau
from connections.interaction import rollout
from connections.syntax.formula import Atom
from connections.problem.matrix import Clause, Literal, Matrix


def _lit(name: str, *, neg: bool = False) -> Literal:
    return Literal(atom=Atom(name), polarity=not neg)


def _matrix(*clauses: tuple[Literal, ...]) -> Matrix:
    return Matrix(tuple(Clause(literals) for literals in clauses))


def _started(matrix: Matrix) -> State:
    state = State(matrix=matrix, tableau=Tableau())
    start = Dynamics.apply_actions(state, state.fringe[0]).ordered()[0]
    return Dynamics.transition(state, start)


def _shown(state: State) -> list:
    shown = []

    def record(_state, actions):
        shown.extend(actions)
        return actions[0]

    OnlineDFSAgent(record)(state)
    return shown


def test_every_goal_of_the_top_frame_is_shown_in_program_order():
    state = _started(
        _matrix((_lit("p"), _lit("q")), (_lit("p", neg=True),), (_lit("q", neg=True),))
    )
    shown = _shown(state)
    goals = [a.goal_id for a in shown]
    assert len(set(goals)) == 2, "both goals of the start clause offer their extension"
    assert goals == sorted(goals, key=[g.goal_id for g in state.fringe].index)


def test_a_first_goal_with_nothing_left_puts_the_undo_first():
    state = _started(_matrix((_lit("p"), _lit("q")), (_lit("q", neg=True),)))
    shown = _shown(state)
    assert isinstance(shown[0], UndoAction), "p has no complement: backtrack first"
    assert any(isinstance(a, ApplyAction) for a in shown[1:]), "q is still shown"


def test_a_later_goal_with_nothing_left_puts_the_undo_last():
    state = _started(_matrix((_lit("p"), _lit("q")), (_lit("p", neg=True),)))
    shown = _shown(state)
    assert isinstance(shown[0], ApplyAction), "the first goal's choice comes first"
    assert isinstance(shown[-1], UndoAction), "q has no complement: backtrack last"


def test_the_first_chooser_reads_only_the_first_goal():
    state = _started(
        _matrix((_lit("p"), _lit("q")), (_lit("p", neg=True),), (_lit("q", neg=True),))
    )
    asked = []
    original = OnlineDFSAgent._candidates

    class Counting(OnlineDFSAgent):
        def _candidates(self, state, goal_id):
            asked.append(goal_id)
            return original(self, state, goal_id)

    Counting(lambda _state, actions: actions[0])(state)
    assert asked == [state.fringe[0].goal_id]


def test_any_goal_order_closes_the_tableau():
    """A chooser that always takes the last goal's choice still finds the proof."""
    matrix = _matrix(
        (_lit("p"), _lit("q"), _lit("r")),
        (_lit("p", neg=True),),
        (_lit("q", neg=True), _lit("s")),
        (_lit("s", neg=True),),
        (_lit("r", neg=True),),
    )
    state = State(matrix=matrix, tableau=Tableau())

    def last_apply(_state, actions):
        applies = [a for a in actions if isinstance(a, ApplyAction)]
        if any(isinstance(a.rule, Start) for a in applies):
            return applies[0]
        return applies[-1] if applies else actions[-1]

    result = rollout(state, OnlineDFSAgent(last_apply), step_limit=200)
    assert result.status is AgentStatus.CLOSED
    assert result.state.tableau.root.closed
