"""Depth-first search on the symmetric closure: the DFS family.

A state is a tableau with ``mu``: a stack of frames, each holding the goals
the inference below it introduced (D18) and what has been tried there; the
trail of the inferences made, each with the stack as it was before it; and
the bound of iterative deepening. Every step is a step of -||- with the same
label: an inference the proof relation allows, or the undo of the last
inference.

The steps offered at a state are the untried inferences at the open goals
of the top frame. When one of those goals has none left, the only step is
the undo of the last inference, and the undone inference counts as tried
where it was made. When the goals of a frame are solved, the search goes
on with the frame below. At the empty tableau, with every start tried, a
round ends: iterative deepening raises the bound and starts again if the
bound pruned something in the round, and otherwise the search stops; with
no bound the search stops.

The restrictions are leanCoP 2.1's: the bound on the path length of the goal
an extension acts on, leanCoP's start literal counted as an ancestor, ground
clauses exempt (leancop21.pl, lines 43-50, 66); cut (line 70); comp(k) (line
48). Early backtracking is ours (D39): the undo of the last inference at
every state; it counts as tried, and is not the bound pruning (D43).
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from connections.problem.matrix import Matrix
from connections.relations.proof import (
    ROOT,
    Extension,
    Inference,
    Path,
    ProofSettings,
    Start,
    Step,
    SymmetricClosure,
    Tableau,
    Undo,
)
from connections.relations.proof.regularity import RegularityIndex
from connections.relations.search.dfs.settings import DfsSettings


@dataclass(frozen=True, slots=True)
class Frame:
    """Goals waiting on one inference, and what has been tried at them."""

    goals: tuple[Path, ...]
    tried: frozenset[Inference] = frozenset()
    exhausted: frozenset[Path] = frozenset()


@dataclass(slots=True)
class Entry:
    """An inference on the trail, with the stack as it was before it."""

    inference: Inference
    frames: tuple[Frame, ...]
    cut: bool = False


@dataclass(slots=True)
class DfsState:
    """x = (s, mu): the tableau, the stack, the trail and the bound."""

    tableau: Tableau
    frames: tuple[Frame, ...]
    trail: list[Entry] = field(default_factory=list)
    bound: int | None = None
    pruned: bool = False
    complete: bool = False
    stopped: bool = False
    rounds: int = 1
    version: int = 0
    cached: tuple[int, object] | None = None

    @property
    def success(self) -> bool:
        return self.tableau.success


@dataclass(frozen=True, slots=True)
class _Options:
    steps: list[Step]
    pruned_at: dict[Path, bool]
    forced_by: Path | None


class DepthFirst:
    """DFS over -||-, with ID, cut, early backtracking and comp(k)."""

    def __init__(
        self,
        matrix: Matrix,
        proof: ProofSettings | None = None,
        settings: DfsSettings | None = None,
    ) -> None:
        self.base = SymmetricClosure(matrix, proof)
        self.settings = settings if settings is not None else DfsSettings()

    def initial(self) -> DfsState:
        return DfsState(
            tableau=self.base.initial(),
            frames=(Frame((ROOT,)),),
            bound=1 if self.settings.iterative_deepening else None,
        )

    def tableau(self, state: DfsState) -> Tableau:
        """The projection to the tableau."""

        return state.tableau

    def enabled(self, state: DfsState) -> list[Step]:
        """The steps from the state.

        First ``mu`` is settled in place: finished frames are popped and, at
        the end of a round, the next round begins or the search stops. This
        changes no tableau, and settling twice changes nothing.
        """

        self._settle(state)
        return self._options(state).steps

    def step(self, state: DfsState, step: Step) -> None:
        """Make an enabled step, in place."""

        self._settle(state)
        options = self._options(state)
        if step not in options.steps:
            raise ValueError(f"{step} is not enabled")
        state.version += 1
        if isinstance(step, Undo):
            if options.forced_by is not None:
                state.pruned |= options.pruned_at.get(options.forced_by, False)
            self._undo_last(state)
            return
        state.pruned |= options.pruned_at.get(step.goal, False)
        self._infer(state, step)

    # The steps.

    def _infer(self, state: DfsState, inference: Inference) -> None:
        tableau = state.tableau
        state.trail.append(Entry(inference, state.frames))
        top = state.frames[-1]
        frames = state.frames[:-1] + (replace(top, tried=top.tried | {inference}),)
        self.base.step(tableau, inference)
        if isinstance(inference, (Start, Extension)):
            goals = tuple(
                child
                for child in tableau.children(inference.goal)
                if tableau.is_open(child)
            )
            if goals:
                frames = frames + (Frame(goals),)
        state.frames = frames
        if self._cut(state):
            self._mark_cut(state, inference.goal)

    def _undo_last(self, state: DfsState) -> None:
        entry = state.trail.pop()
        self.base.step(state.tableau, Undo(entry.inference))
        top = entry.frames[-1]
        exhausted = top.exhausted | (
            {entry.inference.goal} if entry.cut else frozenset()
        )
        state.frames = entry.frames[:-1] + (
            replace(top, tried=top.tried | {entry.inference}, exhausted=exhausted),
        )

    def _mark_cut(self, state: DfsState, goal: Path) -> None:
        """Cut every goal the last inference solved, from ``goal`` upward."""

        tableau = state.tableau
        for node in [goal, *tableau.ancestors(goal)]:
            if not tableau.solved(node):
                break
            for entry in state.trail:
                if entry.inference.goal[: len(node)] == node:
                    entry.cut = True

    # The steps offered.

    def _options(self, state: DfsState) -> _Options:
        """The steps offered, computed once per state (``version``)."""

        if state.cached is not None and state.cached[0] == state.version:
            cached = state.cached[1]
            assert isinstance(cached, _Options)
            return cached
        options = self._compute_options(state)
        state.cached = (state.version, options)
        return options

    def _compute_options(self, state: DfsState) -> _Options:
        if state.stopped or not state.frames:
            return _Options([], {}, None)
        tableau = state.tableau
        top = state.frames[-1]
        index = self.base.regularity_index(tableau)
        steps: list[Step] = []
        pruned_at: dict[Path, bool] = {}
        for goal in (g for g in top.goals if tableau.is_open(g)):
            available: list[Step] = []
            pruned = False
            if goal not in top.exhausted:
                for inference in self.base.inferences_at(tableau, goal, index):
                    if inference in top.tried:
                        continue
                    if self._beyond_bound(state, inference):
                        pruned = True
                        continue
                    available.append(inference)
            pruned_at[goal] = pruned
            if not available:
                forced = [Undo(state.trail[-1].inference)] if state.trail else []
                return _Options(forced, pruned_at, goal)
            steps.extend(available)
        if self._early_backtracking(state) and state.trail:
            steps.append(Undo(state.trail[-1].inference))
        return _Options(steps, pruned_at, None)

    def _beyond_bound(self, state: DfsState, inference: Inference) -> bool:
        if state.bound is None or not isinstance(inference, Extension):
            return False
        if self.base.matrix.clauses[inference.clause].is_ground:
            return False
        return len(inference.goal) >= state.bound

    def _cut(self, state: DfsState) -> bool:
        return self.settings.cut and not state.complete

    def _early_backtracking(self, state: DfsState) -> bool:
        return self.settings.early_backtracking and not state.complete

    # Frames that are done, and the end of a round.

    def _settle(self, state: DfsState) -> None:
        settled = self._settled(state)
        for name in ("frames", "bound", "pruned", "complete", "stopped", "rounds"):
            if getattr(state, name) != getattr(settled, name):
                setattr(state, name, getattr(settled, name))
                state.version += 1

    def _settled(self, state: DfsState) -> DfsState:
        tableau = state.tableau
        frames = state.frames
        while frames and not any(tableau.is_open(g) for g in frames[-1].goals):
            frames = frames[:-1]
        settled = replace(state, frames=frames)
        if (
            frames
            and frames[-1].goals == (ROOT,)
            and not tableau.started
            and not state.stopped
            and not any(
                start not in frames[-1].tried
                for start in self.base.inferences_at(tableau, ROOT, RegularityIndex())
            )
        ):
            return self._next_round(settled)
        return settled

    def _next_round(self, state: DfsState) -> DfsState:
        k = self.settings.completeness_bound
        if state.bound is None:
            return replace(state, stopped=True)
        if k is not None and not state.complete and state.bound == k:
            return self._round(state, bound=1, complete=True)
        if (k is not None and not state.complete) or state.pruned:
            return self._round(state, bound=state.bound + 1, complete=state.complete)
        return replace(state, stopped=True)

    @staticmethod
    def _round(state: DfsState, *, bound: int, complete: bool) -> DfsState:
        return replace(
            state,
            frames=(Frame((ROOT,)),),
            bound=bound,
            pruned=False,
            complete=complete,
            rounds=state.rounds + 1,
        )


__all__ = ["DepthFirst", "DfsSettings", "DfsState", "Entry", "Frame"]
