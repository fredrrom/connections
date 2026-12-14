"""The critic replays closed tableaux; failures indict the surface."""

from __future__ import annotations

import pytest

from connections.agent import AgentOptions, MarkovAgent, OnlineDFSAgent, OnlineIDAgent
from connections.environment.actions import ApplyAction
from connections.environment.dynamics import Dynamics
from connections.environment.state import State
from connections.environment.tableau import Tableau
from connections.interaction.rollout import rollout
from connections.interaction.run import Problem, build_state
from connections.interaction.strategy import MatrixOptions
from connections.syntax.formula import Atom, Function, Variable
from connections.problem.matrix import Clause, Literal, Matrix

from conftest import first

from imitation.critic import (
    ObservationContext,
    ProofCloningCritic,
    ProofReplayError,
    proof_identities,
    replay_proof,
)
from imitation.learning import trainer
from imitation.learning.trainer import SupervisedLearner, TrainingConfig
from imitation.performance import PerformanceRecipe
from imitation.records import choicepoint_key, weighted
from imitation.representation.schema import ACTION_KINDS

_KIND = {name: index for index, name in enumerate(ACTION_KINDS)}


def _lit(name: str, *args: str, neg: bool = False) -> Literal:
    terms = tuple(
        Variable(arg) if arg[:1].isupper() else Function(arg) for arg in args
    )
    return Literal(atom=Atom(name, terms), polarity=not neg)


def _closed_state(matrix: Matrix) -> State:
    state = State(matrix=matrix, tableau=Tableau())
    agent = OnlineDFSAgent(first)
    steps = 0
    while not state.tableau.root.closed:
        action = agent(state)
        assert isinstance(action, ApplyAction)
        Dynamics.transition(state, action)
        steps += 1
        assert steps < 20
    return state


def _dfs_recipe(**options: object) -> PerformanceRecipe:
    return PerformanceRecipe(
        agent_class=OnlineDFSAgent,
        options=AgentOptions(**options),  # type: ignore[arg-type]
    )


def test_a_fully_forced_proof_replays_and_yields_no_training_signal():
    matrix = Matrix(
        (
            Clause((_lit("p"),)),
            Clause((_lit("p", neg=True), _lit("q"))),
            Clause((_lit("q", neg=True), _lit("r"))),
            Clause((_lit("r", neg=True),)),
        )
    )
    choices = replay_proof(recipe=_dfs_recipe(), closed_state=_closed_state(matrix))
    assert choices == (), "forced moves carry no decision, so nothing is recorded"


def test_sibling_goals_are_one_decision_taken_in_proof_order():
    """The goals of a clause copy are shown together, so which to close
    first is a decision; replay takes the order the proof was made in."""
    matrix = Matrix(
        (
            Clause((_lit("p"),)),
            Clause((_lit("p", neg=True), _lit("q"), _lit("r"))),
            Clause((_lit("q", neg=True),)),
            Clause((_lit("r", neg=True),)),
        )
    )
    choices = replay_proof(recipe=_dfs_recipe(), closed_state=_closed_state(matrix))
    assert len(choices) == 1, "q and r are open together once, then r is forced"
    (choice,) = choices
    assert choice.model_input.metadata["action_count"] == 2
    assert choice.chosen_index == 0, "the first chooser closed q first"


def test_a_reduction_step_replays_as_the_chosen_candidate():
    matrix = Matrix(
        (
            Clause((_lit("p"),)),
            Clause((_lit("p", neg=True), _lit("p", neg=True))),
        )
    )
    choices = replay_proof(recipe=_dfs_recipe(), closed_state=_closed_state(matrix))

    assert choices, "the proof passes at least one real decision"
    kinds = [
        choice.model_input.actions[choice.chosen_index][0] for choice in choices
    ]
    assert _KIND["reduction"] in kinds
    assert [c.trajectory_step_index for c in choices] == list(
        range(1, len(choices) + 1)
    )


def test_a_factorization_step_replays_as_the_chosen_candidate():
    matrix = Matrix(
        (
            Clause((_lit("p"), _lit("p"))),
            Clause((_lit("p", neg=True),)),
        )
    )
    choices = replay_proof(recipe=_dfs_recipe(), closed_state=_closed_state(matrix))

    kinds = [
        choice.model_input.actions[choice.chosen_index][0] for choice in choices
    ]
    assert _KIND["factorization"] in kinds


