"""The hindsight critic labels the tasks a failed search reached."""

from __future__ import annotations

from connections.agent import AgentOptions, OnlineDFSAgent
from connections.environment.state import State
from connections.environment.tableau import Tableau
from connections.problem.matrix import Clause, Matrix

from imitation.critic import ObservationContext
from imitation.performance import PerformanceRecipe

from goal_conditioned.critic import HindsightCritic

from test_extraction import apply, extend, lit, start


def recipe() -> PerformanceRecipe:
    return PerformanceRecipe(agent_class=OnlineDFSAgent, options=AgentOptions())


def failed_search_with_a_decision() -> State:
    """{P,S}, {-P,R}, {-P,T}, {-R}: under P the search chose {-P,R} over {-P,T}.

    S has no complement, so the commanded task fails; the sub-tableau under P
    closes, and replaying it faces the same two extensions of P.
    """

    matrix = Matrix(
        (
            Clause((lit("p"), lit("s"))),
            Clause((lit("p", neg=True), lit("r"))),
            Clause((lit("p", neg=True), lit("t"))),
            Clause((lit("r", neg=True),)),
        )
    )
    state = State(matrix=matrix, tableau=Tableau())
    p, _ = apply(state, state.tableau.root_goal_id, start(0))
    (r,) = apply(state, p, extend(1, 0))
    apply(state, r, extend(3, 0))
    assert not state.tableau.root.closed
    return state


def test_a_failed_search_yields_reached_examples_and_no_commanded_ones():
    critic = HindsightCritic(recipe=recipe())
    critic.observe(failed_search_with_a_decision(), ObservationContext("toy.p"))

    assert critic.commanded.feedback() == ()
    assert not critic.failures, critic.failures
    assert critic.reached, "the choice of {-P,R} at P is a decision"
    assert all(example.problem_path.startswith("toy.p#reached:") for example in critic.reached)
    assert all(example.proof_step_index != 1 for example in critic.reached), (
        "the artificial start decision is dropped"
    )
    assert critic.feedback() == tuple(critic.reached)


def test_a_reached_task_is_labelled_once():
    critic = HindsightCritic(recipe=recipe())
    state = failed_search_with_a_decision()
    critic.observe(state, ObservationContext("toy.p"))
    labelled = len(critic.reached)
    critic.observe(state, ObservationContext("toy.p"))
    critic.observe(failed_search_with_a_decision(), ObservationContext("toy.p"))
    assert len(critic.reached) == labelled
