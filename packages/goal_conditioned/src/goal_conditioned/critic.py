"""The hindsight critic: feedback from the tasks a search reached.

Proof cloning's critic keeps only states that prove the commanded task.
This critic keeps those too, and in addition relabels every search with
the tasks it reached: whenever a sub-tableau closes, its extracted task is
replayed for the target surface exactly as a found proof would be, and the
replayed choices join the feedback under the reached task. Failed searches,
which proof cloning discards, are where most of these come from.

A reached task's proof starts with a unit clause no commanded task has, so
the start decision of its replay is dropped: it would teach the policy to
prefer an artificial clause. For the same reason, so are the decisions that
choose an extension into a unit clause added for an outside source. The
other decisions are the ones the search faced, among the same alternatives,
since the extracted task keeps the whole source matrix.

Which sub-tableaux are relabelled is the ``subtableaux`` option:

- ``"all"``: every newly closed sub-tableau that extracts self-contained.
- ``"outermost"``: as ``"all"``, but a run (one state, observed step by
  step) keeps only the reached tasks that are not inside another task it
  extracted. Of the sub-tableaux that close in one observation, the outer
  ones are extracted first and those inside them are not extracted at all.
  One that closed in an earlier observation was labelled then, so it is
  withdrawn when a sub-tableau containing it extracts: its examples are
  dropped and its key forgotten, so that a run in which it is outermost can
  label it again. Inside is judged by content within the run: a labelled
  task is withdrawn when the run extracted the same task (by key) at a rule
  application of the containing sub-tableau, even if the labelled copy was
  undone in between, as when iterative deepening derives it again.
- ``"with-units"``: as ``"all"``, and in addition the sub-tableaux whose
  reductions or factorisations use a source outside them, extracted with
  unit clauses for those sources.

The start mode follows the recipe: under ``"positive"`` a negative root
literal has its predicate flipped so that the unit is a start clause, and
under ``"conjecture"`` the unit is the conjecture as it stands.

The two kinds of feedback are kept apart, ``commanded`` and ``reached``,
because the objective is still performance on the commanded tasks: how the
learner mixes them is the learner's choice, not the critic's. ``counts``
tallies per round what relabelling yielded; see ``RelabellingCounts``.
Observations may come from several threads at once, so the shared
bookkeeping is under a lock; extraction and replay are not.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import KW_ONLY, dataclass, field
from typing import Literal, get_args
from weakref import WeakKeyDictionary

from connections.environment.rules import Extension
from connections.environment.state import State

from imitation.critic import (
    ObservationContext,
    ProofCloningCritic,
    ProofReplayError,
    proof_identities,
    replay_proof,
)
from imitation.performance import PerformanceRecipe
from imitation.records import Example, ReplayFailure

from goal_conditioned.extraction import (
    Context,
    ExtractedTask,
    closed_subtableau_roots,
    extract_task,
    is_self_contained,
)

logger = logging.getLogger(__name__)

SubTableaux = Literal["all", "outermost", "with-units"]


@dataclass(slots=True)
class RelabellingCounts:
    """What relabelling yielded in one round, tallied as states are observed.

    - ``closed_seen``: sub-tableaux that newly closed, as observed: goals
      below the root whose closed sub-tableau begins with an extension and
      was not closed at the previous observation of the same run. One that
      closes, reopens and closes again counts each time it closes.
    - ``self_contained``: those of ``closed_seen`` whose reductions and
      factorisations all use a source inside them, whatever their size.
    - ``reached_new``: reached tasks labelled. A sub-tableau of
      ``closed_seen`` is labelled when it extracts (large enough,
      self-contained or given units, rebuilt), is kept by the
      ``subtableaux`` option, and its key was not labelled before, in this
      round or an earlier one. Under ``"outermost"`` the reached tasks
      withdrawn later in their run are subtracted.
    - ``replay_failures``: those of ``reached_new`` whose replay on the
      target surface failed. They yield no examples.
    - ``examples_commanded``: examples from proofs of commanded tasks.
    - ``examples_reached``: examples from the replays of ``reached_new``,
      after dropping the start decision and unit-clause decisions.

    The counts are a tally only: they do not change which examples are
    produced. The number of keys in ``HindsightCritic.reached_sources`` is
    the sum of ``reached_new`` over the rounds.
    """

    closed_seen: int = 0
    self_contained: int = 0
    reached_new: int = 0
    replay_failures: int = 0
    examples_commanded: int = 0
    examples_reached: int = 0

    def as_dict(self) -> dict[str, int]:
        return {
            "closed_seen": self.closed_seen,
            "self_contained": self.self_contained,
            "reached_new": self.reached_new,
            "replay_failures": self.replay_failures,
            "examples_commanded": self.examples_commanded,
            "examples_reached": self.examples_reached,
        }


@dataclass(slots=True)
class _Label:
    """One labelled reached task: its examples, or why its replay failed."""

    key: str
    round_index: int | None
    examples: tuple[Example, ...] = ()
    failure: ReplayFailure | None = None


@dataclass(slots=True)
class _Run:
    """What the critic remembers about one run, i.e. one state object.

    ``extracted`` maps the root rule application of each sub-tableau
    extracted in the run to its key; ``labelled`` holds the reached tasks
    the run labelled and has not withdrawn. Both are kept under
    ``"outermost"`` only.
    """

    closed: frozenset[int] = frozenset()
    extracted: dict[int, str] = field(default_factory=dict)
    labelled: dict[str, _Label] = field(default_factory=dict)


@dataclass(slots=True)
class HindsightCritic:
    """Commanded proofs and reached tasks in, demonstrations out.

    A sub-tableau is examined when it newly closes, so one that closes,
    is undone, and closes again is examined twice; ``seen`` deduplicates by
    content, so a reached task already labelled adds nothing.
    ``min_applications`` drops reached tasks too small to teach a choice.
    ``reached_sources`` maps each labelled reached task's key to the
    problem it was reached from. Examples of a reached task carry the
    problem path ``f"{source}#reached:{key[:16]}"``.
    """

    recipe: PerformanceRecipe
    _: KW_ONLY
    context: Context = "matrix"
    min_applications: int = 2
    subtableaux: SubTableaux = "all"
    commanded: ProofCloningCritic = field(init=False)
    counts: dict[int | None, RelabellingCounts] = field(init=False, default_factory=dict)
    reached_sources: dict[str, str] = field(init=False, default_factory=dict)
    seen: set[str] = field(init=False, default_factory=set)
    _labels: list[_Label] = field(init=False, default_factory=list, repr=False)
    _runs: WeakKeyDictionary[State, _Run] = field(
        init=False, default_factory=WeakKeyDictionary, repr=False
    )
    _lock: threading.Lock = field(init=False, default_factory=threading.Lock, repr=False)

    def __post_init__(self) -> None:
        if self.subtableaux not in get_args(SubTableaux):
            raise ValueError(f"unknown subtableaux option: {self.subtableaux!r}")
        if self.context not in get_args(Context):
            raise ValueError(f"unknown context: {self.context!r}")
        self.commanded = ProofCloningCritic(recipe=self.recipe)

    @property
    def reached(self) -> list[Example]:
        """Examples from reached tasks, in the order they were labelled."""

        with self._lock:
            return [example for label in self._labels for example in label.examples]

    @property
    def failures(self) -> list[ReplayFailure]:
        """Replays that failed: commanded proofs first, then reached tasks."""

        with self._lock:
            reached = [label.failure for label in self._labels if label.failure is not None]
        return [*self.commanded.failures, *reached]

    def observe(self, state: State, context: ObservationContext) -> None:
        """Score a state: a proof of the commanded task, and any reached tasks."""

        tally = self._tally(context.round_index)
        if state.tableau.root.closed:
            with self._lock:
                before = len(self.commanded.examples)
                self.commanded.observe(state, context)
                tally.examples_commanded += len(self.commanded.examples) - before

        run = self._run(state)
        closed_now = frozenset(closed_subtableau_roots(state))
        # A goal is created after its ancestors, so ascending goal ids take
        # the outer sub-tableaux first.
        newly_closed = sorted(closed_now - run.closed)
        run.closed = closed_now
        # Each newly closed goal with the rule application at its root.
        roots: dict[int, int] = {}
        for goal_id in newly_closed:
            application_id = state.tableau.goals[goal_id].applied_rule_application_id
            if application_id is not None:
                roots[goal_id] = application_id
        outermost = self.subtableaux == "outermost"
        if outermost:
            # These reopened since any earlier extraction at the same root.
            for root_application in roots.values():
                run.extracted.pop(root_application, None)
        # Rule applications of the sub-tableaux extracted in this observation.
        covered: set[int] = set()
        for goal_id, root_application in roots.items():
            contained = is_self_contained(state, goal_id)
            with self._lock:
                tally.closed_seen += 1
                tally.self_contained += int(contained)
            if outermost and root_application in covered:
                continue
            task = extract_task(
                state,
                goal_id,
                context=self.context,
                min_applications=self.min_applications,
                start=self.recipe.options.start,
                with_units=self.subtableaux == "with-units",
                regularity=self.recipe.options.regularity,
            )
            if task is None:
                continue
            if outermost:
                covered |= task.source_application_ids
                self._withdraw_inside(run, task, root_application)
                run.extracted[root_application] = task.key
            self._relabel(task, context, tally, run)

    def feedback(self) -> tuple[Example, ...]:
        return self.commanded.feedback() + tuple(self.reached)

    def _tally(self, round_index: int | None) -> RelabellingCounts:
        with self._lock:
            tally = self.counts.get(round_index)
            if tally is None:
                tally = self.counts[round_index] = RelabellingCounts()
            return tally

    def _run(self, state: State) -> _Run:
        with self._lock:
            run = self._runs.get(state)
            if run is None:
                run = self._runs[state] = _Run()
            return run

    def _withdraw_inside(self, run: _Run, task: ExtractedTask, root_application: int) -> None:
        """Withdraw the run's reached tasks extracted inside ``task``'s sub-tableau."""

        inner_keys = {
            run.extracted[application_id]
            for application_id in task.source_application_ids
            if application_id != root_application and application_id in run.extracted
        }
        with self._lock:
            for key in inner_keys:
                label = run.labelled.pop(key, None)
                if label is None:
                    continue
                self.seen.discard(key)
                self.reached_sources.pop(key, None)
                tally = self.counts[label.round_index]
                tally.reached_new -= 1
                tally.examples_reached -= len(label.examples)
                tally.replay_failures -= int(label.failure is not None)
                label.examples = ()
                label.failure = None

    def _relabel(
        self,
        task: ExtractedTask,
        context: ObservationContext,
        tally: RelabellingCounts,
        run: _Run,
    ) -> None:
        with self._lock:
            if task.key in self.seen:
                return
            self.seen.add(task.key)
            self.reached_sources[task.key] = context.problem_path
            tally.reached_new += 1
        label = _Label(key=task.key, round_index=context.round_index)
        problem_path = f"{context.problem_path}#reached:{task.key[:16]}"
        surface_key = self.recipe.surface_key()
        try:
            choices = replay_proof(recipe=self.recipe, closed_state=task.closed_state)
        except ProofReplayError as error:
            logger.warning("replay failed on %s: %s", problem_path, error)
            label.failure = ReplayFailure(
                problem_path=problem_path,
                surface_key=surface_key,
                error_type=type(error).__name__,
                message=str(error),
                round_index=context.round_index,
                behavior_name=context.behavior_name,
            )
        else:
            dropped = {_START} | _unit_steps(task)
            # Named like commanded proofs, so the learner's proof weighting
            # counts each reached proof once.
            trajectory_id, proof_id = proof_identities(task.closed_state)
            label.examples = tuple(
                Example(
                    problem_path=problem_path,
                    trajectory_step_index=choice.trajectory_step_index,
                    proof_step_index=choice.proof_step_index,
                    surface_key=surface_key,
                    model_input=choice.model_input,
                    chosen_index=choice.chosen_index,
                    round_index=context.round_index,
                    behavior_name=context.behavior_name,
                    trajectory_id=trajectory_id,
                    proof_id=proof_id,
                )
                for choice in choices
                if choice.proof_step_index not in dropped
            )
        with self._lock:
            self._labels.append(label)
            tally.examples_reached += len(label.examples)
            tally.replay_failures += int(label.failure is not None)
            if self.subtableaux == "outermost":
                run.labelled[task.key] = label


def _unit_steps(task: ExtractedTask) -> set[int]:
    """Proof steps of the replay that extend into a unit added for an outside source.

    Steps are numbered as the replay numbers them: goals with a rule
    application, in depth-first order from the root, starting at 1.
    """

    if not task.unit_clause_ids:
        return set()
    tableau = task.closed_state.tableau
    steps: set[int] = set()
    step = 0
    stack = [tableau.root_goal_id]
    while stack:
        goal_id = stack.pop()
        application_id = tableau.goals[goal_id].applied_rule_application_id
        if application_id is None:
            continue
        step += 1
        application = tableau.rule_applications[application_id]
        rule = application.rule
        if isinstance(rule, Extension) and rule.clause_idx in task.unit_clause_ids:
            steps.add(step)
        stack.extend(reversed(application.child_goal_ids))
    return steps


# The root goal is the first in a replay's proof order: its expansion is the start.
_START = 1

__all__ = ["HindsightCritic", "RelabellingCounts", "SubTableaux"]
