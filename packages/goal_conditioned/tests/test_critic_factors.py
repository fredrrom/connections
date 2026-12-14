"""The critic's factors and its relabelling counts."""

from __future__ import annotations

import pytest

from connections.agent import AgentOptions, OnlineDFSAgent
from connections.environment.actions import UndoAction
from connections.environment.dynamics import Dynamics
from connections.environment.state import State
from connections.environment.tableau import Tableau
from connections.problem.matrix import Clause, Matrix

from imitation.critic import ObservationContext
from imitation.performance import PerformanceRecipe
from imitation.representation.preprocess import GraphPreprocessor

from goal_conditioned.critic import HindsightCritic, RelabellingCounts
from goal_conditioned.extraction import StartMode, extract_task

from test_extraction import apply, extend, lit, start
from test_extraction_factors import a_choice_below_a_negative_root, running_example


def recipe(start_mode: StartMode = "positive") -> PerformanceRecipe:
    return PerformanceRecipe(
        agent_class=OnlineDFSAgent,
        options=AgentOptions(start=start_mode),
        preprocess=GraphPreprocessor(start=start_mode),
    )


def test_counts_are_kept_per_round_and_read_as_a_dict():
    state, _, _ = running_example()
    critic = HindsightCritic(recipe())
    critic.observe(state, ObservationContext("toy.p", round_index=3))
    assert set(critic.counts) == {3}
    counts = critic.counts[3].as_dict()
    assert list(counts) == [
        "closed_seen",
        "self_contained",
        "reached_new",
        "replay_failures",
        "examples_commanded",
        "examples_reached",
    ]
    # P (three applications) and Q(X) (two, with a reduction against P)
    # newly closed; only P is self-contained, and it is labelled.
    assert counts == {
        "closed_seen": 2,
        "self_contained": 1,
        "reached_new": 1,
        "replay_failures": 0,
        "examples_commanded": 0,
        "examples_reached": len(critic.reached),
    }
    assert critic.reached_sources == {next(iter(critic.seen)): "toy.p"}


def test_the_counts_do_not_change_on_a_state_already_observed():
    state, _, _ = running_example()
    critic = HindsightCritic(recipe())
    critic.observe(state, ObservationContext("toy.p"))
    before = critic.counts[None].as_dict()
    critic.observe(state, ObservationContext("toy.p"))
    assert critic.counts[None].as_dict() == before


def test_with_units_labels_the_sub_tableau_that_reduces_above_its_root():
    state, _, q = running_example()
    plain = HindsightCritic(recipe())
    plain.observe(state, ObservationContext("toy.p"))
    units = HindsightCritic(recipe(), subtableaux="with-units")
    units.observe(state, ObservationContext("toy.p"))

    task = extract_task(state, q, with_units=True)
    assert task is not None
    assert task.key not in plain.seen and task.key in units.seen
    assert units.counts[None].reached_new == plain.counts[None].reached_new + 1
    assert units.counts[None].self_contained == plain.counts[None].self_contained
    # Q(X)'s replay decides only at the start and at -P, between {P,R} and
    # the unit {P}: both decisions are dropped, so it adds no examples.
    assert len(units.reached) == len(plain.reached)
    assert units.counts[None].examples_reached == len(units.reached)


def test_a_commanded_proof_counts_as_commanded_examples():
    # {P,S}, {-P,R}, {-P,T}, {-R}, {-S}: the whole tableau closes.
    matrix = Matrix(
        (
            Clause((lit("p"), lit("s"))),
            Clause((lit("p", neg=True), lit("r"))),
            Clause((lit("p", neg=True), lit("t"))),
            Clause((lit("r", neg=True),)),
            Clause((lit("s", neg=True),)),
        )
    )
    state = State(matrix=matrix, tableau=Tableau())
    p, s = apply(state, state.tableau.root_goal_id, start(0))
    (r,) = apply(state, p, extend(1, 0))
    apply(state, r, extend(3, 0))
    apply(state, s, extend(4, 0))
    assert state.tableau.root.closed

    critic = HindsightCritic(recipe())
    critic.observe(state, ObservationContext("toy.p", round_index=0))
    counts = critic.counts[0]
    assert counts.examples_commanded == len(critic.commanded.feedback()) > 0
    assert counts.examples_reached == len(critic.reached)


def left_child_closes_first() -> Matrix:
    """{P,S}, {-P,A,B}, {-A,C}, {-C}, {-B,D}, {-D}.

    Under P, A's sub-tableau closes some steps before B's, which closes P's.
    """

    return Matrix(
        (
            Clause((lit("p"), lit("s"))),
            Clause((lit("p", neg=True), lit("a"), lit("b"))),
            Clause((lit("a", neg=True), lit("c"))),
            Clause((lit("c", neg=True),)),
            Clause((lit("b", neg=True), lit("d"))),
            Clause((lit("d", neg=True),)),
        )
    )