def test_a_surface_that_hides_the_proof_action_fails_the_replay():
    matrix = Matrix(
        (
            Clause((_lit("p"), _lit("p"))),
            Clause((_lit("p", neg=True),)),
        )
    )
    closed_state = _closed_state(matrix)

    with pytest.raises(ProofReplayError):
        replay_proof(
            recipe=_dfs_recipe(factorization="equal"),
            closed_state=closed_state,
        )


def test_the_wide_surface_shows_backtracks_alongside_the_proof_path():
    matrix = Matrix(
        (
            Clause((_lit("p"),)),
            Clause((_lit("p", neg=True), _lit("q"))),
            Clause((_lit("q", neg=True),)),
        )
    )
    recipe = PerformanceRecipe(agent_class=MarkovAgent)
    choices = replay_proof(recipe=recipe, closed_state=_closed_state(matrix))

    assert choices, "undo candidates make later steps real decisions"
    assert all(
        choice.model_input.actions[choice.chosen_index][0] != _KIND["backtrack"]
        for choice in choices
    ), "the proof path never chooses a backtrack"
    assert any(
        row[0] == _KIND["backtrack"]
        for choice in choices
        for row in choice.model_input.actions
    ), "backtrack candidates appear in the shown lists"


def test_the_replay_follows_the_order_in_which_the_proof_was_made():
    # The proof closes the right goal p(X) while X is free, and then the left
    # goal q(X), which binds X to a. Taken left to right, p(X) would already
    # read p(a) below p(a) when reached, and regularity would leave it no
    # candidates.
    x, y = Variable("X"), Variable("Y")
    matrix = Matrix(
        (
            Clause((_lit("p", "a"),)),
            Clause(
                (_lit("p", "a", neg=True), _lit("q", "X"), _lit("p", "X")),
                free_variables=(x,),
            ),
            Clause((_lit("p", "Y", neg=True),), free_variables=(y,)),
            Clause((_lit("q", "a", neg=True),)),
        )
    )
    state = State(matrix=matrix, tableau=Tableau())
    _apply_clause(state, state.tableau.root_goal_id, clause_idx=0)
    (top,) = _children(state, state.tableau.root_goal_id)
    _apply_clause(state, top, clause_idx=1)
    left, right = _children(state, top)
    _apply_clause(state, right, clause_idx=2)
    _apply_clause(state, left, clause_idx=3)
    assert state.tableau.root.closed

    recipe = PerformanceRecipe(agent_class=MarkovAgent)
    choices = replay_proof(recipe=recipe, closed_state=state)

    assert [choice.proof_step_index for choice in choices] == [2, 4, 3]


def _two_orders_of_one_proof() -> tuple[State, State]:
    """One closed tableau made in two orders: q before r, and r before q."""

    matrix = Matrix(
        (
            Clause((_lit("p"),)),
            Clause((_lit("p", neg=True), _lit("q"), _lit("r"))),
            Clause((_lit("q", neg=True),)),
            Clause((_lit("r", neg=True),)),
        )
    )
    states = []
    for q_first in (True, False):
        state = State(matrix=matrix, tableau=Tableau())
        _apply_clause(state, state.tableau.root_goal_id, clause_idx=0)
        (top,) = _children(state, state.tableau.root_goal_id)
        _apply_clause(state, top, clause_idx=1)
        q, r = _children(state, top)
        steps = ((q, 2), (r, 3)) if q_first else ((r, 3), (q, 2))
        for goal_id, clause_idx in steps:
            _apply_clause(state, goal_id, clause_idx=clause_idx)
        assert state.tableau.root.closed
        states.append(state)
    return states[0], states[1]


def _wide_critic(*states: State) -> ProofCloningCritic:
    critic = ProofCloningCritic(
        recipe=PerformanceRecipe(agent_class=MarkovAgent)
    )
    for state in states:
        critic.observe(state, ObservationContext(problem_path="two_orders.p"))
    return critic


def test_two_orders_of_one_tableau_are_one_proof_with_two_trajectories():
    q_first, r_first = _two_orders_of_one_proof()
    q_trajectory, q_proof = proof_identities(q_first)
    r_trajectory, r_proof = proof_identities(r_first)
    assert q_proof == r_proof
    assert q_trajectory != r_trajectory


