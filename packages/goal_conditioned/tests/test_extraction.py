"""Closed sub-tableaux extract to tasks they prove, and only those."""

from __future__ import annotations

from collections.abc import Callable

from connections.environment.dynamics import Dynamics
from connections.environment.rules import Extension, Reduction, Rule, Start
from connections.environment.state import State
from connections.environment.tableau import Tableau
from connections.syntax.formula import Atom, Function, Variable
from connections.problem.matrix import Clause, Literal, Matrix

from goal_conditioned.extraction import closed_subtableau_roots, extract_task


def lit(name: str, *args: str, neg: bool = False) -> Literal:
    terms = tuple(
        Variable(arg) if arg[:1].isupper() else Function(arg) for arg in args
    )
    return Literal(atom=Atom(name, terms), polarity=not neg)


def apply(state: State, goal_id: int, pick: Callable[[Rule], bool]) -> tuple[int, ...]:
    """Apply the enabled rule at a goal that ``pick`` selects; return the children."""

    goal = state.tableau.goals[goal_id]
    action = next(a for a in Dynamics.apply_actions(state, goal).ordered() if pick(a.rule))
    Dynamics.transition(state, action)
    installed = state.tableau.goals[goal_id].applied_rule_application_id
    assert installed is not None
    return state.tableau.rule_applications[installed].child_goal_ids


def start(clause_idx: int) -> Callable[[Rule], bool]:
    return lambda rule: isinstance(rule, Start) and rule.clause_idx == clause_idx


def extend(clause_idx: int, lit_idx: int) -> Callable[[Rule], bool]:
    return lambda rule: (
        isinstance(rule, Extension)
        and rule.clause_idx == clause_idx
        and rule.lit_idx == lit_idx
    )


def reduce_to(source_goal_id: int) -> Callable[[Rule], bool]:
    return lambda rule: (
        isinstance(rule, Reduction) and rule.source_goal_id == source_goal_id
    )


def signs(clause: Clause) -> tuple[tuple[str, bool], ...]:
    return tuple((literal.atom.symbol, literal.polarity) for literal in clause.literals)


def failed_search() -> tuple[State, int, int]:
    """{P,S}, {-P,R}, {-R}: the sub-tableau under P closes, S stays open."""

    matrix = Matrix(
        (
            Clause((lit("p"), lit("s"))),
            Clause((lit("p", neg=True), lit("r"))),
            Clause((lit("r", neg=True),)),
        )
    )
    state = State(matrix=matrix, tableau=Tableau())
    p, s = apply(state, state.tableau.root_goal_id, start(0))
    (r,) = apply(state, p, extend(1, 0))
    assert apply(state, r, extend(2, 0)) == ()
    assert not state.tableau.root.closed and not state.tableau.goals[s].closed
    return state, p, r


def test_the_closed_sub_tableaux_of_a_failed_search_are_found():
    state, p, r = failed_search()
    assert closed_subtableau_roots(state) == tuple(sorted((p, r)))


def test_the_used_context_is_the_smallest_task_the_sub_tableau_proves():
    state, p, _ = failed_search()
    task = extract_task(state, p, context="used")
    assert task is not None
    assert [signs(clause) for clause in task.matrix.clauses] == [
        (("p", True),),
        (("p", False), ("r", True)),
        (("r", False),),
    ]
    assert task.matrix.clauses[0].role == "conjecture"
    assert task.closed_state.tableau.root.closed
    assert task.size == 3, "the start, then the sub-tableau's two extensions"


def test_the_matrix_context_keeps_every_clause_behind_the_unit():
    state, p, _ = failed_search()
    task = extract_task(state, p)
    assert task is not None
    assert len(task.matrix.clauses) == 1 + len(state.matrix.clauses)
    assert task.matrix.clauses[1:] == tuple(
        Clause(clause.literals, role="axiom") for clause in state.matrix.clauses
    )
    assert task.closed_state.tableau.root.closed


def test_min_applications_drops_small_sub_tableaux():
    state, _, r = failed_search()
    assert extract_task(state, r, min_applications=1) is not None
    assert extract_task(state, r, min_applications=2) is None


def test_the_same_reached_task_has_the_same_key():
    first, p1, _ = failed_search()
    second, p2, _ = failed_search()
    task1, task2 = extract_task(first, p1), extract_task(second, p2)
    assert task1 is not None and task2 is not None
    assert task1.key == task2.key


def test_a_reduction_above_the_root_makes_a_sub_tableau_unextractable():
    # The running example: {P,R}, {-P,Q(X)}, {-P,-Q(c)}, {-R}.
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

    assert extract_task(state, q) is None, "its reduction targets P, outside it"
    task = extract_task(state, p, context="used")
    assert task is not None, "under P the reduction stays inside"
    assert task.closed_state.tableau.root.closed


def test_a_negative_root_literal_is_made_positive_by_flipping_its_predicate():
    matrix = Matrix(
        (
            Clause((lit("p"), lit("s"))),
            Clause((lit("p", neg=True), lit("r", neg=True))),
            Clause((lit("r"),)),
        )
    )
    state = State(matrix=matrix, tableau=Tableau())
    p, _ = apply(state, state.tableau.root_goal_id, start(0))
    (not_r,) = apply(state, p, extend(1, 0))
    assert apply(state, not_r, extend(2, 0)) == ()

    task = extract_task(state, not_r, context="used")
    assert task is not None
    assert [signs(clause) for clause in task.matrix.clauses] == [
        (("r", True),),
        (("r", False),),
    ]
    assert task.closed_state.tableau.root.closed


def test_an_open_sub_tableau_does_not_extract():
    state, p, _ = failed_search()
    root_child_s = next(
        goal_id
        for goal_id, goal in state.tableau.goals.items()
        if goal_id != state.tableau.root_goal_id and not goal.closed
    )
    assert extract_task(state, root_child_s) is None
    assert extract_task(state, state.tableau.root_goal_id) is None
    assert p != root_child_s