class Run:
    """A state observed by a critic after every step, as the tap does."""

    def __init__(self, critic: HindsightCritic, matrix: Matrix, path: str = "toy.p"):
        self.critic = critic
        self.state = State(matrix=matrix, tableau=Tableau())
        self.context = ObservationContext(path, round_index=0)
        self.critic.observe(self.state, self.context)

    def extend(self, goal_id: int, clause_idx: int, lit_idx: int) -> tuple[int, ...]:
        children = apply(self.state, goal_id, extend(clause_idx, lit_idx))
        self.critic.observe(self.state, self.context)
        return children

    def start(self) -> tuple[int, ...]:
        children = apply(self.state, self.state.tableau.root_goal_id, start(0))
        self.critic.observe(self.state, self.context)
        return children

    def undo(self, goal_id: int) -> None:
        application_id = self.state.tableau.goals[goal_id].applied_rule_application_id
        assert application_id is not None
        Dynamics.transition(self.state, UndoAction(application_id))
        self.critic.observe(self.state, self.context)

    def close_a(self, p: int) -> tuple[int, int]:
        a, b = self.extend(p, 1, 0)
        (c,) = self.extend(a, 2, 0)
        assert self.extend(c, 3, 0) == ()
        return a, b

    def close_b(self, b: int) -> None:
        (d,) = self.extend(b, 4, 0)
        assert self.extend(d, 5, 0) == ()


def keys(state: State, *goals: int) -> set[str]:
    tasks = [extract_task(state, goal) for goal in goals]
    assert all(task is not None for task in tasks)
    return {task.key for task in tasks if task is not None}


def test_all_labels_every_nested_sub_tableau():
    matrix = left_child_closes_first()
    run = Run(HindsightCritic(recipe()), matrix)
    p, _ = run.start()
    a, b = run.close_a(p)
    run.close_b(b)
    assert run.critic.seen == keys(run.state, p, a, b)


def test_outermost_withdraws_a_reached_task_once_a_sub_tableau_contains_it():
    matrix = left_child_closes_first()
    run = Run(HindsightCritic(recipe(), subtableaux="outermost"), matrix)
    p, _ = run.start()
    a, b = run.close_a(p)
    assert run.critic.seen == keys(run.state, a), "A is outermost so far"
    assert run.critic.counts[0].reached_new == 1
    run.close_b(b)

    assert run.critic.seen == keys(run.state, p)
    assert set(run.critic.reached_sources) == run.critic.seen
    counts = run.critic.counts[0]
    assert counts.closed_seen == 5, "A, C, then P, B, D"
    assert counts.self_contained == 5
    assert counts.reached_new == 1
    assert counts.examples_reached == len(run.critic.reached)
    assert all(
        example.problem_path == f"toy.p#reached:{next(iter(run.critic.seen))[:16]}"
        for example in run.critic.reached
    )


def test_outermost_withdraws_by_content_when_the_inner_task_is_derived_again():
    matrix = left_child_closes_first()
    run = Run(HindsightCritic(recipe(), subtableaux="outermost"), matrix)
    p, _ = run.start()
    run.close_a(p)
    run.undo(p)  # as an iterative deepening search starts over
    a, b = run.close_a(p)
    assert run.critic.counts[0].reached_new == 1, "A again: already labelled"
    run.close_b(b)
    assert run.critic.seen == keys(run.state, p)


def test_a_withdrawn_task_is_labelled_again_where_it_is_outermost():
    matrix = left_child_closes_first()
    critic = HindsightCritic(recipe(), subtableaux="outermost")
    first = Run(critic, matrix, "first.p")
    p, _ = first.start()
    _, b = first.close_a(p)
    first.close_b(b)

    first_p = keys(first.state, p)
    assert critic.seen == first_p

    second = Run(critic, matrix, "second.p")
    p, _ = second.start()
    a, _ = second.close_a(p)
    second_a = keys(second.state, a)
    assert critic.seen == first_p | second_a
    assert critic.reached_sources[next(iter(second_a))] == "second.p"


def test_the_start_mode_follows_the_recipe_end_to_end():
    modes: tuple[StartMode, ...] = ("positive", "conjecture")
    for mode in modes:
        reference, p, not_r = a_choice_below_a_negative_root()
        expected = set()
        for goal in (p, not_r):
            task = extract_task(reference, goal, start=mode)
            assert task is not None
            expected.add(task.key)

        critic = HindsightCritic(recipe(mode))
        agent = OnlineDFSAgent(lambda _, actions: actions[0], recipe(mode).options)
        state = State(matrix=reference.matrix, tableau=Tableau())
        context = ObservationContext("toy.p", round_index=0)
        for _ in range(200):
            critic.observe(state, context)
            action = agent(state)
            if action is None:
                break
            Dynamics.transition(state, action)
        assert not state.tableau.root.closed

        assert critic.seen == expected, mode
        counts = critic.counts[0]
        assert counts.reached_new == 2 and counts.replay_failures == 0
        # One decision each, at -R or at its flipped R: {R,Q} over {R,T}.
        assert counts.examples_reached == len(critic.reached) == 2
        assert counts.examples_commanded == 0


def test_unknown_options_are_refused():
    with pytest.raises(ValueError):
        HindsightCritic(recipe(), subtableaux="nested")  # ty: ignore[invalid-argument-type]


def test_relabelling_counts_start_at_zero():
    assert set(RelabellingCounts().as_dict().values()) == {0}
