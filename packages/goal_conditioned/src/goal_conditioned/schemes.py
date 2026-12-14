"""Kept-run relabelling: a run's own steps, relabelled with the task it reached.

``HindsightCritic`` replaces a reached task's run by the replay of its
proof. The two schemes here keep the run. Let s' be a closed, self-contained
sub-tableau of s_t rooted at a goal g. A step of the run acts in s' if it
applies a rule at g or below it, or undoes such an application. An
application is proof-producing if it makes the rule s' has at the goal it
stands for: g stands for itself, and the children of a proof-producing
application stand for the children in s'. This is by content, so an
application the run undid and then made again is proof-producing both
times; by identity, the first would not be, and a state equal to one on
the proof would be labelled with an undo of a correct step. A state is on
the proof if every application of it at or below g is proof-producing.
The steps up to t that act in s' are kept and their states rebuilt on the
reached task (the unit {L} and the source matrix, as ``extraction`` builds
it) under the same goal map; the steps acting elsewhere are dropped, and
the start on the unit is never a kept step. Each kept state is labelled

- own-action: with the run's own action;
- corrective: with the replay's next action when the state is on the proof,
  and otherwise with the undo of the oldest application at or below g that
  is not proof-producing.

An example's candidates are what the recipe's agent shows at the rebuilt
state, as in ``replay_proof``: a fresh agent with the depth gate off. The
depth-first agents also remember the alternatives they have tried at the
current goal, so those the run tried there since it last generated them are
removed. A state with a single candidate carries no decision and is
skipped; so is a label the candidates do not contain. Both are counted.

What the surfaces show at a kept state:

- all-actions: every apply action of every open goal, then one undo per
  standing application, newest first. Both schemes' labels are always
  among them.
- dfs and id: the untried alternatives at the first open goal or, once they
  run out, one undo as the only candidate: the newest application, or
  under cut the newest whose goal is not committed. The chooser never
  chooses an undo, and ``ModelChooser`` does not consult the model on a
  single candidate. A corrective label off the proof is therefore never a
  decision on these surfaces, and corrective relabelling keeps only the
  states on the proof.
- markov: the apply actions of the first open goal that has any. It never
  undoes, so its runs have no detours.

An application the reached task cannot make (a reduction or factorisation
whose source lies above g, or an extension into a clause outside the
``"used"`` context) leaves the rebuilt state behind the run's until the run
undoes it. The states in between are skipped and counted as diverged.

Proofs of the commanded task are kept exactly as proof cloning keeps them.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Sequence
from dataclasses import KW_ONLY, dataclass, field, fields
from typing import Literal as TypingLiteral, get_args
from weakref import WeakKeyDictionary

from connections.agent import OnlineDFSAgent
from connections.environment.actions import Action, ApplyAction, UndoAction
from connections.environment.dynamics import Dynamics
from connections.environment.rules import Extension, Factorization, Reduction, Rule
from connections.environment.state import State
from connections.environment.tableau import Tableau
from connections.problem.matrix import Matrix

from imitation.critic import ObservationContext, ProofCloningCritic, proof_identities
from imitation.performance import PerformanceRecipe
from imitation.records import Example, ReplayFailure
from imitation.representation.schema import GraphInput

from goal_conditioned.critic import RelabellingCounts
from goal_conditioned.extraction import (
    Context,
    ExtractedTask,
    closed_subtableau_roots,
    extract_task,
)

logger = logging.getLogger(__name__)

Scheme = TypingLiteral["own-action", "corrective"]
SubTableaux = TypingLiteral["all", "outermost"]

# A depth limit no goal reaches: the rebuilt states are shown ungated.
_UNGATED = 1 << 30


@dataclass(slots=True)
class SchemeCounts:
    """Where a kept-run scheme's steps went, in one round.

    ``kept_steps`` act in a reached sub-tableau and ``dropped_steps`` act
    elsewhere in its window. Every kept step gives an example, on or off
    the proof, or is counted once as forced (one candidate), unexposed (the
    label is not a candidate), diverged (the rebuilt state lags the run's),
    repeated (the same decision and label already given in the episode) or
    unobserved (applied before the critic first saw the state).
    ``corrections`` counts the examples whose label is not the run's own
    action.
    """

    kept_steps: int = 0
    dropped_steps: int = 0
    on_proof: int = 0
    off_proof: int = 0
    corrections: int = 0
    forced: int = 0
    unexposed: int = 0
    diverged: int = 0
    repeated: int = 0
    unobserved: int = 0

    def add(self, other: SchemeCounts, sign: int = 1) -> None:
        for item in fields(self):
            total = getattr(self, item.name) + sign * getattr(other, item.name)
            setattr(self, item.name, total)

    def as_dict(self) -> dict[str, int]:
        return {item.name: getattr(self, item.name) for item in fields(self)}


@dataclass(frozen=True, slots=True)
class _Step:
    """One step of a run: s_index to s_index+1.

    ``rule`` is ``None`` for an undo of ``application_id``. ``goal_id`` and
    ``address`` are the goal the step acts at, ``focus_id`` the first open
    goal of the state it was taken in.
    """

    index: int
    goal_id: int
    address: tuple[int, ...]
    application_id: int
    rule: Rule | None
    child_goal_ids: tuple[int, ...] = ()
    focus_id: int | None = None
    observed: bool = True


@dataclass(slots=True)
class _Label:
    """One relabelling of a run: its examples and what it counted."""

    key: str
    round_index: int | None
    new: bool
    examples: tuple[Example, ...] = ()
    tally: SchemeCounts = field(default_factory=SchemeCounts)
    failure: ReplayFailure | None = None


@dataclass(slots=True)
class _Run:
    """What the critic remembers of one run, i.e. one state object.

    ``standing`` maps each standing application to the index of the step
    that made it, its goal and the goal's address. The steps are dropped
    whenever the start is undone, since every goal goes with it.
    ``relabelled`` is, per sub-tableau root, the last step already
    relabelled; ``labels``, per root rule application, the relabellings
    the run made there, kept under ``"outermost"`` only.
    """

    steps: list[_Step] = field(default_factory=list)
    first_index: int = 0
    standing: dict[int, tuple[int, int, tuple[int, ...]]] = field(default_factory=dict)
    next_application_id: int = 0
    focus_id: int | None = None
    closed: frozenset[int] = frozenset()
    relabelled: dict[int, int] = field(default_factory=dict)
    labels: dict[int, list[_Label]] = field(default_factory=dict)
    emitted: set[tuple[object, ...]] = field(default_factory=set)
    matrices: dict[str, Matrix] = field(default_factory=dict)

    @property
    def index(self) -> int:
        """The index of the current state."""

        return self.first_index + len(self.steps)


class _RelabellingError(RuntimeError):
    """A reached task its run could not be rebuilt on."""


@dataclass(slots=True)
class RunRelabellingCritic:
    """Commanded proofs and kept runs on reached tasks in, demonstrations out.

    The interface is ``HindsightCritic``'s, and so are ``counts``,
    ``reached_sources`` (reached task key to source problem), the reached
    problem paths and the ``subtableaux`` options it shares ("all" and
    "outermost"; "with-units" is not supported). Two things differ, since
    a kept run, unlike a replay, depends on the run: a reached task seen
    before is relabelled again, and when the same goal closes again only
    the steps since its last relabelling are labelled. Within a run a
    decision and label already given is not given again, which keeps
    iterative deepening's repeated iterations and a memoryless agent's
    loops from multiplying the data. ``replay_failures`` counts the reached
    tasks the run could not be rebuilt on, and ``scheme_counts`` where the
    kept steps went.
    """

    recipe: PerformanceRecipe
    _: KW_ONLY
    scheme: Scheme
    context: Context = "matrix"
    min_applications: int = 2
    subtableaux: SubTableaux = "all"
    commanded: ProofCloningCritic = field(init=False)
    counts: dict[int | None, RelabellingCounts] = field(init=False, default_factory=dict)
    scheme_counts: dict[int | None, SchemeCounts] = field(
        init=False, default_factory=dict
    )
    reached_sources: dict[str, str] = field(init=False, default_factory=dict)
    seen: set[str] = field(init=False, default_factory=set)
    _labels: list[_Label] = field(init=False, default_factory=list, repr=False)
    _runs: WeakKeyDictionary[State, _Run] = field(
        init=False, default_factory=WeakKeyDictionary, repr=False
    )
    _lock: threading.Lock = field(init=False, default_factory=threading.Lock, repr=False)
    _relabellings: int = field(init=False, default=0, repr=False)

    def __post_init__(self) -> None:
        if self.scheme not in get_args(Scheme):
            raise ValueError(f"unknown scheme: {self.scheme!r}")
        if self.subtableaux not in get_args(SubTableaux):
            raise ValueError(
                f"subtableaux option {self.subtableaux!r} is not supported by the "
                "kept-run schemes"
            )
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
        """Commanded proofs whose replay failed, then reached tasks the run
        could not be rebuilt on."""

        with self._lock:
            reached = [label.failure for label in self._labels if label.failure is not None]
        return [*self.commanded.failures, *reached]

    def observe(self, state: State, context: ObservationContext) -> None:
        """Take in one state of a run: a commanded proof, and any reached tasks."""

        tally = self._tally(context.round_index)
        if state.tableau.root.closed:
            with self._lock:
                before = len(self.commanded.examples)
                self.commanded.observe(state, context)
                tally.examples_commanded += len(self.commanded.examples) - before

        run = self._run(state)
        _record_step(run, state)
        closed_now = frozenset(closed_subtableau_roots(state))
        # Ascending goal ids take the outer sub-tableaux first.
        newly_closed = sorted(closed_now - run.closed)
        run.closed = closed_now
        outermost = self.subtableaux == "outermost"
        covered: set[int] = set()
        for goal_id in newly_closed:
            root_application = state.tableau.goals[goal_id].applied_rule_application_id
            if root_application is None:
                continue
            proof = _Proof.of(state, goal_id)
            with self._lock:
                tally.closed_seen += 1
                tally.self_contained += int(proof.self_contained)
            if outermost and root_application in covered:
                continue
            task = extract_task(
                state,
                goal_id,
                context=self.context,
                min_applications=self.min_applications,
                start=self.recipe.options.start,
                regularity=self.recipe.options.regularity,
            )
            if task is None:
                continue
            if outermost:
                covered |= proof.application_ids
                self._withdraw_inside(run, proof, root_application)
            label = self._relabel(run, state, goal_id, proof, task, context, tally)
            if outermost:
                run.labels.setdefault(root_application, []).append(label)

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

    def _withdraw_inside(self, run: _Run, proof: _Proof, root_application: int) -> None:
        """Withdraw the run's relabellings at roots inside ``proof``, as
        ``HindsightCritic`` does under ``"outermost"``."""

        inner = [
            label
            for application_id in proof.application_ids
            if application_id != root_application
            for label in run.labels.pop(application_id, ())
        ]
        with self._lock:
            for label in inner:
                tally = self.counts[label.round_index]
                if label.new:
                    self.seen.discard(label.key)
                    self.reached_sources.pop(label.key, None)
                    tally.reached_new -= 1
                tally.examples_reached -= len(label.examples)
                tally.replay_failures -= int(label.failure is not None)
                self.scheme_counts[label.round_index].add(label.tally, -1)
                label.examples = ()
                label.failure = None
                label.tally = SchemeCounts()

    def _relabel(
        self,
        run: _Run,
        state: State,
        goal_id: int,
        proof: _Proof,
        task: ExtractedTask,
        context: ObservationContext,
        tally: RelabellingCounts,
    ) -> _Label:
        with self._lock:
            new = task.key not in self.seen
            if new:
                self.seen.add(task.key)
                self.reached_sources[task.key] = context.problem_path
                tally.reached_new += 1
        label = _Label(key=task.key, round_index=context.round_index, new=new)
        problem_path = f"{context.problem_path}#reached:{task.key[:16]}"
        surface_key = self.recipe.surface_key()
        done = run.relabelled.get(goal_id, -1)
        run.relabelled[goal_id] = run.index - 1
        try:
            labelled = self._kept_run(run, state, goal_id, proof, task, done, label.tally)
        except _RelabellingError as error:
            logger.warning("relabelling failed on %s: %s", problem_path, error)
            label.failure = ReplayFailure(
                problem_path=problem_path,
                surface_key=surface_key,
                error_type=type(error).__name__,
                message=str(error),
                round_index=context.round_index,
                behavior_name=context.behavior_name,
            )
            label.tally = SchemeCounts()
        else:
            # Every kept run is a trajectory of the reached proof, so the
            # learner's proof weighting splits that proof's weight between
            # the runs that reached it.
            proof_trajectory, proof_id = proof_identities(task.closed_state)
            with self._lock:
                self._relabellings += 1
                trajectory_id = f"{proof_trajectory}:run{self._relabellings}"
            label.examples = tuple(
                Example(
                    problem_path=problem_path,
                    trajectory_step_index=step_index,
                    proof_step_index=proof_index,
                    surface_key=surface_key,
                    model_input=model_input,
                    chosen_index=chosen_index,
                    round_index=context.round_index,
                    behavior_name=context.behavior_name,
                    trajectory_id=trajectory_id,
                    proof_id=proof_id,
                )
                for model_input, chosen_index, step_index, proof_index in labelled
            )
        with self._lock:
            self._labels.append(label)
            tally.examples_reached += len(label.examples)
            tally.replay_failures += int(label.failure is not None)
            scheme_counts = self.scheme_counts.get(context.round_index)
            if scheme_counts is None:
                scheme_counts = self.scheme_counts[context.round_index] = SchemeCounts()
            scheme_counts.add(label.tally)
        return label

    def _kept_run(
        self,
        run: _Run,
        state: State,
        goal_id: int,
        proof: _Proof,
        task: ExtractedTask,
        done: int,
        tally: SchemeCounts,
    ) -> list[tuple[GraphInput, int, int, int]]:
        goal = state.tableau.goals[goal_id]
        creator = goal.parent_rule_application_id
        made = None if creator is None else run.standing.get(creator)
        if made is None:
            raise _RelabellingError("the run has no record of the goal's creation")
        clause_index = _clause_index(state, proof, task, self.context)
        digest = task.matrix.digest()
        matrix = run.matrices.setdefault(digest, task.matrix)
        kept = _KeptRun(
            recipe=self.recipe,
            scheme=self.scheme,
            matrix=matrix,
            goal_id=goal_id,
            proof=proof,
            clause_index=clause_index,
            emitted=run.emitted,
            digest=digest,
        )
        first = max(made[0] + 1 - run.first_index, 0)
        return kept.relabel(run.steps[first:], goal.address, done, tally)


@dataclass(frozen=True, slots=True)
class _Proof:
    """The closed sub-tableau s' at a goal, by goal of the source state.

    ``rules`` and ``children`` are each goal's rule and child goals,
    ``order`` numbers its goals as the replay of the extracted task does:
    the unit's start is 1 and the root goal 2. ``self_contained`` is
    whether every reduction and factorisation in it uses a source inside it.
    """

    rules: dict[int, Rule]
    children: dict[int, tuple[int, ...]]
    order: dict[int, int]
    application_ids: frozenset[int]
    self_contained: bool

    @staticmethod
    def of(state: State, goal_id: int) -> _Proof:
        tableau = state.tableau
        rules: dict[int, Rule] = {}
        children: dict[int, tuple[int, ...]] = {}
        order: dict[int, int] = {}
        application_ids: set[int] = set()
        goal_ids: set[int] = set()
        stack = [goal_id]
        while stack:
            current = stack.pop()
            goal_ids.add(current)
            application_id = tableau.goals[current].applied_rule_application_id
            if application_id is None:
                continue
            application = tableau.rule_applications[application_id]
            order[current] = len(order) + 2
            rules[current] = application.rule
            children[current] = application.child_goal_ids
            application_ids.add(application_id)
            stack.extend(reversed(application.child_goal_ids))
        self_contained = all(
            rule.source_goal_id in goal_ids
            for rule in rules.values()
            if isinstance(rule, (Reduction, Factorization))
        )
        return _Proof(
            rules=rules,
            children=children,
            order=order,
            application_ids=frozenset(application_ids),
            self_contained=self_contained,
        )


class _KeptRun:
    """The kept steps of one run, rebuilt and labelled on the reached task.

    Goals and applications of the source state map to the rebuilt state's
    through ``goal_map`` and ``application_map``. An application is
    proof-producing when it makes s''s rule at the goal of s' it stands for,
    so one undone and made again is still proof-producing: ``proof_goal``
    and ``standing_for`` pair the run's goals with the goals of s' they
    stand for, along proof-producing applications from the root.
    ``off_proof`` holds the standing applications at or below the root that
    are not proof-producing, ``phantoms`` those the reached task could not
    make. ``tried`` is the depth-first agents' memory: the alternatives
    tried at a rebuilt goal since the run last generated them.
    """

    def __init__(
        self,
        *,
        recipe: PerformanceRecipe,
        scheme: Scheme,
        matrix: Matrix,
        goal_id: int,
        proof: _Proof,
        clause_index: dict[int, int],
        emitted: set[tuple[object, ...]],
        digest: str,
    ) -> None:
        self.recipe = recipe
        self.scheme = scheme
        self.proof = proof
        self.clause_index = clause_index
        self.emitted = emitted
        self.digest = digest
        agent_class = recipe.agent_class
        self.remembers = isinstance(agent_class, type) and issubclass(
            agent_class, OnlineDFSAgent
        )
        self.state = State(matrix=matrix, tableau=Tableau())
        root = self.state.tableau.root
        start = next(
            (
                action
                for action in Dynamics.apply_actions(
                    self.state, root, start=recipe.options.start
                ).start
                if action.rule.clause_idx == 0
            ),
            None,
        )
        if start is None:
            raise _RelabellingError("the reached task offers no start on its unit")
        Dynamics.transition(self.state, start)
        start_id = root.applied_rule_application_id
        if start_id is None:
            raise _RelabellingError("the start on the unit installed nothing")
        (unit_goal,) = self.state.tableau.rule_applications[start_id].child_goal_ids
        self.goal_map: dict[int, int] = {goal_id: unit_goal}
        self.goal_source: dict[int, int] = {unit_goal: goal_id}
        self.application_map: dict[int, int] = {}
        self.application_source: dict[int, int] = {}
        self.application_children: dict[int, tuple[int, ...]] = {}
        self.proof_goal: dict[int, int] = {goal_id: goal_id}
        self.standing_for: dict[int, int] = {goal_id: goal_id}
        self.off_proof: set[int] = set()
        self.phantoms: dict[int, tuple[int, ...]] = {}
        self.tried: dict[int, set[tuple[object, ...]]] = {}

    def relabel(
        self,
        steps: Sequence[_Step],
        address: tuple[int, ...],
        done: int,
        tally: SchemeCounts,
    ) -> list[tuple[GraphInput, int, int, int]]:
        """Examples for the kept steps after ``done``; earlier ones only rebuild."""

        labelled: list[tuple[GraphInput, int, int, int]] = []
        depth = len(address)
        for step in steps:
            fresh = step.index > done
            if step.address[:depth] == address:
                if fresh:
                    tally.kept_steps += 1
                    example = self._label(step, tally)
                    if example is not None:
                        labelled.append(example)
                self._advance(step)
            elif fresh:
                tally.dropped_steps += 1
            if step.rule is None and step.focus_id is not None:
                # A depth-first agent undoes only once the first open goal
                # has no alternatives left, and forgets them as it does.
                target = self.goal_map.get(step.focus_id)
                if target is not None:
                    self.tried.pop(target, None)
        return labelled

    def _label(
        self, step: _Step, tally: SchemeCounts
    ) -> tuple[GraphInput, int, int, int] | None:
        if not step.observed:
            tally.unobserved += 1
            return None
        if self.phantoms:
            tally.diverged += 1
            return None
        if self.remembers and step.rule is None:
            # The depth-first agents show an undo only as the sole candidate.
            tally.forced += 1
            return None
        exposed = self._exposed()
        if len(exposed) < 2:
            tally.forced += 1
            return None
        keys = [_key(action) for action in exposed]
        own = _find(keys, self._run_key(step))
        on_proof = not self.off_proof
        if self.scheme == "own-action":
            label = own
        elif on_proof:
            label = self._replay_choice(exposed, keys)
        else:
            oldest = self.application_map[min(self.off_proof)]
            label = _find(keys, ("undo", oldest))
        if label is None:
            tally.unexposed += 1
            return None
        signature = (self.digest, self._signature(), self._shapes(exposed), label)
        if signature in self.emitted:
            tally.repeated += 1
            return None
        self.emitted.add(signature)
        if on_proof:
            tally.on_proof += 1
        else:
            tally.off_proof += 1
        if label != own:
            tally.corrections += 1
        return (
            self.recipe.preprocess(self.state, exposed),
            label,
            step.index + 1,
            self._proof_position(exposed[label]),
        )

    def _exposed(self) -> tuple[Action, ...]:
        """The candidates the recipe's agent shows at the rebuilt state."""

        shown: list[tuple[Action, ...]] = []

        def capture(state: State, actions: Sequence[Action]) -> Action:
            shown.append(tuple(actions))
            return actions[0]

        self.recipe.with_chooser(capture, initial_depth=_UNGATED)(self.state)
        if not shown:
            return ()
        exposed = shown[0]
        head = exposed[0]
        if self.remembers and isinstance(head, ApplyAction):
            tried = self.tried.get(head.goal_id)
            if tried:
                exposed = tuple(action for action in exposed if _key(action) not in tried)
        return exposed

    def _advance(self, step: _Step) -> None:
        """Make the step on the rebuilt state, or note that it cannot be made."""

        tableau = self.state.tableau
        if step.rule is None:
            depth = len(step.address)
            self.phantoms = {
                application_id: address
                for application_id, address in self.phantoms.items()
                if address[:depth] != step.address
            }
            target = self.application_map.get(step.application_id)
            if target is None:
                return
            before = set(tableau.rule_applications)
            Dynamics.transition(self.state, UndoAction(target))
            for removed in before.difference(tableau.rule_applications):
                source = self.application_source.pop(removed)
                del self.application_map[source]
                self.off_proof.discard(source)
                for child in self.application_children.pop(source, ()):
                    proof_goal = self.proof_goal.pop(child, None)
                    if proof_goal is not None:
                        self.standing_for.pop(proof_goal, None)
            return

        key = self._mapped_key(step.goal_id, step.rule)
        action = None if key is None else self._action(key)
        if action is None:
            self.phantoms[step.application_id] = step.address
            return
        Dynamics.transition(self.state, action)
        installed_id = tableau.goals[action.goal_id].applied_rule_application_id
        if installed_id is None:
            raise _RelabellingError("a rebuilt step installed no rule application")
        installed = tableau.rule_applications[installed_id]
        if len(installed.child_goal_ids) != len(step.child_goal_ids):
            raise _RelabellingError("a rebuilt step produced different children")
        for source, target in zip(step.child_goal_ids, installed.child_goal_ids):
            self.goal_map[source] = target
            self.goal_source[target] = source
        self.application_map[step.application_id] = installed_id
        self.application_source[installed_id] = step.application_id
        self.application_children[step.application_id] = step.child_goal_ids
        proof_goal = self.proof_goal.get(step.goal_id)
        if proof_goal is not None and self._produces(step.rule, proof_goal):
            for child, proof_child in zip(step.child_goal_ids, self.proof.children[proof_goal]):
                self.proof_goal[child] = proof_child
                self.standing_for[proof_child] = child
        else:
            self.off_proof.add(step.application_id)
        if self.remembers:
            self.tried.setdefault(action.goal_id, set()).add(_key(action))

    def _action(self, key: tuple[object, ...]) -> ApplyAction | None:
        goal_id = key[0]
        if not isinstance(goal_id, int):
            return None
        goal = self.state.tableau.goals.get(goal_id)
        if goal is None:
            return None
        options = self.recipe.options
        candidates = Dynamics.apply_actions(
            self.state,
            goal,
            factorization=options.factorization,
            start=options.start,
            regularity=options.regularity,
        )
        return next(
            (candidate for candidate in candidates.ordered() if _key(candidate) == key),
            None,
        )

    def _mapped_key(self, goal_id: int, rule: Rule) -> tuple[object, ...] | None:
        """The rebuilt action's key for a source application, if it maps."""

        target = self.goal_map.get(goal_id)
        if target is None:
            return None
        if isinstance(rule, Extension):
            clause_idx = None if rule.clause_idx is None else self.clause_index.get(rule.clause_idx)
            return None if clause_idx is None else (target, "e", clause_idx, rule.lit_idx)
        if isinstance(rule, Reduction):
            source = self.goal_map.get(rule.source_goal_id)
            return None if source is None else (target, "r", source)
        if isinstance(rule, Factorization):
            source = self.goal_map.get(rule.source_goal_id)
            return None if source is None else (target, "f", rule.mode, source)
        return None

    def _run_key(self, step: _Step) -> tuple[object, ...] | None:
        if step.rule is None:
            target = self.application_map.get(step.application_id)
            return None if target is None else ("undo", target)
        return self._mapped_key(step.goal_id, step.rule)

    def _produces(self, rule: Rule, proof_goal: int) -> bool:
        """Whether ``rule`` is s''s rule at ``proof_goal``."""

        proof_rule = self.proof.rules.get(proof_goal)
        if isinstance(rule, Extension) and isinstance(proof_rule, Extension):
            return rule.clause_idx == proof_rule.clause_idx and rule.lit_idx == proof_rule.lit_idx
        if isinstance(rule, Reduction) and isinstance(proof_rule, Reduction):
            return self.proof_goal.get(rule.source_goal_id) == proof_rule.source_goal_id
        if isinstance(rule, Factorization) and isinstance(proof_rule, Factorization):
            return rule.mode == proof_rule.mode and (
                self.proof_goal.get(rule.source_goal_id) == proof_rule.source_goal_id
            )
        return False

    def _proof_key(self, goal_id: int) -> tuple[object, ...] | None:
        """The key of s''s rule at the rebuilt goal, if the goal stands for one of s'."""

        source = self.goal_source.get(goal_id)
        proof_goal = None if source is None else self.proof_goal.get(source)
        rule = None if proof_goal is None else self.proof.rules.get(proof_goal)
        if isinstance(rule, Extension):
            clause_idx = None if rule.clause_idx is None else self.clause_index.get(rule.clause_idx)
            return None if clause_idx is None else (goal_id, "e", clause_idx, rule.lit_idx)
        if isinstance(rule, (Reduction, Factorization)):
            standing = self.standing_for.get(rule.source_goal_id)
            target = None if standing is None else self.goal_map.get(standing)
            if target is None:
                return None
            if isinstance(rule, Reduction):
                return (goal_id, "r", target)
            return (goal_id, "f", rule.mode, target)
        return None

    def _replay_choice(
        self, exposed: Sequence[Action], keys: Sequence[tuple[object, ...]]
    ) -> int | None:
        """The replay's pick: the first candidate that is an open goal's proof step."""

        for index, action in enumerate(exposed):
            if isinstance(action, ApplyAction) and keys[index] == self._proof_key(
                action.goal_id
            ):
                return index
        return None

    def _proof_position(self, action: Action) -> int:
        if not isinstance(action, ApplyAction):
            return 0
        if _key(action) != self._proof_key(action.goal_id):
            return 0
        proof_goal = self.proof_goal.get(self.goal_source[action.goal_id])
        return 0 if proof_goal is None else self.proof.order.get(proof_goal, 0)

    def _signature(self) -> frozenset[tuple[object, ...]]:
        """The rebuilt tableau up to goal and instance numbering."""

        tableau = self.state.tableau
        return frozenset(
            _shape(tableau, application.parent_goal_id, application.rule)
            for application in tableau.rule_applications.values()
        )

    def _shapes(self, exposed: Sequence[Action]) -> tuple[tuple[object, ...], ...]:
        tableau = self.state.tableau
        shapes: list[tuple[object, ...]] = []
        for action in exposed:
            if isinstance(action, UndoAction):
                application = tableau.rule_applications[action.step_id]
                shapes.append(("undo", tableau.goals[application.parent_goal_id].address))
            else:
                shapes.append(_shape(tableau, action.goal_id, action.rule))
        return tuple(shapes)


def _record_step(run: _Run, state: State) -> None:
    """Record the step from the last observed state to this one.

    One new application is an apply; fewer standing applications and no
    new one is an undo of the oldest removed. Anything else means states
    went unobserved, and the record restarts from the current tableau.
    """

    tableau = state.tableau
    applications = tableau.rule_applications
    added = tableau.next_rule_application_id - run.next_application_id
    removed = len(run.standing) + added - len(applications)
    newest = tableau.next_rule_application_id - 1
    if added == 0 and removed == 0:
        pass
    elif added == 1 and removed == 0 and newest in applications:
        _record_apply(run, state, newest, observed=True)
    elif added == 0 and removed > 0:
        gone = [app_id for app_id in run.standing if app_id not in applications]
        undone = min(gone)
        _, goal_id, address = run.standing[undone]
        run.steps.append(
            _Step(
                index=run.index,
                goal_id=goal_id,
                address=address,
                application_id=undone,
                rule=None,
                focus_id=run.focus_id,
            )
        )
        for app_id in gone:
            del run.standing[app_id]
        if goal_id == tableau.root_goal_id:
            # The start is undone and every goal with it.
            run.first_index = run.index
            run.steps.clear()
            run.relabelled.clear()
    else:
        run.first_index = run.index
        run.steps.clear()
        run.standing.clear()
        run.relabelled.clear()
        for app_id in sorted(applications):
            _record_apply(run, state, app_id, observed=False)
    run.next_application_id = tableau.next_rule_application_id
    run.focus_id = state.fringe[0].goal_id if state.fringe else None


def _record_apply(run: _Run, state: State, application_id: int, *, observed: bool) -> None:
    tableau = state.tableau
    application = tableau.rule_applications[application_id]
    goal = tableau.goals[application.parent_goal_id]
    index = run.index
    run.steps.append(
        _Step(
            index=index,
            goal_id=goal.goal_id,
            address=goal.address,
            application_id=application_id,
            rule=application.rule,
            child_goal_ids=application.child_goal_ids,
            focus_id=run.focus_id if observed else None,
            observed=observed,
        )
    )
    run.standing[application_id] = (index, goal.goal_id, goal.address)


def _clause_index(
    state: State, proof: _Proof, task: ExtractedTask, context: Context
) -> dict[int, int]:
    """Source clause index to the reached task's, as ``extraction`` lays it out."""

    count = len(state.matrix.clauses)
    if context == "matrix":
        index = {clause_idx: clause_idx + 1 for clause_idx in range(count)}
    else:
        index = {}
        for application_id in sorted(proof.application_ids):
            rule = state.tableau.rule_applications[application_id].rule
            if isinstance(rule, Extension) and rule.clause_idx is not None:
                index.setdefault(rule.clause_idx, len(index) + 1)
    if len(task.matrix.clauses) != len(index) + 1:
        raise _RelabellingError("the reached task's clauses are not laid out as expected")
    return index


def _key(action: Action) -> tuple[object, ...]:
    """An action's identity within one state, instance numbering aside."""

    if isinstance(action, UndoAction):
        return ("undo", action.step_id)
    rule = action.rule
    if isinstance(rule, Extension):
        return (action.goal_id, "e", rule.clause_idx, rule.lit_idx)
    if isinstance(rule, Reduction):
        return (action.goal_id, "r", rule.source_goal_id)
    if isinstance(rule, Factorization):
        return (action.goal_id, "f", rule.mode, rule.source_goal_id)
    return (action.goal_id, "s", rule.clause_idx)


def _shape(tableau: Tableau, goal_id: int, rule: Rule) -> tuple[object, ...]:
    """A rule at a goal, by address rather than goal number."""

    address = tableau.goals[goal_id].address
    if isinstance(rule, Extension):
        return (address, "e", rule.clause_idx, rule.lit_idx)
    if isinstance(rule, Reduction):
        return (address, "r", tableau.goals[rule.source_goal_id].address)
    if isinstance(rule, Factorization):
        return (address, "f", rule.mode, tableau.goals[rule.source_goal_id].address)
    return (address, "s", rule.clause_idx)


def _find(keys: Sequence[tuple[object, ...]], key: tuple[object, ...] | None) -> int | None:
    if key is None:
        return None
    return next((index for index, candidate in enumerate(keys) if candidate == key), None)


__all__ = ["RunRelabellingCritic", "Scheme", "SchemeCounts", "SubTableaux"]
