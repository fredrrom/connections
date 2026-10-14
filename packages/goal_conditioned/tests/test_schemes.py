"""Kept-run relabelling keeps a failed run's detours; proof relabelling drops them."""

from __future__ import annotations

from collections.abc import Sequence

import pytest

from connections.agent import Agent, AgentOptions, OnlineDFSAgent
from connections.environment.actions import Action, ApplyAction, UndoAction
from connections.environment.dynamics import Dynamics
from connections.environment.rules import Extension
from connections.environment.state import State
from connections.environment.tableau import Tableau
from connections.interaction.rollout import rollout
from connections.syntax.matrix import Clause, Matrix

from imitation.critic import ObservationContext, ProofCloningCritic
from imitation.performance import AllActionsMarkovAgent, PerformanceRecipe
from imitation.records import Example, choicepoint_key
from imitation.representation.schema import ACTION_KINDS

from goal_conditioned.critic import HindsightCritic
from goal_conditioned.schemes import RunRelabellingCritic

from test_extraction import apply, extend, lit, reduce_to, start

CONTEXT = ObservationContext("toy.p", round_index=0)


def all_actions() -> PerformanceRecipe:
    return PerformanceRecipe(agent_class=AllActionsMarkovAgent, options=AgentOptions())


def dfs() -> PerformanceRecipe:
    return PerformanceRecipe(agent_class=OnlineDFSAgent, options=AgentOptions())


def detour_matrix() -> Matrix:
    """{P,S}, {-P,R}, {-P,T}, {-R}, {-T,U}, {-T,V}.

    P closes through {-P,R} and {-R}; {-P,T} is a detour whose two
    continuations dead-end. S has no complement, so the commanded task fails.
    """

    return Matrix(
        (
            Clause((lit("p"), lit("s"))),
            Clause((lit("p", neg=True), lit("r"))),
            Clause((lit("p", neg=True), lit("t"))),
            Clause((lit("r", neg=True),)),
            Clause((lit("t", neg=True), lit("u"))),
            Clause((lit("t", neg=True), lit("v"))),
        )
    )


def undo(state: State, goal_id: int) -> None:
    application_id = state.tableau.goals[goal_id].applied_rule_application_id
    assert application_id is not None
    Dynamics.transition(state, UndoAction(application_id))


def detour_run(*critics: object) -> State:
    """An all-actions run: the detour {-P,T}, {-T,U}, undone whole at P, then the proof.

    s1 P open | s2 detour at P | s3 detour below T | s4 back at s1 | s5 R open | s6 P closed
    """

    state = State(matrix=detour_matrix(), tableau=Tableau())

    def observe() -> None:
        for critic in critics:
            critic.observe(state, CONTEXT)  # type: ignore[attr-defined]

    observe()
    p, _ = apply(state, state.tableau.root_goal_id, start(0))
    observe()
    (t,) = apply(state, p, extend(2, 0))
    observe()
    apply(state, t, extend(4, 0))
    observe()
    undo(state, p)
    observe()
    (r,) = apply(state, p, extend(1, 0))
    observe()
    apply(state, r, extend(3, 0))
    observe()
    assert not state.tableau.root.closed
    return state


def literal_node(source_clause: int, lit_idx: int) -> int:
    """The literal node of a source clause's literal in the reached task {P} + M."""

    clauses = detour_matrix().clauses
    return 1 + sum(len(clause.literals) for clause in clauses[:source_clause]) + lit_idx


def chosen(example: Example) -> tuple[str, int | None]:
    kind, _, _, target = example.model_input.actions[example.chosen_index]
    name = ACTION_KINDS[kind]
    return (name, target) if name == "extension" else (name, None)


EXTEND_P_DETOUR = ("extension", literal_node(2, 0))
EXTEND_P_PROOF = ("extension", literal_node(1, 0))
EXTEND_T = ("extension", literal_node(4, 0))
EXTEND_R = ("extension", literal_node(3, 0))
UNDO = ("backtrack", None)


