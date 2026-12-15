from __future__ import annotations

import random

import pytest

from connections.problem.matrix import Clause, Literal, Matrix
from connections.syntax.formula import Atom, Function, Term, Variable
from connections.dynamics.bindings import Bindings
from connections.dynamics import (
    ROOT,
    Extension,
    Factorization,
    Inference,
    Path,
    ProofSettings,
    Reduction,
    Start,
    Tableau,
    Undo,
    regular,
)
from connections.dynamics.regularity import RegularityIndex
from connections.dynamics.settings import FactorizationTest, RegularityCheck

X, Y, Z = Variable("X"), Variable("Y"), Variable("Z")
a = Function("a")


def lit(symbol: str, *args: Term, positive: bool = True) -> Literal:
    return Literal(atom=Atom(symbol, tuple(args)), polarity=positive)


def neg(symbol: str, *args: Term) -> Literal:
    return lit(symbol, *args, positive=False)


def matrix(*clauses: tuple[Literal, ...], conjecture: tuple[int, ...] = ()) -> Matrix:
    return Matrix(
        tuple(
            Clause(literals, "conjecture" if index in conjecture else "axiom")
            for index, literals in enumerate(clauses)
        )
    )


def test_a_propositional_proof() -> None:
    tableau = Tableau(matrix((lit("p"),), (neg("p"),)))

    assert tableau.actions() == [Start(0)]
    tableau.apply(Start(0))
    goal = ((0, 0),)
    assert tableau.enabled_inferences() == [Extension(goal, 1, 0)]
    tableau.apply(Extension(goal, 1, 0))

    assert tableau.closed


def test_a_first_order_extension_binds_the_copy() -> None:
    tableau = Tableau(matrix((lit("p", a),), (neg("p", X),)))
    tableau.apply(Start(0))
    goal = ((0, 0),)

    tableau.apply(Extension(goal, 1, 0))

    assert tableau.closed
    assert tableau.bindings.walk(X, goal) == (a, ())


def test_regularity_blocks_a_repeated_literal_on_a_branch() -> None:
    clauses = ((lit("p"),), (neg("p"), lit("p")))
    goal = ((0, 0),)
    cases: tuple[tuple[RegularityCheck, list[Extension]], ...] = (
        ("letz", []),
        ("none", [Extension(goal, 1, 0)]),
    )
    for check, expected in cases:
        tableau = Tableau(matrix(*clauses), ProofSettings(regularity=check))
        tableau.apply(Start(0))

        assert tableau.enabled_inferences() == expected


def test_factorization_by_identity_and_by_unification() -> None:
    clauses = ((lit("p", a), lit("p", Y)), (neg("p", a),))
    left, right = ((0, 0),), ((0, 1),)
    cases: tuple[tuple[FactorizationTest, bool], ...] = (
        ("identity", False),
        ("unify", True),
    )
    for test, allowed in cases:
        tableau = Tableau(matrix(*clauses), ProofSettings(factorization=test))
        tableau.apply(Start(0))
        tableau.apply(Extension(left, 1, 0))

        inferences = tableau.enabled_inferences()

        assert (Factorization(right, left) in inferences) is allowed
        assert Extension(right, 1, 0) in inferences


def test_a_reduction_closes_against_an_ancestor() -> None:
    tableau = Tableau(
        matrix((lit("p"),), (neg("p"), lit("q")), (neg("q"), neg("p"))),
        ProofSettings(regularity="none"),
    )
    tableau.apply(Start(0))
    tableau.apply(Extension(((0, 0),), 1, 0))
    tableau.apply(Extension(((0, 0), (1, 1)), 2, 0))
    goal = ((0, 0), (1, 1), (2, 1))

    assert Reduction(goal, ((0, 0),)) in tableau.enabled_inferences()


def test_any_inference_nothing_depends_on_can_be_undone() -> None:
    tableau = Tableau(matrix((lit("p"), lit("q")), (neg("p"),), (neg("q"),)))
    tableau.apply(Start(0))
    first = Extension(((0, 0),), 1, 0)
    second = Extension(((0, 1),), 2, 0)
    tableau.apply(first)
    tableau.apply(second)

    assert tableau.undos() == [Undo(first), Undo(second)]
    tableau.apply(Undo(first))
    assert tableau.open_goals() == [((0, 0),)]
    assert tableau.undos() == [Undo(second)]


def test_the_start_set_and_the_order_of_goals() -> None:
    clauses = ((lit("p"), lit("q")), (neg("p"),), (neg("q"),), (lit("r"),))
    positive = Tableau(matrix(*clauses, conjecture=(3,)))
    conjecture = Tableau(
        matrix(*clauses, conjecture=(3,)), ProofSettings(start="conjecture")
    )

    assert positive.enabled_inferences() == [Start(0), Start(3)]
    assert conjecture.enabled_inferences() == [Start(3)]
    positive.apply(Start(0))
    assert positive.enabled_inferences() == [
        Extension(((0, 0),), 1, 0),
        Extension(((0, 1),), 2, 0),
    ]


def test_the_actions_are_kept_until_the_next_step() -> None:
    tableau = Tableau(matrix((lit("p"), lit("q")), (neg("p"),), (neg("q"),)))
    first = tableau.actions()

    assert tableau.actions() is first
    tableau.apply(Start(0))
    assert tableau.actions() == [*tableau.enabled_inferences(), *tableau.undos()]


