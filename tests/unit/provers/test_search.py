from __future__ import annotations

from connections.problem.matrix import Clause, Literal, Matrix
from connections.provers import (
    LeanCopPolicy,
    Observation,
    Prover,
    UndoPolicy,
    UniformPolicy,
    replay,
)
from connections.relations.proof import Start, SymmetricClosure, Undo
from connections.relations.search.dfs import DepthFirst, DfsSettings
from connections.syntax.formula import Atom, Function, Term, Variable

X, Y = Variable("X"), Variable("Y")
a = Function("a")


def lit(symbol: str, *args: Term, positive: bool = True) -> Literal:
    return Literal(atom=Atom(symbol, tuple(args)), polarity=positive)


def neg(symbol: str, *args: Term) -> Literal:
    return lit(symbol, *args, positive=False)


def matrix(*clauses: tuple[Literal, ...]) -> Matrix:
    return Matrix(tuple(Clause(literals) for literals in clauses))


PROVABLE = matrix((lit("p", a),), (neg("p", X), lit("q", X)), (neg("q", a),))


def test_leancop_on_dfs_with_id_proves_and_replay_gives_the_same_state() -> None:
    relation = DepthFirst(PROVABLE, settings=DfsSettings(iterative_deepening=True))
    prover = Prover(relation, LeanCopPolicy())

    search = prover.search(100, record=True)

    assert search.verdict == "proved"
    assert search.trace is not None and len(search.trace) == search.steps
    assert search.inferences + search.undos == search.steps
    state = replay(relation, search.trace)
    assert state.tableau.success
    assert search.proof_inferences == len(state.tableau.inferences)


def test_a_search_is_fixed_by_its_seed_and_recording_changes_nothing() -> None:
    prover = Prover(SymmetricClosure(PROVABLE), UniformPolicy())

    first = prover.search(50, seed=3, record=True)
    again = prover.search(50, seed=3, record=True)
    fast = prover.search(50, seed=3)

    assert first.trace == again.trace
    assert (fast.verdict, fast.steps, fast.inferences, fast.undos) == (
        first.verdict,
        first.steps,
        first.inferences,
        first.undos,
    )
    assert fast.trace is None


def test_the_budget_and_exhaustion_verdicts() -> None:
    looping = matrix((lit("p", a),), (neg("p", X), lit("p", Function("f", (X,)))))
    relation = DepthFirst(looping, settings=DfsSettings(iterative_deepening=True))
    assert Prover(relation, LeanCopPolicy()).search(40).verdict == "budget"

    hopeless = DepthFirst(matrix((lit("p"),), (neg("q"),)))
    search = Prover(hopeless, LeanCopPolicy()).search(40)
    assert search.verdict == "exhausted"


def test_pi_undo_prefers_undo_on_large_tableaux_only() -> None:
    relation = SymmetricClosure(matrix((lit("p"), lit("q")), (neg("p"),), (neg("q"),)))
    tableau = relation.initial()
    relation.step(tableau, Start(0))
    steps = relation.enabled(tableau)
    policy = UndoPolicy(c=1, delta=0.1)

    weights = policy.distribution(Observation(tableau, steps))

    assert abs(sum(weights) - 1) < 1e-9
    undo_weight = sum(w for w, s in zip(weights, steps) if isinstance(s, Undo))
    assert abs(undo_weight - 0.6) < 1e-9
    small = UndoPolicy(c=5).distribution(Observation(tableau, steps))
    assert small == [1 / len(steps)] * len(steps)
