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

from collections.abc import Iterable, Mapping

from connections.relations.proof.inferences import Path
from connections.relations.proof.tableau import Tableau
from connections.syntax.unify import Key


def regular(tableau: Tableau) -> bool:
    """Letz and Stenz: no branch with the same literal twice."""

    for node in tableau.nodes():
        for ancestor in tableau.ancestors(node):
            if tableau.same_literal(node, ancestor):
                return False
    return True


def regular_after(
    tableau: Tableau,
    new_nodes: Iterable[Path],
    bound: Iterable[Key],
    occurrences: Mapping[Key, list[Path]],
) -> bool:
    """Letz and Stenz's regularity after a step, given it held before.

    A branch can only come to hold a literal twice through a node the step
    added, or through a node whose term stood on a variable the step bound
    (``occurrences``: the nodes on each unbound variable before the step).
    Only those nodes are checked, against the nodes above and below them.
    """

    affected = set(new_nodes)
    for key in bound:
        affected.update(occurrences.get(key, ()))
    for node in affected:
        for ancestor in tableau.ancestors(node):
            if tableau.same_literal(node, ancestor):
                return False
        for descendant in tableau.below(node):
            if tableau.same_literal(descendant, node):
                return False
    return True


def occurrences(tableau: Tableau) -> dict[Key, list[Path]]:
    """For each unbound variable, the nodes whose term stands on it."""

    found: dict[Key, list[Path]] = {}
    for node in tableau.nodes():
        for key in tableau.bindings.free_keys(*tableau.term(node)):
            found.setdefault(key, []).append(node)
    return found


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


__all__ = ["leancop_admits", "occurrences", "regular", "regular_after"]
