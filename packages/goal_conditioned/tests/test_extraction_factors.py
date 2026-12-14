"""The extraction factors: units for outside sources, start mode, minimum size."""

from __future__ import annotations

from collections.abc import Callable

from connections.agent import AgentOptions, OnlineDFSAgent
from connections.environment.rules import Factorization, Rule, Start
from connections.environment.state import State
from connections.environment.tableau import Tableau
from connections.problem.matrix import Clause, Matrix

from imitation.critic import replay_proof
from imitation.performance import PerformanceRecipe
from imitation.representation.preprocess import GraphPreprocessor

from goal_conditioned.extraction import StartMode, extract_task, is_self_contained

from test_extraction import apply, extend, lit, reduce_to, signs, start


def factorize(source_goal_id: int) -> Callable[[Rule], bool]:
    return lambda rule: (
        isinstance(rule, Factorization) and rule.source_goal_id == source_goal_id
    )


def running_example() -> tuple[State, int, int]:
    """{P,R}, {-P,Q(X)}, {-P,-Q(c)}, {-R}: under Q(X), -P reduces against P above."""

    matrix = Matrix(
        (
            Clause((lit("p"), lit("r"))),
            Clause((lit("p", neg=True), lit("q", "X"))),
            Clause((lit("p", neg=True), lit("q", "c", neg=True))),
            Clause((lit("r", neg=True),)),
        )
    )
    state = State(matrix=matrix, tableau=Tableau())
    p, _ = apply(state, state.tableau.root_goal_id, start(0))
    (q,) = apply(state, p, extend(1, 0))
    (not_p,) = apply(state, q, extend(2, 1))
    assert apply(state, not_p, reduce_to(p)) == ()
    return state, p, q


def test_a_reduction_above_the_root_extracts_with_a_unit_for_the_path_literal():
    state, _, q = running_example()
    assert not is_self_contained(state, q)
    assert extract_task(state, q, context="used") is None

    task = extract_task(state, q, context="used", with_units=True)
    assert task is not None
    assert [signs(clause) for clause in task.matrix.clauses] == [
        (("q", True),),
        (("p", False), ("q", False)),
        (("p", True),),
    ], "the unit holds the path literal P itself, complementary to -P"
    assert task.unit_clause_ids == frozenset({2})
    assert task.matrix.clauses[2].role == "axiom"
    assert task.closed_state.tableau.root.closed
    assert task.size == 3, "the start, the extension at Q(X), the extension into {P}"


def test_units_follow_the_whole_matrix_and_leave_its_indices_alone():
    state, _, q = running_example()
    task = extract_task(state, q, with_units=True)
    assert task is not None
    n = len(state.matrix.clauses)
    assert len(task.matrix.clauses) == 1 + n + 1
    assert task.matrix.clauses[1 : 1 + n] == tuple(
        Clause(clause.literals, role="axiom") for clause in state.matrix.clauses
    )
    assert task.unit_clause_ids == frozenset({1 + n})
    assert task.closed_state.tableau.root.closed


def test_a_self_contained_sub_tableau_extracts_the_same_with_or_without_units():
    state, p, _ = running_example()
    plain = extract_task(state, p)
    with_units = extract_task(state, p, with_units=True)
    assert plain is not None and with_units is not None
    assert plain.key == with_units.key
    assert with_units.unit_clause_ids == frozenset()


