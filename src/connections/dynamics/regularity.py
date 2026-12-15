"""Regularity: no literal twice on a branch.

Letz and Stenz's regularity is a property of the tableau: no branch holds
the same literal twice under the substitution, the connected literals
included. leanCoP checks something weaker, when it takes up a goal: the
goal and its open siblings must not be identical to a literal on the
goal's path; later bindings are not rechecked. The first is the proof
relation's (D40); the second is kept as the switch for the parity with
leanCoP.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from typing import TYPE_CHECKING

from connections.dynamics.bindings import Key
from connections.dynamics.labels import Path

if TYPE_CHECKING:
    from connections.dynamics.tableau import Tableau


def regular(tableau: Tableau) -> bool:
    """Letz and Stenz: no branch with the same literal twice."""

    for node in tableau.nodes():
        for ancestor in tableau.ancestors(node):
            if tableau.same_literal(node, ancestor):
                return False
    return True


@dataclass(frozen=True, slots=True)
class RegularityIndex:
    """The repetitions a tableau could still come to have, once per state.

    A pair of nodes on one branch with the same signed symbol can only come
    to carry the same literal if the two literals still unify under the
    substitution: more bindings never make non-unifiable terms equal. Those
    pairs are kept, each with the unbound variables of its two literals.
    This is Letz and Stenz's disequation constraints in another form: a pair
    that cannot unify any more can never be violated and is left out.
    """

    pairs: list[tuple[Path, Path, frozenset[Key]]] = field(default_factory=list)


def regular_after(
    tableau: Tableau,
    new_nodes: Sequence[Path],
    bound: Iterable[Key],
    index: RegularityIndex,
) -> bool:
    """Letz and Stenz's regularity after a step, given it held before.

    A repeat can only come from a node the step added, against a node above
    it, or from a pair of ``index`` one of whose variables the step bound;
    only those are compared, under the step's bindings.
    """

    for node in new_nodes:
        symbol = tableau.literal(node).signed_symbol
        for ancestor in tableau.ancestors(node):
            if tableau.literal(
                ancestor
            ).signed_symbol == symbol and tableau.same_literal(node, ancestor):
                return False
    bound = set(bound)
    if bound:
        for node, ancestor, keys in index.pairs:
            if not keys.isdisjoint(bound) and tableau.same_literal(node, ancestor):
                return False
    return True


def regularity_index(tableau: Tableau) -> RegularityIndex:
    """The pairs on a branch that could still come to repeat a literal."""

    index = RegularityIndex()
    bindings = tableau.bindings
    for node in tableau.nodes():
        symbol = tableau.literal(node).signed_symbol
        for ancestor in tableau.ancestors(node):
            if tableau.literal(ancestor).signed_symbol != symbol:
                continue
            added = bindings.unify(tableau.term(node), tableau.term(ancestor))
            if added is None:
                continue
            bindings.forget(added)
            keys = bindings.free_keys(*tableau.term(node)) | bindings.free_keys(
                *tableau.term(ancestor)
            )
            index.pairs.append((node, ancestor, frozenset(keys)))
    return index


def leancop_admits(tableau: Tableau, goal: Path) -> bool:
    """leanCoP's check when it takes up ``goal`` (leancop21.pl, line 58)."""

    path = tableau.ancestors(goal)
    if not path:
        return True
    siblings = [goal] + [
        node
        for node in tableau.children(goal[:-1])
        if node != goal and tableau.is_open(node)
    ]
    return not any(
        tableau.same_literal(sibling, ancestor)
        for sibling in siblings
        for ancestor in path
    )


__all__ = [
    "RegularityIndex",
    "leancop_admits",
    "regular",
    "regular_after",
    "regularity_index",
]
