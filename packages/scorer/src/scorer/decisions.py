"""The decision store: proofs as action sequences, replayed per surface.

A decision is stored once, independently of any graph or network. Per
problem the store keeps π_leanCoP's proof as its rule applications in the
order they were made, each written as the goal's address and the rule's
identity (clause and literal, or the source goal's address). Replaying the
proof through a surface's agent recomputes every state, the candidates it
shows and the index of the proof's action among them; each graph variant
is built from those live states. The replay checksum, the candidate count
and chosen index of every decision, catches code that changed the
candidates since the store was written.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from connections.agent import AgentOptions, OnlineIDAgent
from connections.environment.actions import Action, ApplyAction, UndoAction
from connections.environment.dynamics import Dynamics
from connections.environment.rules import Extension, Factorization, Reduction, Start
from connections.environment.state import State
from connections.interaction.rollout import rollout
from connections.interaction.run import Problem, build_state
from imitation.profile import Profile
from pycop.leancop import first

from scorer.surfaces import SURFACES, surface_agent

# One rule application: (address, kind, identity...). Start carries its
# clause, extension its clause and literal, reduction its source goal's
# address, factorization its mode and source goal's address.
Step = tuple[Any, ...]

KINDS: tuple[str, ...] = ("start", "extension", "reduction", "factorization", "undo")


class ReplayError(RuntimeError):
    """A stored proof the surface could not reconstruct."""


@dataclass(frozen=True, slots=True)
class ProofRecord:
    """One problem's entry: the proof if one was found, and how it was found.

    ``problem`` is the path relative to the corpus root. ``steps`` is
    ``None`` when the search found no proof within its budget.
    ``replays`` maps a surface to its decision count and checksum.
    """

    problem: str
    split: str
    search_steps: int
    elapsed_seconds: float
    steps: tuple[Step, ...] | None
    replays: dict[str, dict[str, Any]] = field(default_factory=dict)
    error: str | None = None

    def to_json(self) -> dict[str, Any]:
        return {
            "problem": self.problem,
            "split": self.split,
            "search_steps": self.search_steps,
            "elapsed_seconds": self.elapsed_seconds,
            "steps": None
            if self.steps is None
            else [_step_json(s) for s in self.steps],
            "replays": self.replays,
            "error": self.error,
        }

    @classmethod
    def from_json(cls, payload: dict[str, Any]) -> ProofRecord:
        steps = payload.get("steps")
        return cls(
            problem=str(payload["problem"]),
            split=str(payload["split"]),
            search_steps=int(payload["search_steps"]),
            elapsed_seconds=float(payload["elapsed_seconds"]),
            steps=None if steps is None else tuple(_step_from_json(s) for s in steps),
            replays=dict(payload.get("replays") or {}),
            error=payload.get("error"),
        )


@dataclass(frozen=True, slots=True)
class Decision:
    """One decision of a replay. ``state`` is live: read it during the visit.

    ``index`` numbers the decisions of the replay; ``step_index`` names the
    proof step being taken. Forced moves, with one candidate, are not
    decisions and are not visited.
    """

    state: State
    actions: tuple[Action, ...]
    chosen_index: int
    index: int
    step_index: int

    @property
    def kinds(self) -> tuple[str, ...]:
        return tuple(action_kind(action) for action in self.actions)

    @property
    def contested(self) -> bool:
        """The chosen edit has at least two rivals of its kind and is not
        the first of them, so neither the kind nor leanCoP's order decides."""

        kinds = self.kinds
        chosen_kind = kinds[self.chosen_index]
        same = [index for index, kind in enumerate(kinds) if kind == chosen_kind]
        return len(same) >= 3 and same[0] != self.chosen_index


# -- finding proofs -----------------------------------------------------------