def by_step(critic: RunRelabellingCritic) -> dict[int, tuple[str, int | None]]:
    """Reached labels by the index of the run state they were taken at."""

    return {
        example.trajectory_step_index - 1: chosen(example) for example in critic.reached
    }


def test_own_action_labels_every_kept_state_with_the_runs_action():
    critic = RunRelabellingCritic(all_actions(), scheme="own-action")
    detour_run(critic)

    assert critic.commanded.feedback() == ()
    assert not critic.failures, critic.failures
    assert by_step(critic) == {
        1: EXTEND_P_DETOUR,
        2: EXTEND_T,
        3: UNDO,
        4: EXTEND_P_PROOF,
        5: EXTEND_R,
    }
    counts = critic.scheme_counts[0]
    assert (counts.on_proof, counts.off_proof, counts.corrections) == (3, 2, 0)
    assert counts.kept_steps == 5 and counts.dropped_steps == 0


def test_corrective_labels_off_the_proof_with_the_undo_and_on_it_with_the_proof():
    critic = RunRelabellingCritic(all_actions(), scheme="corrective")
    detour_run(critic)

    assert not critic.failures, critic.failures
    assert by_step(critic) == {
        1: EXTEND_P_PROOF,
        2: UNDO,
        3: UNDO,
        5: EXTEND_R,
    }, "s4 is s1 again, with the same label, so it is given once"
    detour_state = next(e for e in critic.reached if e.trajectory_step_index - 1 == 2)
    undone = detour_state.model_input.actions[detour_state.chosen_index]
    assert undone[1] != 0, "the undo is of the detour at P, not of the start on the unit"
    counts = critic.scheme_counts[0]
    assert (counts.on_proof, counts.off_proof) == (2, 2)
    assert counts.corrections == 2, "s1 (detour chosen) and s2 (extension chosen)"
    assert counts.repeated == 1


def test_proof_relabelling_drops_the_detour():
    corrective = RunRelabellingCritic(all_actions(), scheme="corrective")
    hindsight = HindsightCritic(recipe=all_actions())
    detour_run(corrective, hindsight)

    replayed = {choicepoint_key(example) for example in hindsight.reached}
    assert [chosen(example) for example in hindsight.reached] == [
        EXTEND_P_PROOF,
        EXTEND_R,
    ]
    detour_states = [
        choicepoint_key(example)
        for example in corrective.reached
        if example.trajectory_step_index - 1 in (2, 3)
    ]
    assert len(detour_states) == 2
    assert not replayed.intersection(detour_states)
    assert {e.problem_path for e in corrective.reached} == {
        e.problem_path for e in hindsight.reached
    }, "both relabel with the same reached task"


def test_reached_examples_name_their_source():
    critic = RunRelabellingCritic(all_actions(), scheme="own-action")
    detour_run(critic)
    paths = {example.problem_path for example in critic.reached}
    assert len(paths) == 1
    (path,) = paths
    assert path.startswith("toy.p#reached:")
    (key,) = critic.reached_sources
    assert path == f"toy.p#reached:{key[:16]}"
    assert critic.reached_sources == {key: "toy.p"}
    counts = critic.counts[0]
    assert (counts.closed_seen, counts.self_contained, counts.reached_new) == (2, 2, 1), (
        "P and R close self-contained; R is too small to relabel"
    )
    assert counts.examples_reached == len(critic.reached)


class Tap(Agent):
    """The recipe's agent with a critic listening, as the actor-learner runs it."""

    def __init__(self, inner: Agent, critic: RunRelabellingCritic) -> None:
        super().__init__(inner.options)
        self.inner = inner
        self.critic = critic

    def __call__(self, state: State) -> Action | None:
        self.critic.observe(state, CONTEXT)
        action = self.inner(state)
        self.status = self.inner.status
        return action


