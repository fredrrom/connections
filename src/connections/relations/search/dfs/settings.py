"""The settings of the DFS family."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class DfsSettings:
    """Which restrictions DFS applies, as leanCoP 2.1 does (D37, D39).

    ``iterative_deepening``: a bound on the path length of a goal an
    extension acts on, raised round by round (ground clauses exempt; the
    search stops when the bound pruned nothing in a round). ``cut``: once a
    goal is solved, the alternatives of its solution are gone.
    ``early_backtracking``: the undo of the last inference is offered at
    every state, not only when forced. ``completeness_bound``: comp(k),
    when the bound reaches k, restart from bound 1 with cut and early
    backtracking off; it needs ID and one of them.
    """

    iterative_deepening: bool = False
    cut: bool = False
    early_backtracking: bool = False
    completeness_bound: int | None = None

    def __post_init__(self) -> None:
        if self.completeness_bound is not None and not (
            self.iterative_deepening and (self.cut or self.early_backtracking)
        ):
            raise ValueError("comp(k) needs ID and cut or early backtracking")


__all__ = ["DfsSettings"]
