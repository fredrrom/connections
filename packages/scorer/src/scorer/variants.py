"""Named graph variants and network mirrors for the command line.

Graphs climb from ``M0`` one addition at a time, in the order of the
design plan: connection edges, literal-to-symbol edges, path edges. Each
derived feature is tested by the derivability check on the graph without
it rather than as a variant of its own. ``current`` is the graph of
``imitation``; ``current-exact`` keeps its features with exact positions.

A mirror is named aggregation-position-flow: ``flow`` is ``down`` for
ancestors to descendants in the tableau and ``both`` for both directions.
``current-net`` is the network in ``imitation.model`` and ``m0-net`` the
minimal network.
"""

from __future__ import annotations

from dataclasses import replace

from scorer.graphs import CURRENT, M0, GraphSpec
from scorer.refinement import BOTH, CURRENT_NETWORK, DOWN, M0_NETWORK, Mirror

_CONNECTED = M0.plus("M0+conn", relations=["complement"])
_SYMBOLS = _CONNECTED.plus("M0+conn+litsym", relations=["lit_sym"])
_PATH = _SYMBOLS.plus("M0+conn+litsym+path", relations=["path"])

GRAPHS: dict[str, GraphSpec] = {
    spec.name: spec
    for spec in (
        M0,
        _CONNECTED,
        _SYMBOLS,
        _PATH,
        CURRENT,
        replace(CURRENT, name="current-exact", position_buckets=None),
    )
}

MIRRORS: dict[str, Mirror] = {
    f"{aggregation}-{position}-{flow}": Mirror(
        name=f"{aggregation}-{position}-{flow}",
        aggregation=aggregation,
        position=position,
        slots=slots,
    )
    for aggregation in ("max", "mean", "sum")
    for position in ("exact", "additive", "none")
    for flow, slots in (("down", DOWN), ("both", BOTH))
}
MIRRORS["current-net"] = CURRENT_NETWORK
MIRRORS["m0-net"] = M0_NETWORK

__all__ = ["GRAPHS", "MIRRORS"]