def into_the_detour(state: State, actions: Sequence[Action]) -> Action:
    """Pick {-P,T} at P, and the first alternative elsewhere."""

    _ = state
    for action in actions:
        if isinstance(action, ApplyAction) and isinstance(action.rule, Extension):
            if action.rule.clause_idx == 2:
                return action
    return actions[0]


def dfs_run(scheme: str) -> RunRelabellingCritic:
    critic = RunRelabellingCritic(dfs(), scheme=scheme)  # type: ignore[arg-type]
    state = State(matrix=detour_matrix(), tableau=Tableau())
    rollout(state, Tap(OnlineDFSAgent(into_the_detour), critic), step_limit=50)
    assert not critic.failures, critic.failures
    return critic


def test_on_the_depth_first_surface_the_run_backtracks_without_a_decision():
    # s1 detour at P | s2 {-T,U} | s3 undo | s4 {-T,V} (forced) | s5 undo
    # s6 undo at P | s7 {-P,R} (forced: {-P,T} was tried) | s8 {-R} (forced)
    critic = dfs_run("own-action")
    assert by_step(critic) == {1: EXTEND_P_DETOUR, 2: EXTEND_T}
    counts = critic.scheme_counts[0]
    assert (counts.on_proof, counts.off_proof) == (1, 1)
    assert counts.forced == 6, "three undos and three single alternatives"


def test_a_corrective_undo_is_never_a_depth_first_decision():
    critic = dfs_run("corrective")
    assert by_step(critic) == {1: EXTEND_P_PROOF}
    counts = critic.scheme_counts[0]
    assert counts.unexposed == 1, "at T the agent chooses among extensions only"
    assert counts.corrections == 1


def test_a_reduction_above_the_root_is_skipped_until_it_is_undone():
    """{P,S}, {-P,Q}, {-Q,-P}, {-Q,W}, {-W}: under Q the run reduces -P against P."""

    matrix = Matrix(
        (
            Clause((lit("p"), lit("s"))),
            Clause((lit("p", neg=True), lit("q"))),
            Clause((lit("q", neg=True), lit("p", neg=True))),
            Clause((lit("q", neg=True), lit("w"))),
            Clause((lit("w", neg=True),)),
        )
    )
    critic = RunRelabellingCritic(all_actions(), scheme="own-action")
    state = State(matrix=matrix, tableau=Tableau())
    critic.observe(state, CONTEXT)
    p, _ = apply(state, state.tableau.root_goal_id, start(0))
    critic.observe(state, CONTEXT)
    (q,) = apply(state, p, extend(1, 0))
    critic.observe(state, CONTEXT)
    (not_p,) = apply(state, q, extend(2, 0))
    critic.observe(state, CONTEXT)
    apply(state, not_p, reduce_to(p))
    critic.observe(state, CONTEXT)
    undo(state, q)
    critic.observe(state, CONTEXT)
    (w,) = apply(state, q, extend(3, 0))
    critic.observe(state, CONTEXT)
    apply(state, w, extend(4, 0))
    critic.observe(state, CONTEXT)

    assert not critic.failures, critic.failures
    counts = critic.scheme_counts[0]
    assert counts.unexposed == 1, "the reduction to P is no action of Q's task"
    assert counts.diverged == 1, "while it stands, Q's rebuilt state lags the run's"
    assert len({example.problem_path for example in critic.reached}) == 2, (
        "P's task and Q's"
    )


def test_commanded_proofs_are_kept_as_proof_cloning_keeps_them():
    matrix = Matrix(
        (
            Clause((lit("p"),)),
            Clause((lit("p", neg=True), lit("r"))),
            Clause((lit("p", neg=True), lit("t"))),
            Clause((lit("r", neg=True),)),
        )
    )
    critic = RunRelabellingCritic(dfs(), scheme="corrective")
    cloning = ProofCloningCritic(recipe=dfs())
    state = State(matrix=matrix, tableau=Tableau())
    rollout(state, Tap(OnlineDFSAgent(into_the_detour), critic), step_limit=50)
    assert state.tableau.root.closed
    cloning.observe(state, CONTEXT)

    assert critic.commanded.feedback() == cloning.feedback()
    assert critic.feedback()[: len(cloning.feedback())] == cloning.feedback()
    assert critic.counts[0].examples_commanded == len(cloning.feedback())