def test_a_factorisation_against_a_goal_solved_outside_uses_its_complement():
    # {A,B}, {-A}, {-B,A}: A is solved first, then the A under B factorises.
    matrix = Matrix(
        (
            Clause((lit("a"), lit("b"))),
            Clause((lit("a", neg=True),)),
            Clause((lit("b", neg=True), lit("a"))),
        )
    )
    state = State(matrix=matrix, tableau=Tableau())
    a, b = apply(state, state.tableau.root_goal_id, start(0))
    assert apply(state, a, extend(1, 0)) == ()
    (inner_a,) = apply(state, b, extend(2, 0))
    assert apply(state, inner_a, factorize(a)) == ()
    assert state.tableau.root.closed

    assert not is_self_contained(state, b)
    assert extract_task(state, b) is None
    task = extract_task(state, b, context="used", with_units=True)
    assert task is not None
    assert [signs(clause) for clause in task.matrix.clauses] == [
        (("b", True),),
        (("b", False), ("a", True)),
        (("a", False),),
    ], "the unit holds -A, the lemma A's sub-tableau proved"
    assert task.closed_state.tableau.root.closed


def test_reductions_against_one_path_literal_share_one_unit():
    # {P,S}, {-P,Q}, {-Q,-P,T}, {-T,-P}: both -P under Q reduce against P.
    matrix = Matrix(
        (
            Clause((lit("p"), lit("s"))),
            Clause((lit("p", neg=True), lit("q"))),
            Clause((lit("q", neg=True), lit("p", neg=True), lit("t"))),
            Clause((lit("t", neg=True), lit("p", neg=True))),
        )
    )
    state = State(matrix=matrix, tableau=Tableau())
    p, _ = apply(state, state.tableau.root_goal_id, start(0))
    (q,) = apply(state, p, extend(1, 0))
    not_p, t = apply(state, q, extend(2, 0))
    assert apply(state, not_p, reduce_to(p)) == ()
    (not_p_again,) = apply(state, t, extend(3, 0))
    assert apply(state, not_p_again, reduce_to(p)) == ()

    task = extract_task(state, q, context="used", with_units=True)
    assert task is not None
    assert [signs(clause) for clause in task.matrix.clauses][-1] == (("p", True),)
    assert len(task.unit_clause_ids) == 1
    assert task.closed_state.tableau.root.closed


def negative_root_with_a_reduction_above() -> tuple[State, int]:
    """{P,S}, {-P,-R}, {R,-P}: the sub-tableau under -R reduces -P against P."""

    matrix = Matrix(
        (
            Clause((lit("p"), lit("s")), role="conjecture"),
            Clause((lit("p", neg=True), lit("r", neg=True))),
            Clause((lit("r"), lit("p", neg=True))),
        )
    )
    state = State(matrix=matrix, tableau=Tableau())
    p, _ = apply(state, state.tableau.root_goal_id, start(0))
    (not_r,) = apply(state, p, extend(1, 0))
    (not_p,) = apply(state, not_r, extend(2, 0))
    assert apply(state, not_p, reduce_to(p)) == ()
    return state, not_r


def test_the_flip_of_a_negative_root_carries_over_to_the_units():
    state, not_r = negative_root_with_a_reduction_above()
    task = extract_task(state, not_r, context="used", with_units=True)
    assert task is not None
    assert [signs(clause) for clause in task.matrix.clauses] == [
        (("r", True),),
        (("r", False), ("p", False)),
        (("p", True),),
    ]
    assert task.closed_state.tableau.root.closed


def test_under_conjecture_start_the_unit_is_the_conjecture_unflipped():
    state, not_r = negative_root_with_a_reduction_above()
    task = extract_task(
        state, not_r, context="used", start="conjecture", with_units=True
    )
    assert task is not None
    assert [signs(clause) for clause in task.matrix.clauses] == [
        (("r", False),),
        (("r", True), ("p", False)),
        (("p", True),),
    ]
    assert [clause.role for clause in task.matrix.clauses] == [
        "conjecture",
        "axiom",
        "axiom",
    ]
    assert task.matrix.conjecture_clauses == (0,)
    start_id = task.closed_state.tableau.root.applied_rule_application_id
    assert start_id is not None
    start_rule = task.closed_state.tableau.rule_applications[start_id].rule
    assert isinstance(start_rule, Start) and start_rule.clause_idx == 0
    assert task.closed_state.tableau.root.closed


