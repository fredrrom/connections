from __future__ import annotations

import random

import pytest

from connections.problem.matrix import Clause, Literal, Matrix
from connections.relations.proof import (
    ROOT,
    Path,
    Inference,
    Extension,
    Factorization,
    ProofSettings,
    Reduction,
    Start,
    SymmetricClosure,
    Tableau,
    Undo,
    regular,
)
from connections.relations.proof.regularity import RegularityIndex
from connections.relations.proof.settings import FactorizationTest, RegularityCheck
from connections.syntax.formula import Atom, Function, Term, Variable
from connections.syntax.unify import Bindings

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
    relation = SymmetricClosure(matrix((lit("p"),), (neg("p"),)))
    tableau = relation.initial()

    assert relation.enabled(tableau) == [Start(0)]
    relation.step(tableau, Start(0))
    goal = ((0, 0),)
    assert relation.inferences(tableau) == [Extension(goal, 1, 0)]
    relation.step(tableau, Extension(goal, 1, 0))

    assert tableau.success


def test_a_first_order_extension_binds_the_copy() -> None:
    relation = SymmetricClosure(matrix((lit("p", a),), (neg("p", X),)))
    tableau = relation.initial()
    relation.step(tableau, Start(0))
    goal = ((0, 0),)

    relation.step(tableau, Extension(goal, 1, 0))

    assert tableau.success
    assert tableau.bindings.walk(X, goal) == (a, ())


def test_regularity_blocks_a_repeated_literal_on_a_branch() -> None:
    clauses = ((lit("p"),), (neg("p"), lit("p")))
    goal = ((0, 0),)
    cases: tuple[tuple[RegularityCheck, list[Extension]], ...] = (
        ("letz", []),
        ("none", [Extension(goal, 1, 0)]),
    )
    for check, expected in cases:
        relation = SymmetricClosure(matrix(*clauses), ProofSettings(regularity=check))
        tableau = relation.initial()
        relation.step(tableau, Start(0))

        assert relation.inferences(tableau) == expected


def test_factorization_by_identity_and_by_unification() -> None:
    clauses = ((lit("p", a), lit("p", Y)), (neg("p", a),))
    left, right = ((0, 0),), ((0, 1),)
    cases: tuple[tuple[FactorizationTest, bool], ...] = (
        ("identity", False),
        ("unify", True),
    )
    for test, allowed in cases:
        relation = SymmetricClosure(matrix(*clauses), ProofSettings(factorization=test))
        tableau = relation.initial()
        relation.step(tableau, Start(0))
        relation.step(tableau, Extension(left, 1, 0))

        inferences = relation.inferences(tableau)

        assert (Factorization(right, left) in inferences) is allowed
        assert Extension(right, 1, 0) in inferences


def test_a_reduction_closes_against_an_ancestor() -> None:
    relation = SymmetricClosure(
        matrix((lit("p"),), (neg("p"), lit("q")), (neg("q"), neg("p"))),
        ProofSettings(regularity="none"),
    )
    tableau = relation.initial()
    relation.step(tableau, Start(0))
    relation.step(tableau, Extension(((0, 0),), 1, 0))
    relation.step(tableau, Extension(((0, 0), (1, 1)), 2, 0))
    goal = ((0, 0), (1, 1), (2, 1))

    assert Reduction(goal, ((0, 0),)) in relation.inferences(tableau)


def test_any_inference_nothing_depends_on_can_be_undone() -> None:
    relation = SymmetricClosure(matrix((lit("p"), lit("q")), (neg("p"),), (neg("q"),)))
    tableau = relation.initial()
    relation.step(tableau, Start(0))
    first = Extension(((0, 0),), 1, 0)
    second = Extension(((0, 1),), 2, 0)
    relation.step(tableau, first)
    relation.step(tableau, second)

    assert relation.undos(tableau) == [Undo(first), Undo(second)]
    relation.step(tableau, Undo(first))
    assert tableau.open_goals() == [((0, 0),)]
    assert relation.undos(tableau) == [Undo(second)]


def test_the_start_set_and_the_order_of_goals() -> None:
    clauses = ((lit("p"), lit("q")), (neg("p"),), (neg("q"),), (lit("r"),))
    positive = SymmetricClosure(matrix(*clauses, conjecture=(3,)))
    conjecture = SymmetricClosure(
        matrix(*clauses, conjecture=(3,)), ProofSettings(start="conjecture")
    )

    assert positive.inferences(positive.initial()) == [Start(0), Start(3)]
    assert conjecture.inferences(conjecture.initial()) == [Start(3)]
    tableau = positive.initial()
    positive.step(tableau, Start(0))
    assert positive.inferences(tableau) == [
        Extension(((0, 0),), 1, 0),
        Extension(((0, 1),), 2, 0),
    ]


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
    relation = SymmetricClosure(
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
    tableau = relation.initial()
    rng = random.Random(seed)
    for _ in range(150):
        steps = relation.enabled(tableau)
        assert steps == relation.enabled(tableau)
        if not steps:
            break
        for undo in [s for s in steps if isinstance(s, Undo)][:3]:
            before = (tableau.key(), _resolved(tableau, tableau.bindings))
            relation.step(tableau, undo)
            assert undo.inference in relation.inferences(tableau)
            relation.step(tableau, undo.inference)
            assert (tableau.key(), _resolved(tableau, tableau.bindings)) == before
        relation.step(tableau, rng.choice(steps))
        rebuilt = Bindings.from_equations(tableau.equations())
        assert rebuilt is not None
        assert _resolved(tableau, tableau.bindings) == _resolved(tableau, rebuilt)
        if check == "letz":
            assert regular(tableau)


class _FullRegularity(SymmetricClosure):
    """The reference check: the whole tableau, after every candidate."""

    def _admissible(
        self,
        tableau: Tableau,
        inference: Inference,
        index: RegularityIndex | None,
    ) -> bool:
        if not super()._admissible(tableau, inference, None):
            return False
        if index is None:
            return True
        equation = tableau.equation(inference)
        added = [] if equation is None else tableau.bindings.unify(*equation)
        assert added is not None
        tableau.add(inference)
        try:
            return regular(tableau)
        finally:
            tableau.remove(inference.goal)
            tableau.bindings.forget(added)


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
    incremental = SymmetricClosure(matrix(*clauses))
    full = _FullRegularity(matrix(*clauses))
    tableau = incremental.initial()
    rng = random.Random(seed)
    for _ in range(80):
        assert incremental.inferences(tableau) == full.inferences(tableau)
        steps = incremental.enabled(tableau)
        if not steps:
            break
        incremental.step(tableau, rng.choice(steps))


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
    relation = SymmetricClosure(
        matrix(
            (lit("p", X), lit("q", X)),
            (neg("p", a), lit("q", a)),
            (neg("p", f(Y)), lit("p", Y)),
            (neg("q", Z), lit("r", Z)),
            (neg("r", a),),
        ),
        ProofSettings(regularity="none"),
    )
    tableau = relation.initial()
    rng = random.Random(seed)
    for _ in range(80):
        nodes, open_goals, solved = _derived(tableau)
        assert tableau.nodes() == nodes
        assert tableau.open_goals() == open_goals
        assert {n: tableau.solved(n) for n in nodes} == solved
        steps = relation.enabled(tableau)
        if not steps:
            break
        relation.step(tableau, rng.choice(steps))
