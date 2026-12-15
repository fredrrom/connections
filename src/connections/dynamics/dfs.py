"""Depth-first search: the tableau with marks, x = (s, mu) (D56).

The state is a tableau together with what DFS remembers, kept as marks: at
a goal, the inferences tried there and whether a cut exhausted it; for each
inference, whether a cut covers it; the order in which the inferences were
made (the trail); and the bound of iterative deepening with the state of the
round. Every step is a step of -||- with the same label: ``apply`` makes it
on the tableau first and then updates the marks.

The goals DFS works on are the open children of the latest start or
extension that still has an open child (the root on the empty tableau): the
goals the last committed inference introduced (D18). The steps offered are
the untried inferences at those goals. When one of them has none left, the
only step is the undo of the last inference. The marks are chronological:
each is stamped with the length of the trail when it was made, and the undo
of the inference at position t drops every mark stamped after t, so the
marks are those of the state before the inference, with the inference
itself counted as tried at its goal. At the empty tableau with every start
tried a round ends: iterative deepening raises the bound and starts again
if the bound pruned something in the round, and otherwise the search stops;
with no bound the search stops.

The restrictions are leanCoP 2.1's: the bound on the path length of the goal
an extension acts on, leanCoP's start literal counted as an ancestor, ground
clauses exempt (leancop21.pl, lines 43-50, 66); cut (line 70); comp(k) (line
48). Early backtracking is ours (D39): the undo of the last inference at
every state; it counts as tried, and is not the bound pruning (D43).
"""

from __future__ import annotations

from dataclasses import dataclass

from connections.problem.matrix import Matrix
from connections.dynamics.labels import (
    ROOT,
    Extension,
    Inference,
    Label,
    Path,
    Start,
    Undo,
)
from connections.dynamics.regularity import RegularityIndex
from connections.dynamics.settings import DfsSettings, ProofSettings
from connections.dynamics.tableau import Tableau


@dataclass(frozen=True, slots=True)
class _Options:
    labels: list[Label]
    pruned_at: dict[Path, bool]
    forced_by: Path | None


