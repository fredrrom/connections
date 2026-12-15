from __future__ import annotations

from itertools import permutations

from connections.syntax.formula import Function, Variable
from connections.dynamics.bindings import Bindings

X = Variable("X")
Y = Variable("Y")
a = Function("a")
b = Function("b")


def f(*args):
    return Function("f", tuple(args))


def g(*args):
    return Function("g", tuple(args))


def test_unify_binds_and_walk_follows() -> None:
    bindings = Bindings()

    added = bindings.unify((f(X), 1), (f(a), 2))

    assert added == [(1, X)]
    assert bindings.walk(X, 1) == (a, 2)


def test_copies_have_their_own_variables() -> None:
    bindings = Bindings()

    assert bindings.unify((X, 1), (a, 0)) is not None
    assert bindings.unify((X, 2), (b, 0)) is not None

    assert bindings.walk(X, 1) == (a, 0)
    assert bindings.walk(X, 2) == (b, 0)


def test_the_occurs_check_fails_and_leaves_nothing_bound() -> None:
    bindings = Bindings()

    assert bindings.unify((g(X, X), 1), (g(Y, f(Y)), 1)) is None
    assert len(bindings) == 0


def test_a_clash_leaves_nothing_bound() -> None:
    bindings = Bindings()

    assert bindings.unify((g(X, a), 1), (g(b, b), 1)) is None
    assert len(bindings) == 0


def test_chains_of_variables_resolve() -> None:
    bindings = Bindings()

    assert bindings.unify((X, 1), (Y, 2)) is not None
    assert bindings.unify((Y, 2), (f(a), 3)) is not None

    assert bindings.resolve(X, 1) == ("f", (("a", ()),))
    assert bindings.identical((f(X), 1), (f(f(a)), 0))


def test_forget_takes_back_one_unification() -> None:
    bindings = Bindings()
    first = bindings.unify((X, 1), (a, 0))
    second = bindings.unify((Y, 1), (b, 0))
    assert first is not None and second is not None

    bindings.forget(second)

    assert bindings.walk(X, 1) == (a, 0)
    assert bindings.walk(Y, 1) == (Y, 1)


def test_the_unifier_of_equations_does_not_depend_on_their_order() -> None:
    equations = [
        ((g(X, Y), 1), (g(f(Y), Variable("Z")), 2)),
        ((Variable("Z"), 2), (a, 0)),
        ((Y, 1), (Variable("W"), 3)),
    ]
    terms = [(X, 1), (Y, 1), (Variable("Z"), 2), (Variable("W"), 3)]
    results = set()
    for order in permutations(equations):
        bindings = Bindings.from_equations(order)
        assert bindings is not None
        results.add(
            tuple(bindings.identical(left, right) for left in terms for right in terms)
        )

    assert len(results) == 1


def test_removing_an_equation_is_rebuilding_from_the_rest() -> None:
    equations = [((X, 1), (a, 0)), ((Y, 1), (f(X), 1))]
    full = Bindings.from_equations(equations)
    rest = Bindings.from_equations(equations[1:])
    assert full is not None and rest is not None

    assert full.resolve(Y, 1) == ("f", (("a", ()),))
    assert rest.resolve(Y, 1) == ("f", (("?", 1, X),))