def test_the_whole_matrix_context_demotes_the_source_conjecture_to_an_axiom():
    state, not_r = negative_root_with_a_reduction_above()
    task = extract_task(state, not_r, start="conjecture", with_units=True)
    assert task is not None
    assert task.matrix.conjecture_clauses == (0,)
    assert all(clause.role == "axiom" for clause in task.matrix.clauses[1:])


def a_choice_below_a_negative_root() -> tuple[State, int, int]:
    """{P,S}, {-P,-R}, {R,Q}, {R,T}, {-Q}: under -R the search chose {R,Q}."""

    matrix = Matrix(
        (
            Clause((lit("p"), lit("s")), role="conjecture"),
            Clause((lit("p", neg=True), lit("r", neg=True))),
            Clause((lit("r"), lit("q"))),
            Clause((lit("r"), lit("t"))),
            Clause((lit("q", neg=True),)),
        )
    )
    state = State(matrix=matrix, tableau=Tableau())
    p, _ = apply(state, state.tableau.root_goal_id, start(0))
    (not_r,) = apply(state, p, extend(1, 0))
    (q,) = apply(state, not_r, extend(2, 0))
    assert apply(state, q, extend(4, 0)) == ()
    return state, p, not_r


def recipe(start_mode: StartMode) -> PerformanceRecipe:
    return PerformanceRecipe(
        agent_class=OnlineDFSAgent,
        options=AgentOptions(start=start_mode),
        preprocess=GraphPreprocessor(start=start_mode),
    )


def test_both_start_modes_extract_rebuild_and_replay():
    state, _, not_r = a_choice_below_a_negative_root()

    positive = extract_task(state, not_r, start="positive")
    assert positive is not None
    assert signs(positive.matrix.clauses[0]) == (("r", True),)
    positive_choices = replay_proof(
        recipe=recipe("positive"), closed_state=positive.closed_state
    )
    # The start chooses among the positive clauses; then {-R,Q} over {-R,T}.
    assert [choice.proof_step_index for choice in positive_choices] == [1, 2]

    conjecture = extract_task(state, not_r, start="conjecture")
    assert conjecture is not None
    assert signs(conjecture.matrix.clauses[0]) == (("r", False),)
    conjecture_choices = replay_proof(
        recipe=recipe("conjecture"), closed_state=conjecture.closed_state
    )
    # The unit is the only conjecture, so the start is forced.
    assert [choice.proof_step_index for choice in conjecture_choices] == [2]
    assert positive.key != conjecture.key


def chain() -> tuple[State, tuple[int, ...]]:
    """{P,S}, {-P,Q}, {-Q,R}, {-R,T}, {-T}: a chain of four extensions under P."""

    matrix = Matrix(
        (
            Clause((lit("p"), lit("s"))),
            Clause((lit("p", neg=True), lit("q"))),
            Clause((lit("q", neg=True), lit("r"))),
            Clause((lit("r", neg=True), lit("t"))),
            Clause((lit("t", neg=True),)),
        )
    )
    state = State(matrix=matrix, tableau=Tableau())
    p, _ = apply(state, state.tableau.root_goal_id, start(0))
    (q,) = apply(state, p, extend(1, 0))
    (r,) = apply(state, q, extend(2, 0))
    (t,) = apply(state, r, extend(3, 0))
    assert apply(state, t, extend(4, 0)) == ()
    return state, (p, q, r, t)


def test_min_applications_four_keeps_only_sub_tableaux_of_four_or_more():
    state, (p, q, r, t) = chain()
    sizes = {goal: extract_task(state, goal) for goal in (p, q, r, t)}
    assert [task.size if task else None for task in sizes.values()] == [5, 4, 3, 2]
    assert extract_task(state, p, min_applications=4) is not None
    assert extract_task(state, q, min_applications=4) is None
    assert extract_task(state, r, min_applications=4) is None
    assert extract_task(state, t, min_applications=4) is None
