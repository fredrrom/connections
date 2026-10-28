"""Is a tie a symmetry? Individualisation and refinement on one graph.

Two candidates that keep one colour after every round may be exchanged by
an automorphism of the observation, in which case no network can or should
tell them apart, or the observation may separate them while the network
cannot. To decide, the candidate's source and target are given colours of
their own, in one copy for each candidate, and both copies are refined to
stability with the finest aggregation (multisets of exact positions and
colours, every edge in both directions, both tiers together). Different
colour histograms prove that no automorphism maps one candidate to the
other. Equal histograms mean refinement cannot prove it either, which in
practice almost always means they are symmetric.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from scorer.graphs import MatrixTier, TableauTier

_Edges = list[
    list[tuple[int, int, int, int]]
]  # per node: (slot, direction, other, position)


def _graph(matrix: MatrixTier, tableau: TableauTier) -> tuple[list[Any], _Edges]:
    labels: list[Any] = [*matrix.labels, *tableau.labels]
    adjacency: _Edges = [[] for _ in labels]
    relations = sorted({*matrix.edges, *tableau.edges})
    for slot, relation in enumerate(relations):
        for edges in (matrix.edges.get(relation, ()), tableau.edges.get(relation, ())):
            for source, destination, position in edges:
                adjacency[destination].append((slot, 0, source, position))
                adjacency[source].append((slot, 1, destination, position))
    return labels, adjacency


def _stable(
    labels: list[Any], adjacency: _Edges, marks: dict[int, str], table: dict[Any, int]
) -> Counter:
    def intern(signature: Any) -> int:
        colour = table.get(signature)
        if colour is None:
            colour = table[signature] = len(table)
        return colour

    colours = [
        intern(("init", marks.get(node), label)) for node, label in enumerate(labels)
    ]
    classes = len(set(colours))
    while True:
        colours = [
            intern(
                (
                    colours[node],
                    tuple(
                        sorted(
                            (slot, d, position, colours[other])
                            for slot, d, other, position in adjacency[node]
                        )
                    ),
                )
            )
            for node in range(len(labels))
        ]
        refined = len(set(colours))
        if refined == classes:
            return Counter(colours)
        classes = refined


def symmetric(
    matrix: MatrixTier,
    tableau: TableauTier,
    first: tuple[str, int, int],
    second: tuple[str, int, int],
) -> bool:
    """Whether individualisation and refinement fail to tell two candidates apart."""

    if first[0] != second[0]:
        return False
    labels, adjacency = _graph(matrix, tableau)
    table: dict[Any, int] = {}

    def marks(candidate: tuple[str, int, int]) -> dict[int, str]:
        _, source, target = candidate
        out = {source: "source"}
        if target >= 0:
            out[target] = "target" if target != source else "source+target"
        return out

    return _stable(labels, adjacency, marks(first), table) == _stable(
        labels, adjacency, marks(second), table
    )


__all__ = ["symmetric"]
