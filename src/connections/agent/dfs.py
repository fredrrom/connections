"""Depth-first search over the derivation.

leanCoP searches depth first on two levels, over the open goals of a clause
copy and over the alternatives of each goal, in Prolog's program order. The
calculus orders neither: the open goals of a clause copy form a set, and so
do a goal's alternatives. This agent keeps the two levels and leaves the
order to the chooser.

The derivation fixes everything positional, so the search needs no stack of
its own. The top goal frame is the open goals of the newest rule application
that still has one (the root before any start), and the newest live rule
application is the step chronological backtracking undoes. What the
derivation cannot know is what was already tried, and that is the agent's
memory: the untried alternatives of each goal the chooser has selected,
recorded when it selects the goal and deleted when the search abandons it.
Deletion is what keeps the dict honest: alternatives are only valid under the
constraints they were generated under, chronological undo restores exactly
those constraints whenever a goal is resumed, and a goal revisited after
abandonment is generated afresh.

The agent exposes the alternatives of every goal in the top frame, unless an
undo has just reopened a selected goal, which then offers only its own
remaining alternatives. A goal with no alternative left cannot be closed, so
the undo of the newest step is exposed with the rest: first when that goal
is the first in program order, last otherwise. Exposed actions come in
program order, goal by goal, so the first chooser takes leanCoP's steps, and
this is Prolog's backtracking, which is why leanCoP is this agent's
iterative-deepening subclass with a first-action chooser. The order is the
memory's, used only by a chooser that reads it.

The agent emits leanCoP's trace events at leanCoP's positions, the same way
the rollout emits one event per action: the trace logger decides whether
anyone is listening. Deferred events ride in the alternatives themselves as
``TraceToken`` entries, emitted when they surface at the head of what
remains -- which is exactly when leanCoP's candidate iteration would reach
them. The tokens of a goal the chooser abandons without selecting it, by
backtracking from it, are all reached: leanCoP's iteration runs through them
before it fails.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass

from connections.agent.base import Agent, AgentOptions, AgentStatus, Chooser
from connections.environment.actions import Action, ApplyAction, UndoAction
from connections.environment.dynamics import Dynamics
from connections.environment.rules import Start
from connections.environment.state import State
from connections.trace_logging import trace, trace_event_sink, trace_logger


@dataclass(frozen=True, slots=True)
class TraceToken:
    """A deferred trace event queued between alternatives."""

    event: str


class _LazyActions(Sequence[Action]):
    """Exposed actions computed as they are read.

    ``extend`` computes more of them into ``items`` and returns False once
    there are no more. The sequence is never empty.
    """

    def __init__(self, items: list[Action], extend: Callable[[], bool]) -> None:
        self._items = items
        self._extend = extend
        self._complete = False

    def _fill(self, count: int | None = None) -> None:
        while not self._complete and (count is None or len(self._items) < count):
            if not self._extend():
                self._complete = True

    def __getitem__(self, index):
        if isinstance(index, slice) or index < 0:
            self._fill()
        else:
            self._fill(index + 1)
        return self._items[index]

    def __len__(self) -> int:
        self._fill()
        return len(self._items)

    def __iter__(self) -> Iterator[Action]:
        index = 0
        while True:
            self._fill(index + 1)
            if index >= len(self._items):
                return
            yield self._items[index]
            index += 1

    def __bool__(self) -> bool:
        return True


class OnlineDFSAgent(Agent):
    """Depth-first search with a chooser over the per-goal alternatives."""

    def __init__(
        self, choose: Chooser, options: AgentOptions | None = None
    ) -> None:
        super().__init__(options)
        self.choose = choose
        self._alternatives: dict[int, list[Action | TraceToken]] = {}
        self._committed: set[int] = set()
        self._scut_goal_id: int | None = None
        self._episode: State | None = None
        # The last exposure: the fresh alternatives of the unselected goals
        # in the top frame, and the undo offered with them, if any, together
        # with the goal it backtracks from.
        self._fresh: dict[int, list[Action | TraceToken]] = {}
        self._fresh_events: dict[int, list[str]] = {}
        self._offered_undo: UndoAction | None = None
        self._backtrack_from: int | None = None
        self._offer_generation = 0

    def __call__(self, state: State) -> Action | None:
        if state is not self._episode:
            # A new initial state is the environment's reset; the agent
            # notices from the percept. Derivation-bound memory dies here.
            self._episode = state
            self._on_new_episode()
        actions = self._available_actions(state)
        if not actions:
            self.status = (
                AgentStatus.CLOSED
                if state.tableau.root.closed
                else self._exhaustion_status()
            )
            return None
        self.status = AgentStatus.SEARCHING
        action = self.choose(state, actions)
        self._take(state, action)
        return action

    def _on_new_episode(self) -> None:
        self._alternatives.clear()
        self._committed.clear()
        self._scut_goal_id = None
        self._clear_offer()
        self.status = AgentStatus.SEARCHING

    def _exhaustion_status(self) -> AgentStatus:
        """What running out of actions means, given the options.

        Cut and scut prune parts of the space that may contain proofs, and
        conjecture start is incomplete when the axioms alone are
        contradictory. With any of them set, an empty frontier proves
        nothing, so the status is GAVE_UP rather than DFS_EXHAUSTED.
        """
        options = self.options
        if options.cut or options.scut or options.start != "positive":
            return AgentStatus.GAVE_UP
        return AgentStatus.DFS_EXHAUSTED

    # -- the search ---------------------------------------------------------

    def _available_actions(self, state: State) -> Sequence[Action]:
        while True:
            self._clear_offer()
            if self.options.cut:
                self._commit_closed(state)
            if state.tableau.root.closed:
                # The final call: backtracking here would undo the proof.
                return ()
            frame = self._top_frame(state)
            reopened = next(
                (goal_id for goal_id in frame if goal_id in self._alternatives), None
            )
            if reopened is not None:
                exposed = self._resume(state, reopened)
            else:
                exposed = self._expose_frame(state, frame)
            if exposed:
                return exposed
            # The search is exhausted. An iterative agent may restart it.
            if not self._next_iteration():
                return ()
            self._alternatives.clear()
            self._committed.clear()
            self._scut_goal_id = None

    def _resume(self, state: State, goal_id: int) -> tuple[Action, ...]:
        """A selected goal reopened by an undo offers its own remaining
        alternatives; with none left, the search backtracks from it."""
        alternatives = self._alternatives[goal_id]
        while alternatives and isinstance(head := alternatives[0], TraceToken):
            del alternatives[0]
            self._reach(head)
        exposed = tuple(
            action for action in alternatives if not isinstance(action, TraceToken)
        )
        if exposed:
            return exposed
        self._forget(goal_id)
        return self._backtrack(state, goal_id)

    def _expose_frame(self, state: State, frame: list[int]) -> Sequence[Action]:
        """The alternatives of every goal in the top frame, in program order,
        with the undo of the newest step when some goal has none left.

        The first goal is queried at once, since it decides whether the
        search can go on here. The others are queried as a chooser reads
        past the goals before them, so a chooser that takes the first action
        pays for one goal, as leanCoP does, while one that reads them all
        sees them all.
        """
        first_goal_id, rest = frame[0], iter(frame[1:])
        live = self._query(state, first_goal_id)
        items: list[Action] = []
        if live:
            items.extend(live)
        else:
            undo_app_id = self._backtrack_application(state, first_goal_id)
            if undo_app_id is None:
                # Nothing to backtrack to from the first goal: leanCoP's
                # iteration runs through its candidates and the search fails.
                self._replay(self._fresh_events[first_goal_id])
                self._reach_all(self._fresh[first_goal_id])
                return ()
            self._offer_undo(undo_app_id, first_goal_id)
            items.append(UndoAction(undo_app_id))
        tail: list[UndoAction] = []
        offer = self._offer_generation

        def extend() -> bool:
            if offer != self._offer_generation:
                raise RuntimeError("an exposure was read after the agent moved on")
            goal_id = next(rest, None)
            if goal_id is None:
                if not tail:
                    return False
                items.append(tail.pop())
                return True
            goal_live = self._query(state, goal_id)
            items.extend(goal_live)
            if not goal_live and self._offered_undo is None:
                undo_app_id = self._backtrack_application(state, goal_id)
                if undo_app_id is not None:
                    self._offer_undo(undo_app_id, goal_id)
                    tail.append(UndoAction(undo_app_id))
            return True

        return _LazyActions(items, extend)

    def _query(self, state: State, goal_id: int) -> list[Action]:
        """A goal's fresh alternatives, recorded for the chooser's pick;
        the live ones are returned."""
        # The dynamics trace what they find at a goal; leanCoP would only
        # report it on reaching the goal, so the events wait for that.
        events: list[str] = []
        with trace_event_sink(events.append):
            alternatives = self._candidates(state, goal_id)
        self._fresh[goal_id] = alternatives
        self._fresh_events[goal_id] = events
        return [a for a in alternatives if not isinstance(a, TraceToken)]

    def _offer_undo(self, app_id: int, goal_id: int) -> None:
        self._offered_undo = UndoAction(app_id)
        self._backtrack_from = goal_id

    def _take(self, state: State, action: Action) -> None:
        """Record the chosen action in the memory."""
        if isinstance(action, UndoAction):
            if action == self._offered_undo and self._backtrack_from is not None:
                goal_id = self._backtrack_from
                if goal_id in self._fresh:
                    self._replay(self._fresh_events.get(goal_id, []))
                    self._reach_all(self._fresh[goal_id])
                self._forget(goal_id)
                self._forget_subtree(state, action.step_id)
            self._clear_offer()
            return
        goal_id = action.goal_id
        alternatives = self._alternatives.get(goal_id)
        if alternatives is None:
            # The chooser selects this goal: its alternatives become a
            # record of what remains to be tried.
            alternatives = self._fresh[goal_id]
            self._replay(self._fresh_events.get(goal_id, []))
            self._select(state, goal_id, alternatives)
            self._alternatives[goal_id] = alternatives
            while alternatives and isinstance(head := alternatives[0], TraceToken):
                del alternatives[0]
                self._reach(head)
        alternatives.remove(action)
        self._clear_offer()

    def _clear_offer(self) -> None:
        self._fresh = {}
        self._fresh_events = {}
        self._offered_undo = None
        self._backtrack_from = None
        self._offer_generation += 1

    @staticmethod
    def _replay(events: list[str]) -> None:
        for event in events:
            trace(trace_logger, event)

    def _reach_all(self, items: list[Action | TraceToken]) -> None:
        for item in items:
            if isinstance(item, TraceToken):
                self._reach(item)

    @staticmethod
    def _top_frame(state: State) -> list[int]:
        """The open goals of the newest rule application that has one, in
        program order; the root before any start."""
        open_goal_ids = {goal.goal_id for goal in state.fringe}
        applications = state.tableau.rule_applications
        for app_id in reversed(applications):
            frame = [
                goal_id
                for goal_id in applications[app_id].child_goal_ids
                if goal_id in open_goal_ids
            ]
            if frame:
                return frame
        root_goal_id = state.tableau.root_goal_id
        return [root_goal_id] if root_goal_id in open_goal_ids else []

    def _candidates(self, state: State, goal_id: int) -> list[Action | TraceToken]:
        alternatives = list(self._actions_for_goal(state, goal_id))
        if self._scut_applies(state, goal_id):
            first_start = next(
                (
                    a
                    for a in alternatives
                    if isinstance(a, ApplyAction) and isinstance(a.rule, Start)
                ),
                None,
            )
            if first_start is not None:
                alternatives = [first_start]
        return alternatives

    def _next_iteration(self) -> bool:
        return False

    def _reach(self, token: TraceToken) -> None:
        """The search has reached a token's position: every alternative
        listed before it has been tried."""
        trace(trace_logger, token.event)

    def _actions_for_goal(
        self, state: State, goal_id: int
    ) -> tuple[Action | TraceToken, ...]:
        return Dynamics.apply_actions(
            state,
            state.tableau.goals[goal_id],
            factorization=self.options.factorization,
            start=self.options.start,
            regularity=self.options.regularity,
        ).ordered()

    def _backtrack(self, state: State, goal_id: int) -> tuple[Action, ...]:
        app_id = self._backtrack_application(state, goal_id)
        if app_id is None:
            return ()
        self._forget_subtree(state, app_id)
        return (UndoAction(app_id),)

    def _backtrack_application(self, state: State, goal_id: int) -> int | None:
        """The step to undo when ``goal_id`` has no alternative left: the
        newest, skipping committed subtrees.

        Under cut a committed goal's alternatives are gone, so unwinding its
        subtree step by step would only re-derive that; the undo jumps to the
        newest step whose goal can still be resumed, removing the committed
        subtree whole.
        """
        if self.options.backtrack == "maximal":
            ancestor_app_id = self._resumable_ancestor_application(state, goal_id)
            if ancestor_app_id is not None:
                return ancestor_app_id
        applications = state.tableau.rule_applications
        for app_id in reversed(applications):
            if applications[app_id].parent_goal_id not in self._committed:
                return app_id
        return None

    def _resumable_ancestor_application(
        self, state: State, goal_id: int
    ) -> int | None:
        """The applied step of the nearest ancestor with untried alternatives."""
        goal = state.tableau.goals[goal_id]
        while goal.parent_rule_application_id is not None:
            parent_goal_id = state.tableau.rule_applications[
                goal.parent_rule_application_id
            ].parent_goal_id
            goal = state.tableau.goals[parent_goal_id]
            if self._alternatives.get(parent_goal_id):
                return goal.applied_rule_application_id
        return None

    def _forget_subtree(self, state: State, app_id: int) -> None:
        for child_goal_id in state.tableau.rule_applications[app_id].child_goal_ids:
            self._forget(child_goal_id)
            child_app_id = state.tableau.goals[child_goal_id].applied_rule_application_id
            if child_app_id is not None:
                self._forget_subtree(state, child_app_id)

    def _forget(self, goal_id: int) -> None:
        self._alternatives.pop(goal_id, None)
        self._committed.discard(goal_id)

    # -- cut and scut -------------------------------------------------------

    def _commit_closed(self, state: State) -> None:
        """leanCoP's cut: a closed goal's remaining alternatives are discarded."""
        for goal_id in reversed(self._alternatives):
            if goal_id in self._committed:
                continue
            goal = state.tableau.goals.get(goal_id)
            if goal is None or not goal.closed:
                continue
            self._committed.add(goal_id)
            self._alternatives[goal_id].clear()
            if goal_id != self._scut_goal_id:
                trace(trace_logger, "cut")

    def _scut_applies(self, state: State, goal_id: int) -> bool:
        return self.options.scut and goal_id == state.tableau.root_goal_id

    def _select(
        self, state: State, goal_id: int, alternatives: list[Action | TraceToken]
    ) -> None:
        """leanCoP's scut keeps only the first start; ``_candidates`` has
        already dropped the rest, and selecting the root records it."""
        if self._scut_applies(state, goal_id) and any(
            isinstance(a, ApplyAction) and isinstance(a.rule, Start)
            for a in alternatives
        ):
            self._scut_goal_id = goal_id
            trace(trace_logger, "scut")


__all__ = [
    "Chooser",
    "OnlineDFSAgent",
    "TraceToken",
]
