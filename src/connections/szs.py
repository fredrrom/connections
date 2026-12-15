"""The verdict of a search as an SZS status.

A closed tableau proves the problem: ``Theorem``, or ``Unsatisfiable`` for a
problem without a conjecture. A search that ran out of its step budget
gives ``ResourceOut``, and one stopped by the wall-clock guard ``Timeout``.
A search with no step left says the problem has no proof only with a
warrant: the search was a systematic search of a complete fragment. Cut and
early backtracking forfeit the warrant, unless the last round ran without
them (comp(k)); so does a conjecture start, which is complete only for
consistent axioms. With iterative deepening the search stops only after a
round the bound pruned nothing in, so the warrant holds of the last round.
Ignoring factorization keeps it. Without a warrant the status is
``GaveUp``. The statuses are those of the SZS ontology (Sutcliffe, Schulz,
Claessen and Van Gelder 2006).
"""

from __future__ import annotations

from enum import Enum

from connections.dynamics import DfsTableau, Tableau
from connections.prover import Search


class SZSStatus(str, Enum):
    THEOREM = "Theorem"
    UNSATISFIABLE = "Unsatisfiable"
    COUNTER_SATISFIABLE = "CounterSatisfiable"
    SATISFIABLE = "Satisfiable"
    RESOURCE_OUT = "ResourceOut"
    TIMEOUT = "Timeout"
    GAVE_UP = "GaveUp"


def status(search: Search, x: Tableau) -> SZSStatus:
    """The status of a search that ended in ``x``."""

    has_conjecture = bool(x.matrix.source_has_conjecture)
    if search.verdict == "proved":
        return SZSStatus.THEOREM if has_conjecture else SZSStatus.UNSATISFIABLE
    if search.verdict == "budget":
        return SZSStatus.RESOURCE_OUT
    if search.verdict == "time":
        return SZSStatus.TIMEOUT
    if not warranted(x):
        return SZSStatus.GAVE_UP
    return SZSStatus.COUNTER_SATISFIABLE if has_conjecture else SZSStatus.SATISFIABLE


def warranted(x: Tableau) -> bool:
    """Whether a search with no step left in ``x`` searched a complete fragment."""

    if x.settings.start != "positive":
        return False
    if isinstance(x, DfsTableau):
        incomplete = x.dfs.cut or x.dfs.early_backtracking
        return not incomplete or x.complete
    return True


__all__ = ["SZSStatus", "status", "warranted"]