def test_unknown_schemes_and_subtableaux_are_refused():
    with pytest.raises(ValueError):
        RunRelabellingCritic(all_actions(), scheme="proof")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        RunRelabellingCritic(
            all_actions(),
            scheme="corrective",
            subtableaux="with-units",  # type: ignore[arg-type]
        )


def nested_run(subtableaux: str) -> RunRelabellingCritic:
    """{P,S}, {-P,Q,Y}, {-Q,W}, {-W}, {-Y}: Q closes first, then P around it."""

    matrix = Matrix(
        (
            Clause((lit("p"), lit("s"))),
            Clause((lit("p", neg=True), lit("q"), lit("y"))),
            Clause((lit("q", neg=True), lit("w"))),
            Clause((lit("w", neg=True),)),
            Clause((lit("y", neg=True),)),
        )
    )
    critic = RunRelabellingCritic(
        all_actions(),
        scheme="own-action",
        subtableaux=subtableaux,  # type: ignore[arg-type]
    )
    state = State(matrix=matrix, tableau=Tableau())
    critic.observe(state, CONTEXT)
    p, _ = apply(state, state.tableau.root_goal_id, start(0))
    critic.observe(state, CONTEXT)
    q, y = apply(state, p, extend(1, 0))
    critic.observe(state, CONTEXT)
    (w,) = apply(state, q, extend(2, 0))
    critic.observe(state, CONTEXT)
    apply(state, w, extend(3, 0))
    critic.observe(state, CONTEXT)
    assert state.tableau.goals[q].closed and not state.tableau.goals[p].closed
    apply(state, y, extend(4, 0))
    critic.observe(state, CONTEXT)
    assert state.tableau.goals[p].closed
    assert not critic.failures, critic.failures
    return critic


def test_outermost_withdraws_a_sub_tableau_once_one_around_it_is_relabelled():
    every = nested_run("all")
    outer = nested_run("outermost")

    assert len({e.problem_path for e in every.reached}) == 2
    assert len(every.reached) == 6, "Q's two states, then P's four"
    assert len({e.problem_path for e in outer.reached}) == 1
    assert len(outer.reached) == 4
    counts = outer.counts[0]
    assert (counts.reached_new, counts.examples_reached) == (1, 4)
    assert len(outer.reached_sources) == 1
    assert outer.scheme_counts[0].on_proof == 4


def test_a_proof_step_undone_and_made_again_is_still_proof_producing():
    """{P,S}, {-P,R}, {-R,X}, {-R}: {-P,R} at P, a detour {-R,X} below it, both
    undone at P, then {-P,R} again and {-R}."""

    matrix = Matrix(
        (
            Clause((lit("p"), lit("s"))),
            Clause((lit("p", neg=True), lit("r"))),
            Clause((lit("r", neg=True), lit("x"))),
            Clause((lit("r", neg=True),)),
        )
    )
    critic = RunRelabellingCritic(all_actions(), scheme="corrective")
    state = State(matrix=matrix, tableau=Tableau())
    critic.observe(state, CONTEXT)
    p, _ = apply(state, state.tableau.root_goal_id, start(0))
    critic.observe(state, CONTEXT)
    (r,) = apply(state, p, extend(1, 0))
    critic.observe(state, CONTEXT)
    apply(state, r, extend(2, 0))
    critic.observe(state, CONTEXT)
    undo(state, p)
    critic.observe(state, CONTEXT)
    (r,) = apply(state, p, extend(1, 0))
    critic.observe(state, CONTEXT)
    apply(state, r, extend(3, 0))
    critic.observe(state, CONTEXT)
    assert not critic.failures, critic.failures

    labels = {
        example.trajectory_step_index - 1: example.model_input.actions[example.chosen_index]
        for example in critic.reached
    }
    assert set(labels) == {1, 2, 3}, "s4 and s5 repeat s1 and s2"
    assert ACTION_KINDS[labels[2][0]] == "extension", "{-P,R} is on the proof both times"
    kind, goal, _, _ = labels[3]
    assert (ACTION_KINDS[kind], goal) == ("backtrack", 2), (
        "the undo is of the detour at R (goal node 2), not of {-P,R} at P"
    )
    counts = critic.scheme_counts[0]
    assert (counts.on_proof, counts.off_proof, counts.repeated) == (2, 1, 2)