def _resolved(tableau: Tableau, bindings: Bindings) -> list[object]:
    """Every node's atom under the bindings, free variables renamed in order.

    A most general unifier is unique up to renaming: which variable of a
    class of equal free variables stands for it depends on the order of
    binding, so the free variables are numbered by first occurrence.
    """

    names: dict[object, int] = {}

    def rename(term: object) -> object:
        if isinstance(term, tuple) and term and term[0] == "?":
            return ("?", names.setdefault(term, len(names)))
        symbol, args = term  # type: ignore[misc]
        return (symbol, tuple(rename(arg) for arg in args))

    return [rename(bindings.resolve(*tableau.term(node))) for node in tableau.nodes()]


@pytest.mark.parametrize("check", ["letz", "leancop", "none"])
@pytest.mark.parametrize("seed", [0, 1, 2])
def test_invariants_along_a_random_walk(check: RegularityCheck, seed: int) -> None:
    f = lambda term: Function("f", (term,))  # noqa: E731
    tableau = Tableau(
        matrix(
            (lit("p", X), lit("q", X)),
            (neg("p", a),),
            (neg("p", f(Y)), lit("p", Y)),
            (neg("q", Z), lit("r", Z)),
            (neg("r", a),),
            (neg("q", f(X)), neg("p", X)),
        ),
        ProofSettings(regularity=check),
    )
    rng = random.Random(seed)
    for _ in range(150):
        steps = tableau.actions()
        assert steps == [*tableau.enabled_inferences(), *tableau.undos()]
        if not steps:
            break
        for undo in [s for s in steps if isinstance(s, Undo)][:3]:
            before = (tableau.key(), _resolved(tableau, tableau.bindings))
            tableau.apply(undo)
            assert undo.inference in tableau.enabled_inferences()
            tableau.apply(undo.inference)
            assert (tableau.key(), _resolved(tableau, tableau.bindings)) == before
        tableau.apply(rng.choice(steps))
        rebuilt = Bindings.from_equations(tableau.equations())
        assert rebuilt is not None
        assert _resolved(tableau, tableau.bindings) == _resolved(tableau, rebuilt)
        if check == "letz":
            assert regular(tableau)


class _FullRegularity(Tableau):
    """The reference check: the whole tableau, after every candidate."""

    __slots__ = ()

    def _admissible(self, inference: Inference, index: RegularityIndex | None) -> bool:
        if not super()._admissible(inference, None):
            return False
        if index is None:
            return True
        equation = self.equation(inference)
        added = [] if equation is None else self.bindings.unify(*equation)
        assert added is not None
        self._add(inference)
        try:
            return regular(self)
        finally:
            self._remove(inference.goal)
            self.bindings.forget(added)


@pytest.mark.parametrize("seed", range(3))
def test_the_incremental_regularity_check_admits_what_the_full_one_does(
    seed: int,
) -> None:
    f = lambda term: Function("f", (term,))  # noqa: E731
    clauses = (
        (lit("p", X), lit("q", X), lit("p", f(X))),
        (neg("p", a), lit("q", a)),
        (neg("p", f(Y)), lit("p", Y), lit("q", Y)),
        (neg("q", Z), lit("p", Z)),
        (neg("q", f(X)), neg("p", X)),
    )
    incremental = Tableau(matrix(*clauses))
    full = _FullRegularity(matrix(*clauses))
    rng = random.Random(seed)
    for _ in range(80):
        assert incremental.enabled_inferences() == full.enabled_inferences()
        steps = incremental.actions()
        if not steps:
            break
        step = rng.choice(steps)
        incremental.apply(step)
        full.apply(step)


def _derived(tableau: Tableau) -> tuple[list[Path], list[Path], dict[Path, bool]]:
    """The nodes, open goals and solved nodes, read off the inferences alone."""

    nodes: list[Path] = []
    stack = [tableau.new_nodes(tableau.inferences[ROOT])] if tableau.started else []
    frontier = list(reversed(stack[0])) if stack else []
    while frontier:
        node = frontier.pop()
        nodes.append(node)
        inference = tableau.inferences.get(node)
        if inference is not None:
            frontier.extend(reversed(tableau.new_nodes(inference)))

    def connected(node: Path) -> bool:
        parent = tableau.inferences.get(node[:-1])
        return isinstance(parent, Extension) and node[-1] == (
            parent.clause,
            parent.literal,
        )

    open_goals = [n for n in nodes if n not in tableau.inferences and not connected(n)]

    def solved(node: Path) -> bool:
        if connected(node):
            return True
        inference = tableau.inferences.get(node)
        if inference is None:
            return False
        children = tableau.new_nodes(inference)
        return all(solved(child) for child in children)

    return nodes, open_goals, {n: solved(n) for n in nodes}


@pytest.mark.parametrize("seed", range(4))
def test_the_stored_nodes_are_the_ones_the_inferences_give(seed: int) -> None:
    f = lambda term: Function("f", (term,))  # noqa: E731
    tableau = Tableau(
        matrix(
            (lit("p", X), lit("q", X)),
            (neg("p", a), lit("q", a)),
            (neg("p", f(Y)), lit("p", Y)),
            (neg("q", Z), lit("r", Z)),
            (neg("r", a),),
        ),
        ProofSettings(regularity="none"),
    )
    rng = random.Random(seed)
    for _ in range(80):
        nodes, open_goals, solved = _derived(tableau)
        assert tableau.nodes() == nodes
        assert tableau.open_goals() == open_goals
        assert {n: tableau.solved(n) for n in nodes} == solved
        steps = tableau.actions()
        if not steps:
            break
        tableau.apply(rng.choice(steps))
