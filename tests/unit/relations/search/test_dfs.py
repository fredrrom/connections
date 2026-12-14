from __future__ import annotations

import random

import pytest

from connections.problem.matrix import Clause, Literal, Matrix
from connections.relations.proof import Extension, Start, Step, Undo
from connections.relations.search.dfs import DepthFirst, DfsSettings, DfsState
from connections.syntax.formula import Atom, Function, Term, Variable

X, Y, Z = Variable("X"), Variable("Y"), Variable("Z")
a, b = Function("a"), Function("b")


def lit(symbol: str, *args: Term, positive: bool = True) -> Literal:
    return Literal(atom=Atom(symbol, tuple(args)), polarity=positive)


def neg(symbol: str, *args: Term) -> Literal:
    return lit(symbol, *args, positive=False)


def matrix(*clauses: tuple[Literal, ...]) -> Matrix:
    return Matrix(tuple(Clause(literals) for literals in clauses))


def run_first(relation: DepthFirst, limit: int = 200) -> tuple[DfsState, list[Step]]:
    """leanCoP's policy: the first step offered, until none is left."""

    state = relation.initial()
    taken: list[Step] = []
    for _ in range(limit):
        steps = relation.enabled(state)
        if not steps:
            break
        relation.step(state, steps[0])
        taken.append(steps[0])
    return state, taken


ID = DfsSettings(iterative_deepening=True)


def test_dfs_with_id_proves_and_raises_the_bound_when_it_must() -> None:
    relation = DepthFirst(
        matrix((lit("p", a),), (neg("p", X), lit("q", X)), (neg("q", a),)), settings=ID
    )

    state, _ = run_first(relation)

    assert state.success
    assert state.rounds == 2 and state.bound == 2


def test_the_search_stops_when_the_bound_pruned_nothing() -> None:
    relation = DepthFirst(matrix((lit("p", a),), (neg("p", b),)), settings=ID)

    state, taken = run_first(relation)

    assert not state.success and state.stopped
    assert relation.enabled(state) == []
    assert taken == [Start(0), Undo(Start(0))]


def test_the_bound_keeps_rising_while_it_prunes() -> None:
    f = lambda term: Function("f", (term,))  # noqa: E731
    relation = DepthFirst(
        matrix((lit("p", a),), (neg("p", X), lit("p", f(X)))), settings=ID
    )

    state, _ = run_first(relation, limit=300)

    assert not state.stopped and state.rounds > 5


def test_a_goal_without_options_forces_the_undo_of_the_last_inference() -> None:
    relation = DepthFirst(matrix((lit("p"), lit("q")), (neg("p"),)))
    state = relation.initial()
    relation.step(state, Start(0))

    assert relation.enabled(state) == [Undo(Start(0))]
    relation.step(state, Undo(Start(0)))
    assert relation.enabled(state) == []
    assert state.stopped


def test_cut_loses_a_proof_that_comp_gets_back() -> None:
    clauses = (
        (lit("p", X), lit("q", X)),
        (neg("p", a),),
        (neg("p", b),),
        (neg("q", b),),
    )
    plain = DepthFirst(matrix(*clauses), settings=ID)
    cut = DepthFirst(
        matrix(*clauses), settings=DfsSettings(iterative_deepening=True, cut=True)
    )
    comp = DepthFirst(
        matrix(*clauses),
        settings=DfsSettings(iterative_deepening=True, cut=True, completeness_bound=2),
    )

    assert run_first(plain)[0].success
    assert run_first(cut)[0].stopped
    state, _ = run_first(comp)
    assert state.success and state.complete


def test_early_backtracking_offers_the_undo_at_every_state() -> None:
    relation = DepthFirst(
        matrix((lit("p"), lit("q")), (neg("p"),), (neg("q"),)),
        settings=DfsSettings(early_backtracking=True),
    )
    state = relation.initial()
    relation.step(state, Start(0))
    steps = relation.enabled(state)

    assert steps[0] == Extension(((0, 0),), 1, 0) and steps[-1] == Undo(Start(0))
    relation.step(state, Undo(Start(0)))
    assert Start(0) not in relation.enabled(state)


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
    relation = DepthFirst(
        matrix(
            (lit("p", X), lit("q", X)),
            (neg("p", a),),
            (neg("p", f(Y)), lit("p", Y)),
            (neg("q", Z), lit("r", Z)),
            (neg("r", a),),
            (neg("q", f(X)), neg("p", X)),
        ),
        settings=settings,
    )
    state = relation.initial()
    rng = random.Random(seed)
    taken: list[Step] = []
    for _ in range(60):
        steps = relation.enabled(state)
        if not steps:
            break
        step = rng.choice(steps)
        base, tableau = relation.base, state.tableau
        if isinstance(step, Undo):
            assert step in base.undos(tableau)
        else:
            index = base.regularity_index(tableau)
            assert step in base.inferences_at(tableau, step.goal, index)
        relation.step(state, step)
        taken.append(step)

    replay = relation.initial()
    for step in taken:
        relation.step(replay, step)
    relation.enabled(replay)  # settle mu as the walk's last call did
    relation.enabled(state)
    assert replay.tableau.key() == state.tableau.key()
    assert replay.frames == state.frames and replay.bound == state.bound