def test_the_critic_replays_each_proof_trajectory_once():
    q_first, r_first = _two_orders_of_one_proof()
    once = len(_wide_critic(q_first).feedback())
    assert once, "undo candidates make the proof's steps real decisions"
    assert len(_wide_critic(q_first, q_first).feedback()) == once
    assert len(_wide_critic(q_first, r_first).feedback()) > once


def test_two_orders_split_their_proof_where_they_diverge():
    critic = _wide_critic(*_two_orders_of_one_proof())
    by_choicepoint: dict[tuple[object, ...], list[float]] = {}
    for example, weight in weighted(critic.feedback()):
        by_choicepoint.setdefault(choicepoint_key(example), []).append(weight)
    assert sorted(by_choicepoint.values()) == [
        [0.5],
        [0.5],
        [0.5, 0.5],
        [1.0],
    ], "shared prefix weighs the whole proof, the divergence splits it"


def test_the_learner_trains_on_the_proof_weights(tmp_path, monkeypatch):
    feedback = _wide_critic(*_two_orders_of_one_proof()).feedback()
    seen: dict[str, list[float]] = {}
    original = trainer.train

    def spy(dataset, **kwargs):
        seen["weights"] = list(kwargs["weights"])
        return original(dataset, **kwargs)

    monkeypatch.setattr(trainer, "train", spy)
    SupervisedLearner(training=TrainingConfig(epochs=1)).improve(
        feedback, output_dir=tmp_path / "round"
    )
    assert sorted(seen["weights"]) == sorted(w for _, w in weighted(feedback))


def _apply_clause(state: State, goal_id: int, *, clause_idx: int) -> None:
    goal = state.tableau.goals[goal_id]
    (action,) = (
        action
        for action in Dynamics.apply_actions(state, goal).ordered()
        if isinstance(action, ApplyAction)
        and getattr(action.rule, "clause_idx", None) == clause_idx
    )
    Dynamics.transition(state, action)


def _children(state: State, goal_id: int) -> tuple[int, ...]:
    application_id = state.tableau.goals[goal_id].applied_rule_application_id
    assert application_id is not None
    return tuple(state.tableau.rule_applications[application_id].child_goal_ids)


def test_the_critic_labels_proofs_observed_from_a_rollout(tmp_path):
    problem = tmp_path / "either.p"
    problem.write_text(
        "fof(a0, axiom, p).\n"
        "fof(a1, axiom, p => q).\n"
        "fof(a2, axiom, r => q).\n"
        "fof(goal, conjecture, q).\n",
        encoding="utf-8",
    )
    recipe = PerformanceRecipe(agent_class=OnlineIDAgent)
    critic = ProofCloningCritic(recipe=recipe)

    state = build_state(Problem(problem), matrix_options=MatrixOptions())
    attempt = rollout(state, OnlineIDAgent(first), step_limit=100)
    critic.observe(
        attempt.state,
        ObservationContext(
            problem_path=str(problem), round_index=0, behavior_name="base"
        ),
    )

    examples = critic.feedback()
    assert examples, "the proof passes a two-way extension decision"
    assert not critic.failures
    for example in examples:
        assert 0 <= example.chosen_index < len(example.model_input.actions)
        assert example.surface_key == recipe.surface_key()
        assert example.round_index == 0
        assert example.behavior_name == "base"
        assert example.problem_path == str(problem)


def test_the_critic_ignores_states_that_are_not_proofs():
    matrix = Matrix((Clause((_lit("p"),)), Clause((_lit("q", neg=True),))))
    open_state = State(matrix=matrix, tableau=Tableau())
    critic = ProofCloningCritic(recipe=_dfs_recipe())

    critic.observe(open_state, ObservationContext(problem_path="open.p"))
    assert critic.feedback() == ()
    assert critic.failures == []


def test_the_critic_records_replay_failures_instead_of_repairing():
    matrix = Matrix(
        (
            Clause((_lit("p"), _lit("p"))),
            Clause((_lit("p", neg=True),)),
        )
    )
    closed_state = _closed_state(matrix)
    critic = ProofCloningCritic(recipe=_dfs_recipe(factorization="equal"))

    critic.observe(closed_state, ObservationContext(problem_path="fact.p"))
    assert critic.feedback() == ()
    assert len(critic.failures) == 1
    assert critic.failures[0].error_type == "ProofReplayError"
