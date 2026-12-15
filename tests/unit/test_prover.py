from __future__ import annotations

import random

from connections.problem.matrix import Clause, Literal, Matrix
from connections.policies import leancop, undo, undo_weights, uniform
from connections.prover import replay, run
from connections.syntax.formula import Atom, Function, Term, Variable
from connections.dynamics import DfsSettings, DfsTableau, Start, Tableau, Undo
from tests.unit.dynamics.cases import MATRICES

X = Variable("X")
a = Function("a")


def lit(symbol: str, *args: Term, positive: bool = True) -> Literal:
    return Literal(atom=Atom(symbol, tuple(args)), polarity=positive)


def neg(symbol: str, *args: Term) -> Literal:
    return lit(symbol, *args, positive=False)


def matrix(*clauses: tuple[Literal, ...]) -> Matrix:
    return Matrix(tuple(Clause(literals) for literals in clauses))


PROVABLE = matrix((lit("p", a),), (neg("p", X), lit("q", X)), (neg("q", a),))
ID = DfsSettings(iterative_deepening=True)


def test_leancop_on_dfs_with_id_proves_and_replay_gives_the_same_states() -> None:
    search = run(DfsTableau(PROVABLE, dfs=ID), leancop, 100)

    assert search.verdict == "proved"
    assert search.steps == len(search.labels) and search.undos > 0
    x = DfsTableau(PROVABLE, dfs=ID)
    for state, actions, label in replay(x, search.labels):
        assert actions[0] == label
        assert state is x
    assert x.closed


def test_a_search_is_fixed_by_its_seed() -> None:
    first = run(Tableau(PROVABLE), uniform(random.Random(3)), 50)
    again = run(Tableau(PROVABLE), uniform(random.Random(3)), 50)

    assert first.labels == again.labels and first.verdict == again.verdict


def test_the_budget_and_exhaustion_verdicts() -> None:
    looping = matrix((lit("p", a),), (neg("p", X), lit("p", Function("f", (X,)))))
    assert run(DfsTableau(looping, dfs=ID), leancop, 40).verdict == "budget"

    hopeless = DfsTableau(matrix((lit("p"),), (neg("q"),)))
    assert run(hopeless, leancop, 40).verdict == "exhausted"


def test_replay_rebuilds_the_actions_of_every_state() -> None:
    walk = Tableau(MATRICES["walk"]())
    rng = random.Random(1)
    seen, labels = [], []
    for _ in range(30):
        actions = walk.actions()
        if not actions or walk.closed:
            break
        seen.append(list(actions))
        labels.append(rng.choice(actions))
        walk.apply(labels[-1])

    replayed = [
        list(actions) for _, actions, _ in replay(Tableau(MATRICES["walk"]()), labels)
    ]

    assert len(seen) == 30 and replayed == seen


def test_pi_undo_prefers_undo_on_large_tableaux_only() -> None:
    x = Tableau(matrix((lit("p"), lit("q")), (neg("p"),), (neg("q"),)))
    x.apply(Start(0))
    actions = x.actions()

    weights = undo_weights(x, actions, c=1, delta=0.1)

    assert abs(sum(weights) - 1) < 1e-9
    undo_weight = sum(w for w, s in zip(weights, actions) if isinstance(s, Undo))
    assert abs(undo_weight - 0.6) < 1e-9
    assert undo_weights(x, actions, c=5, delta=0.1) == [1 / len(actions)] * len(actions)
    assert undo(random.Random(0), c=1)(x, actions) in actions
