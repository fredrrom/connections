"""Matrices, settings and walks shared by the tableau tests.

The golden traces (tests/fixtures/golden_traces.json) were recorded from
the relations the tableau package replaced, on these matrices and settings:
a uniform random walk, its labels and, at every state, the actions offered.
"""

from __future__ import annotations

import hashlib
import random
from collections.abc import Callable
from typing import Any

from connections.problem.matrix import Clause, Literal, Matrix
from connections.syntax.formula import Atom, Function, Term, Variable
from connections.dynamics import (
    DfsSettings,
    DfsTableau,
    Extension,
    Factorization,
    Label,
    Path,
    ProofSettings,
    Reduction,
    Start,
    Tableau,
    Undo,
)

X, Y, Z = Variable("X"), Variable("Y"), Variable("Z")
a, b = Function("a"), Function("b")


def f(term: Term) -> Term:
    return Function("f", (term,))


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


MATRICES: dict[str, Callable[[], Matrix]] = {
    "walk": lambda: matrix(
        (lit("p", X), lit("q", X)),
        (neg("p", a),),
        (neg("p", f(Y)), lit("p", Y)),
        (neg("q", Z), lit("r", Z)),
        (neg("r", a),),
        (neg("q", f(X)), neg("p", X)),
    ),
    "regularity": lambda: matrix(
        (lit("p", X), lit("q", X), lit("p", f(X))),
        (neg("p", a), lit("q", a)),
        (neg("p", f(Y)), lit("p", Y), lit("q", Y)),
        (neg("q", Z), lit("p", Z)),
        (neg("q", f(X)), neg("p", X)),
    ),
    "cut": lambda: matrix(
        (lit("p", X), lit("q", X)),
        (neg("p", a),),
        (neg("p", b),),
        (neg("q", b),),
    ),
    "conjecture": lambda: matrix(
        (lit("p", X), lit("q", X)),
        (neg("p", a), lit("r", a)),
        (neg("q", Y), neg("r", Y)),
        (neg("q", a), lit("p", f(a))),
        (lit("r", f(X)), neg("p", X)),
        conjecture=(2,),
    ),
}

PROOF_SETTINGS: dict[str, ProofSettings] = {
    "default": ProofSettings(),
    "leancop": ProofSettings(regularity="leancop"),
    "none-unify": ProofSettings(regularity="none", factorization="unify"),
    "conjecture": ProofSettings(start="conjecture"),
}


def dfs_settings() -> dict[str, DfsSettings]:
    """Every combination of ID, cut and early backtracking, and comp(k)."""

    found: dict[str, DfsSettings] = {}
    for bits in range(8):
        id_, cut, early = bool(bits & 1), bool(bits & 2), bool(bits & 4)
        found[f"id{id_:d}-cut{cut:d}-eb{early:d}"] = DfsSettings(
            iterative_deepening=id_, cut=cut, early_backtracking=early
        )
        if id_ and (cut or early):
            for k in (2, 3):
                found[f"id1-cut{cut:d}-eb{early:d}-comp{k}"] = DfsSettings(
                    iterative_deepening=True,
                    cut=cut,
                    early_backtracking=early,
                    completeness_bound=k,
                )
    return found


DFS_SETTINGS = dfs_settings()


def encode(label: object) -> list[object]:
    """A label as JSON: its kind and its fields, paths as lists.

    Read by field name, so that labels of the replaced relations encode the
    same way.
    """

    name = type(label).__name__
    if name == "Undo":
        return [name, encode(getattr(label, "inference"))]
    if name == "Start":
        return [name, getattr(label, "clause")]
    fields = {
        "Extension": ("goal", "clause", "literal"),
        "Reduction": ("goal", "ancestor"),
        "Factorization": ("goal", "node"),
    }[name]
    return [name, *(_plain(getattr(label, field)) for field in fields)]


def _plain(value: Any) -> object:
    if isinstance(value, tuple):
        return [[clause, literal] for clause, literal in value]
    return value


def _path(value: list[list[int]]) -> Path:
    return tuple((clause, literal) for clause, literal in value)


def decode(data: list[Any]) -> Label:
    """The label JSON ``encode`` gives."""

    name, *fields = data
    if name == "Undo":
        inference = decode(fields[0])
        assert not isinstance(inference, Undo)
        return Undo(inference)
    if name == "Start":
        return Start(fields[0])
    if name == "Extension":
        return Extension(_path(fields[0]), fields[1], fields[2])
    if name == "Reduction":
        return Reduction(_path(fields[0]), _path(fields[1]))
    if name == "Factorization":
        return Factorization(_path(fields[0]), _path(fields[1]))
    raise ValueError(data)


def digest(actions: list[object]) -> str:
    """A short fingerprint of an action list, in order."""

    text = repr([encode(action) for action in actions])
    return hashlib.sha1(text.encode()).hexdigest()[:12]


def walk(x: Tableau, seed: int, steps: int) -> tuple[list[list[object]], list[str]]:
    """A uniform random walk: the labels taken and the actions at each state."""

    rng = random.Random(seed)
    labels: list[list[object]] = []
    digests: list[str] = []
    for _ in range(steps):
        actions = x.actions()
        digests.append(digest(list(actions)))
        if not actions or x.closed:
            break
        label = rng.choice(actions)
        labels.append(encode(label))
        x.apply(label)
    return labels, digests


def closure(name: str, settings: str) -> Tableau:
    return Tableau(MATRICES[name](), PROOF_SETTINGS[settings])


def depth_first(name: str, settings: str) -> DfsTableau:
    return DfsTableau(MATRICES[name](), dfs=DFS_SETTINGS[settings])