def find_proof(
    problem: Problem,
    chosen: Profile,
    *,
    step_limit: int,
    timeout_seconds: float | None,
) -> tuple[State | None, int, float]:
    """π_leanCoP on one problem: the closed state if it found a proof.

    The agent is leanCoP's: iterative deepening with the first-action
    chooser, under the profile's options, which is what ``pycop`` runs.
    """

    started = time.monotonic()
    state = build_state(problem, matrix_options=chosen.matrix)
    agent = OnlineIDAgent(first, chosen.options)
    deadline = None if timeout_seconds is None else started + timeout_seconds
    attempt = rollout(
        state, agent, step_limit=step_limit, deadline=deadline, record=False
    )
    elapsed = time.monotonic() - started
    closed = attempt.state if attempt.state.tableau.root.closed else None
    return closed, attempt.steps, elapsed


def proof_steps(closed: State) -> tuple[Step, ...]:
    """The closed tableau's rule applications in the order they were made."""

    tableau = closed.tableau
    goal_ids = [
        goal_id
        for goal_id, goal in tableau.goals.items()
        if goal.applied_rule_application_id is not None
    ]
    goal_ids.sort(
        key=lambda goal_id: tableau.goals[goal_id].applied_rule_application_id
    )
    return tuple(_step(closed, goal_id) for goal_id in goal_ids)


def _step(state: State, goal_id: int) -> Step:
    tableau = state.tableau
    goal = tableau.goals[goal_id]
    application_id = goal.applied_rule_application_id
    assert application_id is not None
    rule = tableau.rule_applications[application_id].rule
    address = tuple(goal.address)
    if isinstance(rule, Start):
        return (address, "start", rule.clause_idx)
    if isinstance(rule, Extension):
        return (address, "extension", rule.clause_idx, rule.lit_idx)
    if isinstance(rule, Reduction):
        return (address, "reduction", tuple(tableau.goals[rule.source_goal_id].address))
    if isinstance(rule, Factorization):
        source = tuple(tableau.goals[rule.source_goal_id].address)
        return (address, "factorization", rule.mode, source)
    raise ReplayError(f"a closed proof has an unknown rule: {rule!r}")


# -- replay -------------------------------------------------------------------


def action_kind(action: Action) -> str:
    if isinstance(action, UndoAction):
        return "undo"
    rule = action.rule
    if isinstance(rule, Start):
        return "start"
    if isinstance(rule, Extension):
        return "extension"
    if isinstance(rule, Reduction):
        return "reduction"
    if isinstance(rule, Factorization):
        return "factorization"
    raise TypeError(f"unsupported action: {action!r}")


def _matches(state: State, action: Action, step: Step) -> bool:
    if not isinstance(action, ApplyAction):
        return False
    goals = state.tableau.goals
    goal = goals.get(action.goal_id)
    if goal is None or tuple(goal.address) != step[0]:
        return False
    rule = action.rule
    kind = step[1]
    if kind == "start":
        return isinstance(rule, Start) and rule.clause_idx == step[2]
    if kind == "extension":
        return (
            isinstance(rule, Extension)
            and rule.clause_idx == step[2]
            and rule.lit_idx == step[3]
        )
    if kind == "reduction":
        return (
            isinstance(rule, Reduction)
            and _address(state, rule.source_goal_id) == step[2]
        )
    if kind == "factorization":
        return (
            isinstance(rule, Factorization)
            and rule.mode == step[2]
            and _address(state, rule.source_goal_id) == step[3]
        )
    return False


def _address(state: State, goal_id: int) -> tuple[int, ...] | None:
    goal = state.tableau.goals.get(goal_id)
    return None if goal is None else tuple(goal.address)


@dataclass(slots=True)
class _StepChooser:
    steps: Sequence[Step]
    visit: Callable[[Decision], None] | None
    position: int = 0
    trace: list[tuple[int, int]] = field(default_factory=list)

    def __call__(self, state: State, actions: Sequence[Action]) -> Action:
        if self.position >= len(self.steps):
            raise ReplayError("replay asked for an action after the last proof step")
        step = self.steps[self.position]
        for index, action in enumerate(actions):
            if _matches(state, action, step):
                break
        else:
            raise ReplayError(
                f"the surface did not show proof step {self.position}: {step!r}"
            )
        if len(actions) > 1:
            decision = Decision(
                state=state,
                actions=tuple(actions),
                chosen_index=index,
                index=len(self.trace),
                step_index=self.position,
            )
            self.trace.append((len(actions), index))
            if self.visit is not None:
                self.visit(decision)
        self.position += 1
        return actions[index]


