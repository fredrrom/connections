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


@dataclass(frozen=True, slots=True)
class RegularityIndex:
    """What the regularity check of one tableau needs, computed once per state.

    ``occurrences``: for each unbound variable, the nodes whose term stands
    on it. ``forms``: each node's literal under the substitution, as a
    hashable value (two literals are the same exactly when their forms are
    equal), and ``by_form`` the nodes of each form.
    """

    occurrences: dict[Key, list[Path]] = field(default_factory=dict)
    forms: dict[Path, object] = field(default_factory=dict)
    by_form: dict[object, list[Path]] = field(default_factory=dict)


def regular_after(
    tableau: Tableau,
    new_nodes: Sequence[Path],
    bound: Iterable[Key],
    index: RegularityIndex,
) -> bool:
    """Letz and Stenz's regularity after a step, given it held before.

    A branch can only come to hold a literal twice through a node the step
    added, or through a node whose term stood on a variable the step bound:
    the affected nodes. Their literals are taken again under the step's
    bindings; a repeat is an affected node with the form of another node on
    its branch, affected or not.
    """

    affected = set(new_nodes)
    for key in bound:
        affected.update(index.occurrences.get(key, ()))
    groups: dict[object, list[Path]] = {}
    for node in affected:
        form = _form(tableau, node)
        for other in index.by_form.get(form, ()):
            if other not in affected and _on_one_branch(node, other):
                return False
        groups.setdefault(form, []).append(node)
    for nodes in groups.values():
        for i, node in enumerate(nodes):
            for other in nodes[i + 1 :]:
                if _on_one_branch(node, other):
                    return False
    return True


def regularity_index(tableau: Tableau) -> RegularityIndex:
    """The index of the tableau's nodes for ``regular_after``."""

    index = RegularityIndex()
    for node in tableau.nodes():
        for key in tableau.bindings.free_keys(*tableau.term(node)):
            index.occurrences.setdefault(key, []).append(node)
        form = _form(tableau, node)
        index.forms[node] = form
        index.by_form.setdefault(form, []).append(node)
    return index


def _form(tableau: Tableau, node: Path) -> object:
    return tableau.literal(node).polarity, tableau.bindings.resolve(*tableau.term(node))


def _on_one_branch(left: Path, right: Path) -> bool:
    shorter, longer = (left, right) if len(left) <= len(right) else (right, left)
    return longer[: len(shorter)] == shorter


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