# Random all-actions runs: out-of-order undos, re-solved connections.


def shared_variable_matrices() -> tuple[Matrix, ...]:
    """Small matrices whose branches share variables through their start clause,
    so an undo that is not the newest makes the environment re-solve and, at
    times, remove connections on other branches."""

    return (
        detour_matrix(),
        Matrix(
            (
                Clause((lit("p", "X"), lit("q", "X"))),
                Clause((lit("p", "b", neg=True), lit("r"))),
                Clause((lit("q", "b", neg=True),)),
                Clause((lit("p", "a", neg=True),)),
                Clause((lit("q", "a", neg=True), lit("s"))),
                Clause((lit("r", neg=True),)),
                Clause((lit("s", neg=True), lit("r"))),
            )
        ),
        Matrix(
            (
                Clause((lit("p", "X"), lit("q", "X", "Y"), lit("r", "Y"))),
                Clause((lit("p", "a", neg=True),)),
                Clause((lit("p", "b", neg=True), lit("s"))),
                Clause((lit("q", "a", "Z", neg=True), lit("t", "Z"))),
                Clause((lit("q", "b", "c", neg=True),)),
                Clause((lit("t", "c", neg=True),)),
                Clause((lit("r", "c", neg=True),)),
                Clause((lit("s", neg=True),)),
            )
        ),
    )


class _Taps(Agent):
    def __init__(self, inner: Agent, critics: Sequence[object]) -> None:
        super().__init__(inner.options)
        self.inner = inner
        self.critics = critics

    def __call__(self, state: State) -> Action | None:
        for critic in self.critics:
            critic.observe(state, CONTEXT)  # type: ignore[attr-defined]
        action = self.inner(state)
        self.status = self.inner.status
        return action


def random_runs(seeds: range, steps: int = 60):
    import random

    for matrix in shared_variable_matrices():
        for seed in seeds:
            generator = random.Random(seed)
            critics = (
                HindsightCritic(all_actions()),
                RunRelabellingCritic(all_actions(), scheme="corrective"),
                RunRelabellingCritic(all_actions(), scheme="own-action"),
            )
            agent = AllActionsMarkovAgent(
                lambda _state, actions: generator.choice(list(actions)), AgentOptions()
            )
            state = State(matrix=matrix, tableau=Tableau())
            rollout(state, _Taps(agent, critics), step_limit=steps)
            yield critics


def test_random_runs_with_out_of_order_undos_relabel_without_failures():
    undos = 0
    for replay, corrective, own_action in random_runs(range(40)):
        for critic in (replay, corrective, own_action):
            assert not critic.failures, critic.failures
        for counts in corrective.scheme_counts.values():
            undos += counts.corrections
    assert undos, "the runs exercised corrective undo labels"


def test_corrective_labels_on_the_proof_agree_with_the_replay():
    # The replay follows the reached proof in the order its steps were made;
    # wherever the corrective scheme labels the same choicepoint of the same
    # reached task, it must choose the same action.
    compared = 0
    for replay, corrective, _ in random_runs(range(40)):
        replayed = {
            (example.problem_path, choicepoint_key(example)): example.chosen_index
            for example in replay.reached
        }
        for example in corrective.reached:
            key = (example.problem_path, choicepoint_key(example))
            if key in replayed:
                compared += 1
                assert example.chosen_index == replayed[key], key
    assert compared, "some choicepoints were labelled by both"
