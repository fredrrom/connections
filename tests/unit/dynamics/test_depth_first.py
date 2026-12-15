from __future__ import annotations

import random

import pytest

from connections.problem.matrix import Clause, Literal, Matrix
from connections.syntax.formula import Atom, Function, Term, Variable
from connections.dynamics import (
    DfsSettings,
    DfsTableau,
    Extension,
    Label,
    Start,
    Tableau,
    Undo,
)

X, Y, Z = Variable("X"), Variable("Y"), Variable("Z")
a, b = Function("a"), Function("b")


def lit(symbol: str, *args: Term, positive: bool = True) -> Literal:
    return Literal(atom=Atom(symbol, tuple(args)), polarity=positive)


def neg(symbol: str, *args: Term) -> Literal:
    return lit(symbol, *args, positive=False)


def matrix(*clauses: tuple[Literal, ...]) -> Matrix:
    return Matrix(tuple(Clause(literals) for literals in clauses))


def run_first(x: DfsTableau, limit: int = 200) -> list[Label]:
    """leanCoP's policy: the first action, until none is left."""

    taken: list[Label] = []
    for _ in range(limit):
        actions = x.actions()
        if not actions:
            break
        x.apply(actions[0])
        taken.append(actions[0])
    return taken


ID = DfsSettings(iterative_deepening=True)


def test_dfs_with_id_proves_and_raises_the_bound_when_it_must() -> None:
    x = DfsTableau(
        matrix((lit("p", a),), (neg("p", X), lit("q", X)), (neg("q", a),)), dfs=ID
    )

    run_first(x)

    assert x.closed
    assert x.rounds == 2 and x.bound == 2


def test_the_search_stops_when_the_bound_pruned_nothing() -> None:
    x = DfsTableau(matrix((lit("p", a),), (neg("p", b),)), dfs=ID)

    taken = run_first(x)

    assert not x.closed and x.stopped
    assert x.actions() == []
    assert taken == [Start(0), Undo(Start(0))]


def test_the_bound_keeps_rising_while_it_prunes() -> None:
    f = lambda term: Function("f", (term,))  # noqa: E731
    x = DfsTableau(matrix((lit("p", a),), (neg("p", X), lit("p", f(X)))), dfs=ID)

    run_first(x, limit=300)

    assert not x.stopped and x.rounds > 5


def test_a_goal_without_options_forces_the_undo_of_the_last_inference() -> None:
    x = DfsTableau(matrix((lit("p"), lit("q")), (neg("p"),)))
    x.apply(Start(0))

    assert x.actions() == [Undo(Start(0))]
    x.apply(Undo(Start(0)))
    assert x.actions() == []
    assert x.stopped


def test_cut_loses_a_proof_that_comp_gets_back() -> None:
    clauses = (
        (lit("p", X), lit("q", X)),
        (neg("p", a),),
        (neg("p", b),),
        (neg("q", b),),
    )
    plain = DfsTableau(matrix(*clauses), dfs=ID)
    cut = DfsTableau(
        matrix(*clauses), dfs=DfsSettings(iterative_deepening=True, cut=True)
    )
    comp = DfsTableau(
        matrix(*clauses),
        dfs=DfsSettings(iterative_deepening=True, cut=True, completeness_bound=2),
    )

    run_first(plain)
    run_first(cut)
    run_first(comp)

    assert plain.closed
    assert cut.stopped
    assert comp.closed and comp.complete


def test_early_backtracking_offers_the_undo_at_every_state() -> None:
    x = DfsTableau(
        matrix((lit("p"), lit("q")), (neg("p"),), (neg("q"),)),
        dfs=DfsSettings(early_backtracking=True),
    )
    x.apply(Start(0))
    actions = x.actions()

    assert actions[0] == Extension(((0, 0),), 1, 0) and actions[-1] == Undo(Start(0))
    x.apply(Undo(Start(0)))
    assert Start(0) not in x.actions()


def test_an_action_not_offered_is_refused() -> None:
    x = DfsTableau(matrix((lit("p"), lit("q")), (neg("p"),), (neg("q"),)))
    x.apply(Start(0))

    assert Undo(Start(0)) not in x.actions()
    with pytest.raises(ValueError):
        x.apply(Undo(Start(0)))


@pytest.mark.parametrize(
    "settings",
    [
        DfsSettings(),
        DfsSettings(iterative_deepening=True),
        DfsSettings(iterative_deepening=True, cut=True, early_backtracking=True),
        DfsSettings(iterative_deepening=True, cut=True, completeness_bound=2),
    ],
)
@pytest.mark.parametrize("seed", [0, 1])
def test_every_step_of_dfs_is_a_step_of_the_symmetric_closure(
    settings: DfsSettings, seed: int
) -> None:
    f = lambda term: Function("f", (term,))  # noqa: E731
    clauses = (
        (lit("p", X), lit("q", X)),
        (neg("p", a),),
        (neg("p", f(Y)), lit("p", Y)),
        (neg("q", Z), lit("r", Z)),
        (neg("r", a),),
        (neg("q", f(X)), neg("p", X)),
    )
    x = DfsTableau(matrix(*clauses), dfs=settings)
    rng = random.Random(seed)
    taken: list[Label] = []
    for _ in range(60):
        actions = x.actions()
        if not actions:
            break
        assert set(actions) <= set(Tableau.actions(x))
        label = rng.choice(actions)
        x.apply(label)
        taken.append(label)

    again = DfsTableau(matrix(*clauses), dfs=settings)
    for label in taken:
        again.apply(label)
    assert again.key() == x.key() and again.trail == x.trail
    assert (again.bound, again.rounds, again.stopped) == (x.bound, x.rounds, x.stopped)
    assert again.actions() == x.actions()