def replay(
    state: State,
    steps: Sequence[Step],
    surface: str,
    options: AgentOptions,
    visit: Callable[[Decision], None] | None = None,
) -> tuple[tuple[int, int], ...]:
    """Replay a proof from the empty tableau through a surface's agent.

    ``visit`` sees each decision while its state is live. Returns the
    candidate count and chosen index of every decision, the replay's trace.
    """

    if state.tableau.rule_applications:
        raise ReplayError("replay starts from the empty tableau")
    initial_depth = max(len(step[0]) for step in steps) + 1
    chooser = _StepChooser(steps, visit)
    agent = surface_agent(surface, chooser, options, initial_depth=initial_depth)
    while not state.tableau.root.closed:
        action = agent(state)
        if not isinstance(action, ApplyAction):
            raise ReplayError("replay reached a state with no proof action")
        Dynamics.transition(state, action)
    if chooser.position != len(steps):
        raise ReplayError("the tableau closed before every proof step was used")
    return tuple(chooser.trace)


def checksum(trace: Sequence[tuple[int, int]]) -> str:
    text = json.dumps([list(entry) for entry in trace], separators=(",", ":"))
    return hashlib.blake2b(text.encode("utf-8"), digest_size=16).hexdigest()


def replay_summary(
    state_factory: Callable[[], State], steps: Sequence[Step], options: AgentOptions
) -> dict[str, dict[str, Any]]:
    """Decision counts and checksums of a proof's replay on every surface."""

    summary: dict[str, dict[str, Any]] = {}
    for surface in SURFACES:
        try:
            trace = replay(state_factory(), steps, surface, options)
        except ReplayError as error:
            summary[surface] = {"error": str(error)}
            continue
        summary[surface] = {"decisions": len(trace), "checksum": checksum(trace)}
    return summary


# -- the store on disk --------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Store:
    """A corpus's decision store: ``meta.json`` and ``proofs.jsonl``.

    ``meta`` holds the corpus root, the profile, the budgets, the split and
    the provenance of the collecting run.
    """

    meta: dict[str, Any]
    records: tuple[ProofRecord, ...]

    @property
    def root(self) -> Path:
        return Path(self.meta["corpus_root"])

    def problem(self, record: ProofRecord) -> Problem:
        return Problem(self.root / record.problem)

    def proofs(
        self, splits: Sequence[str] = ("train", "validation")
    ) -> Iterator[ProofRecord]:
        """Records with a proof that replays on every surface, in the given splits."""

        for record in self.records:
            if record.steps is None or record.split not in splits:
                continue
            if any("error" in record.replays.get(s, {"error": ""}) for s in SURFACES):
                continue
            yield record


def write_store(
    directory: str | Path, meta: dict[str, Any], records: Sequence[ProofRecord]
) -> None:
    out = Path(directory)
    out.mkdir(parents=True, exist_ok=True)
    _atomic_write(out / "meta.json", json.dumps(meta, indent=2, sort_keys=True) + "\n")
    lines = "".join(json.dumps(r.to_json(), sort_keys=True) + "\n" for r in records)
    _atomic_write(out / "proofs.jsonl", lines)


def read_store(directory: str | Path) -> Store:
    path = Path(directory)
    meta = json.loads((path / "meta.json").read_text(encoding="utf-8"))
    with (path / "proofs.jsonl").open(encoding="utf-8") as file:
        records = tuple(
            ProofRecord.from_json(json.loads(line)) for line in file if line.strip()
        )
    return Store(meta=meta, records=records)


def _atomic_write(path: Path, text: str) -> None:
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def _step_json(step: Step) -> list[Any]:
    return [list(item) if isinstance(item, tuple) else item for item in step]


def _step_from_json(payload: list[Any]) -> Step:
    return tuple(tuple(item) if isinstance(item, list) else item for item in payload)


__all__ = [
    "KINDS",
    "Decision",
    "ProofRecord",
    "ReplayError",
    "Step",
    "Store",
    "action_kind",
    "checksum",
    "find_proof",
    "proof_steps",
    "read_store",
    "replay",
    "replay_summary",
    "write_store",
]