class DfsTableau(Tableau):
    """A tableau marked by depth-first search, with ID, cut and comp(k)."""

    __slots__ = (
        "dfs",
        "bound",
        "pruned",
        "complete",
        "stopped",
        "rounds",
        "_made",
        "_tried",
        "_exhausted",
        "_cut",
        "_marks",
        "_options",
    )

    def __init__(
        self,
        matrix: Matrix,
        settings: ProofSettings | None = None,
        dfs: DfsSettings | None = None,
    ) -> None:
        super().__init__(matrix, settings)
        self.dfs = dfs if dfs is not None else DfsSettings()
        self.bound: int | None = 1 if self.dfs.iterative_deepening else None
        self.pruned = False
        self.complete = False
        self.stopped = False
        self.rounds = 1
        self._made: list[Inference] = []
        self._tried: dict[Path, set[Inference]] = {}
        self._exhausted: set[Path] = set()
        self._cut: set[Path] = set()
        self._marks: list[tuple[int, Path, Inference | None]] = []
        self._options: _Options | None = None
        self._end_rounds()

    # The steps.

    def actions(self) -> list[Label]:
        """The untried inferences at the goals worked on, or the forced undo."""

        return self._current_options().labels

    def apply(self, label: Label) -> None:
        """Make an offered step on the tableau, then update the marks."""

        options = self._current_options()
        if label not in options.labels:
            raise ValueError(f"{label} is not offered")
        self._options = None
        if isinstance(label, Undo):
            if options.forced_by is not None:
                self.pruned |= options.pruned_at.get(options.forced_by, False)
            self._undo_last()
        else:
            self.pruned |= options.pruned_at.get(label.goal, False)
            self._infer(label)
        self._end_rounds()

    @property
    def trail(self) -> tuple[Inference, ...]:
        """The inferences of the tableau in the order they were made."""

        return tuple(self._made)

    # What the marks say, read only.

    def tried(self, goal: Path) -> frozenset[Inference]:
        """The inferences tried at ``goal`` since it was last taken up."""

        return frozenset(self._tried.get(goal, ()))

    def exhausted(self, goal: Path) -> bool:
        """Whether a cut took away what was left to try at ``goal``."""

        return goal in self._exhausted

    def cut_covers(self, goal: Path) -> bool:
        """Whether the inference at ``goal`` lies under a cut."""

        return goal in self._cut

    def beyond_bound(self, inference: Inference) -> bool:
        """Whether the bound of iterative deepening withholds the inference."""

        return self._beyond_bound(inference)

    def forced_by(self) -> Path | None:
        """The goal with nothing left to try that forces the undo, if any."""

        return self._current_options().forced_by

    def _infer(self, inference: Inference) -> None:
        self._mark(len(self._made), inference.goal, inference)
        self._made.append(inference)
        super().apply(inference)
        if self.dfs.cut and not self.complete:
            self._mark_cut(inference.goal)

    def _undo_last(self) -> None:
        inference = self._made.pop()
        stamp = len(self._made)
        cut = inference.goal in self._cut
        self._cut.discard(inference.goal)
        super().apply(Undo(inference))
        while self._marks and self._marks[-1][0] > stamp:
            _, goal, tried = self._marks.pop()
            if tried is None:
                self._exhausted.discard(goal)
            else:
                self._tried[goal].discard(tried)
        if cut:
            self._mark(stamp, inference.goal, None)

    def _mark(self, stamp: int, goal: Path, tried: Inference | None) -> None:
        """Mark ``tried`` as tried at ``goal``, or the goal exhausted (None)."""

        self._marks.append((stamp, goal, tried))
        if tried is None:
            self._exhausted.add(goal)
        else:
            self._tried.setdefault(goal, set()).add(tried)

    def _mark_cut(self, goal: Path) -> None:
        """Cut every goal the last inference solved, from ``goal`` upward."""

        for node in [goal, *self.ancestors(goal)]:
            if not self.solved(node):
                break
            for made in self._made:
                if made.goal[: len(node)] == node:
                    self._cut.add(made.goal)

    # The steps offered.

    def goals(self) -> tuple[Path, ...]:
        """The goals worked on: the open children of the latest start or
        extension that has one; the root on the empty tableau."""

        for inference in reversed(self._made):
            if isinstance(inference, (Start, Extension)):
                goals = tuple(
                    child
                    for child in self.children(inference.goal)
                    if self.is_open(child)
                )
                if goals:
                    return goals
        return () if self.started else (ROOT,)

    def _current_options(self) -> _Options:
        if self._options is None:
            self._options = self._compute_options()
        return self._options

    def _compute_options(self) -> _Options:
        goals = self.goals()
        if self.stopped or not goals:
            return _Options([], {}, None)
        index = self.regularity_index()
        labels: list[Label] = []
        pruned_at: dict[Path, bool] = {}
        for goal in goals:
            available: list[Label] = []
            pruned = False
            if goal not in self._exhausted:
                tried = self._tried.get(goal, set())
                for inference in self.inferences_at(goal, index):
                    if inference in tried:
                        continue
                    if self._beyond_bound(inference):
                        pruned = True
                        continue
                    available.append(inference)
            pruned_at[goal] = pruned
            if not available:
                forced: list[Label] = [Undo(self._made[-1])] if self._made else []
                return _Options(forced, pruned_at, goal)
            labels.extend(available)
        if self.dfs.early_backtracking and not self.complete and self._made:
            labels.append(Undo(self._made[-1]))
        return _Options(labels, pruned_at, None)

    def _beyond_bound(self, inference: Inference) -> bool:
        if self.bound is None or not isinstance(inference, Extension):
            return False
        if self.matrix.clauses[inference.clause].is_ground:
            return False
        return len(inference.goal) >= self.bound

    # The end of a round.

    def _end_rounds(self) -> None:
        """At the empty tableau with every start tried, the next round."""

        while (
            not self.started
            and not self.stopped
            and all(
                start in self._tried.get(ROOT, set())
                for start in self.inferences_at(ROOT, RegularityIndex())
            )
        ):
            self._next_round()

    def _next_round(self) -> None:
        k = self.dfs.completeness_bound
        if self.bound is None:
            self.stopped = True
        elif k is not None and not self.complete and self.bound == k:
            self._round(bound=1, complete=True)
        elif (k is not None and not self.complete) or self.pruned:
            self._round(bound=self.bound + 1, complete=self.complete)
        else:
            self.stopped = True

    def _round(self, *, bound: int, complete: bool) -> None:
        self._tried.clear()
        self._exhausted.clear()
        self._marks.clear()
        self.bound = bound
        self.pruned = False
        self.complete = complete
        self.rounds += 1


__all__ = ["DfsTableau"]
