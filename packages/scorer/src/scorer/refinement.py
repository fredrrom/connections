"""Colour refinement that mirrors a network as it computes.

Two candidates with equal colours after λ rounds get equal scores under
every weight setting of a λ-round network of the mirrored kind, so the
colours bound what such a network can tell apart. The bound is tight only
if the refinement aggregates as the network does:

- ``aggregation``: a mean sees the distribution of neighbour colours, a
  sum (or a mean beside a sum or a degree scaler) the multiset, a max the
  set.
- ``position``: ``exact`` when the message depends on the position and the
  sender jointly (rotary positions, a matrix per position, a nonlinearity
  per edge); ``additive`` when a position vector is added before a linear
  map, so the aggregate splits into the senders' colours and the positions
  separately and f(a,b) cannot be told from f(b,a); ``none`` ignores it.
- ``directions``: which (relation, direction) pairs carry messages. The
  matrix tier never receives messages from the tableau, so its colours are
  computed once per problem and frozen; the tableau tier reads them.

Each round a node's new colour is its old colour with the aggregate of
every slot, the self-transform and residual of the network. Colours are
interned in one table per refiner, so they compare across states and
problems.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from functools import reduce
from typing import Any, Literal

from scorer.graphs import (
    MATRIX_RELATIONS,
    RELATIONS,
    TABLEAU_RELATIONS,
    MatrixTier,
    TableauTier,
)

Aggregation = Literal["max", "mean", "sum"]
Position = Literal["exact", "additive", "none"]
Slot = tuple[str, str]  # (relation, "fwd" or "rev")

BOTH: tuple[Slot, ...] = tuple((name, d) for name in RELATIONS for d in ("fwd", "rev"))
# Ancestors to descendants inside the tableau; the matrix tier keeps both.
DOWN: tuple[Slot, ...] = tuple(
    (name, d) for name in MATRIX_RELATIONS for d in ("fwd", "rev")
) + (("instance", "rev"), ("parent", "fwd"), ("path", "fwd"))


@dataclass(frozen=True, slots=True)
class Mirror:
    name: str
    aggregation: Aggregation = "mean"
    position: Position = "exact"
    slots: tuple[Slot, ...] = DOWN


# The network in ``imitation.model``: mean per relation, the position
# embedding added before the relation's linear map, every relation in both
# directions, the tableau tier in both directions.
CURRENT_NETWORK = Mirror(
    name="current-net", aggregation="mean", position="additive", slots=BOTH
)
# The minimal network: mean, rotary positions, one-way flow in the tableau.
M0_NETWORK = Mirror(name="m0-net", aggregation="mean", position="exact", slots=DOWN)


_Incoming = list[list[tuple[int, list[tuple[int, int]]]]]


def _incoming(
    node_count: int,
    offset: int,
    edges: dict[str, list[tuple[int, int, int]]],
    relations: Sequence[str],
    slots: Sequence[Slot],
    receives: range,
) -> _Incoming:
    """Per receiving node: (slot index, [(sender, position)]) in slot order."""

    active = [slot for slot in slots if slot[0] in relations]
    table: list[dict[int, list[tuple[int, int]]]] = [{} for _ in range(node_count)]
    for slot_index, (relation, direction) in enumerate(active):
        for source, destination, position in edges.get(relation, ()):
            sender, receiver = (
                (source, destination) if direction == "fwd" else (destination, source)
            )
            if receiver in receives:
                table[receiver - offset].setdefault(slot_index, []).append(
                    (sender, position)
                )
    return [sorted(entry.items()) for entry in table]


def _reduce(keys: list[Any], aggregation: Aggregation) -> tuple[Any, ...]:
    if aggregation == "max":
        return tuple(sorted(set(keys)))
    counts = Counter(keys)
    if aggregation == "sum":
        return tuple(sorted(counts.items()))
    divisor = reduce(math.gcd, counts.values())
    return tuple(sorted((key, count // divisor) for key, count in counts.items()))


class Refiner:
    """Colour refinement under one mirror, with one table of colours."""

    def __init__(self, mirror: Mirror) -> None:
        self.mirror = mirror
        self._table: dict[Any, int] = {}

    def intern(self, signature: Any) -> int:
        colour = self._table.get(signature)
        if colour is None:
            colour = len(self._table)
            self._table[signature] = colour
        return colour

    @property
    def colour_count(self) -> int:
        return len(self._table)

    def _aggregate(
        self, incoming: list[tuple[int, list[tuple[int, int]]]], colour_of
    ) -> tuple[Any, ...]:
        mirror = self.mirror
        parts: list[Any] = []
        for slot_index, senders in incoming:
            if mirror.position == "exact":
                keys: list[Any] = [
                    (position, colour_of(sender)) for sender, position in senders
                ]
                parts.append((slot_index, _reduce(keys, mirror.aggregation)))
            elif mirror.position == "additive":
                colours = [colour_of(sender) for sender, _ in senders]
                positions = [position for _, position in senders]
                parts.append(
                    (
                        slot_index,
                        _reduce(colours, mirror.aggregation),
                        _reduce(positions, mirror.aggregation),
                    )
                )
            else:
                keys = [colour_of(sender) for sender, _ in senders]
                parts.append((slot_index, _reduce(keys, mirror.aggregation)))
        return tuple(parts)

    def matrix_colours(self, tier: MatrixTier, rounds: int) -> list[list[int]]:
        """Colours of the matrix tier after 0..rounds rounds."""

        count = len(tier)
        incoming = _incoming(
            count, 0, tier.edges, MATRIX_RELATIONS, self.mirror.slots, range(count)
        )
        colours = [[self.intern(("init", label)) for label in tier.labels]]
        for _ in range(rounds):
            previous = colours[-1]
            colours.append(
                [
                    self.intern(
                        (
                            previous[node],
                            self._aggregate(incoming[node], previous.__getitem__),
                        )
                    )
                    for node in range(count)
                ]
            )
        return colours

    def tableau_colours(
        self,
        tier: TableauTier,
        frozen: Sequence[int],
        rounds: int,
        incoming: _Incoming | None = None,
    ) -> list[list[int]]:
        """Goal colours after 0..rounds rounds, reading frozen matrix colours."""

        offset = len(frozen)
        count = len(tier.labels)
        if incoming is None:
            incoming = self.tableau_incoming(tier, offset)
        colours = [[self.intern(("init", label)) for label in tier.labels]]
        for _ in range(rounds):
            previous = colours[-1]

            def colour_of(node: int, previous: list[int] = previous) -> int:
                return frozen[node] if node < offset else previous[node - offset]

            colours.append(
                [
                    self.intern(
                        (previous[goal], self._aggregate(incoming[goal], colour_of))
                    )
                    for goal in range(count)
                ]
            )
        return colours

    def tableau_incoming(self, tier: TableauTier, offset: int) -> _Incoming:
        count = len(tier.labels)
        return _incoming(
            count,
            offset,
            tier.edges,
            TABLEAU_RELATIONS,
            self.mirror.slots,
            range(offset, offset + count),
        )

    def candidate_colours(
        self,
        tier: TableauTier,
        matrix: Sequence[int],
        goals: Sequence[int],
    ) -> list[int]:
        offset = len(matrix)

        def colour_of(node: int) -> int:
            if node < 0:
                return -1
            return matrix[node] if node < offset else goals[node - offset]

        return [
            self.intern(("candidate", kind, colour_of(source), colour_of(target)))
            for kind, source, target in tier.candidates
        ]


__all__ = [
    "BOTH",
    "CURRENT_NETWORK",
    "DOWN",
    "M0_NETWORK",
    "Mirror",
    "Refiner",
]
