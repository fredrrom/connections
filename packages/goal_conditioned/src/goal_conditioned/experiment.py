"""The harness: proof aggregation and its goal-conditioned variant.

One run is one arm: a critic and a mixing weight alpha. The split, the
option profile, the budgets, the rounds and the learner are shared, so
proof aggregation (the proof critic) and goal-conditioned aggregation (a
relabelling critic) differ only in the critic and alpha.

A round is one pass of ``imitation``'s experiment loop over the training
split -- every task ``episodes_per_problem`` times under the current frozen
policy -- followed by the actor-learner's barrier, which retrains from
scratch on all feedback so far when the pass brought new choicepoints.
Round 0 acts with the base chooser, the model trained at the end of round k
acts in round k + 1, and the model trained at the end of the last round is
the final agent, which is evaluated but collects no data. A round that
changed nothing (no new decided task, no retraining) ends the run early:
deterministic actors under the same model would repeat it. The base
chooser is the first-action chooser, or, with ``random_base``, a uniform
choice from a generator seeded per episode, so a random episode is the
same in every run with the same seed.

After the last round the final agent and pi_leanCoP (iterative deepening
with the first-action chooser, under the same option profile) run on the
training split and on the holdout, which no data-collecting episode
touches. ``evaluate_final=False`` skips this, for runs that only need the
relabelling counts.

A run at budget H stops at T = min(H, first t with s_t closed), and a
closure at t = H counts as success: the library's step limit counts
actions, and the agent still observes the state its last step reached.
Every episode records T, so the budget curve J_S(H') for H' <= H is the
share of tasks with ``solved`` and T <= H'.

Files written under the output directory:

- ``config.json``: the arm, the plan, the run's settings, and its
  provenance (commit, clean or not, machine);
- ``split.json``: the split seed and the train and holdout problem lists;
- ``training.jsonl``: one line per training episode, appended per round;
- ``rounds.json``: per-round totals and wall times, rewritten per round,
  and the training, evaluation and total wall times at the end;
- ``relabelling.json``: the critic's counts per round and its reached
  sources, rewritten per round (not for the proof critic);
- ``round_NNN/``: the checkpoint trained at the end of round NNN;
- ``evaluation.jsonl``: one line per agent, split and problem (not
  written when the evaluation is skipped);
- ``examples.jsonl``: all feedback the critic produced, both groups.
"""

from __future__ import annotations

import dataclasses
import json
import logging
import os
import random
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import Executor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from connections.interaction.strategy import MatrixOptions
from connections.agent import Agent, Chooser, OnlineIDAgent
from connections.environment.actions import Action
from connections.environment.state import State
from connections.interaction.records import Rollout
from connections.interaction.run import Problem

from imitation.actor_learner import (
    ActorLearnerAgent,
    DAggerAgent,
    Explore,
    first_action,
)
from imitation.critic import Critic
from imitation.provenance import provenance
from imitation.experiment import AttemptMeasures, from_rollout, run_experiment
from imitation.performance import PerformanceRecipe
from imitation.records import write_examples
from imitation.tasks import EpisodeTask, holdout_split

from goal_conditioned.mixing import MixingCritic, MixingLearner

logger = logging.getLogger(__name__)

BASE_AGENT = "pi_leancop"

ARTIFACTS = (
    "config.json",
    "split.json",
    "training.jsonl",
    "rounds.json",
    "relabelling.json",
    "evaluation.jsonl",
    "examples.jsonl",
)


@dataclass(frozen=True, slots=True)
class Arm:
    """What tells one arm from another under the same plan.

    ``agent`` names the final learned agent in the records, e.g. ``pi_dfs``;
    ``base`` names the chooser that acts before any training.
    """

    method: str
    critic: str
    alpha: float
    agent: str
    base: str = "first"


@dataclass(frozen=True, slots=True)
class Plan:
    """The budgets every arm shares, and the matrix it builds states with.

    ``total_steps`` optionally caps the steps summed over training episodes;
    it is checked between rounds. ``matrix`` is the profile's half that the
    agents do not carry: clausification, reordering, conjecture marking.
    """

    horizon: int
    max_rounds: int = 5
    total_steps: int | None = None
    episodes_per_problem: int = 1
    timeout_seconds: float | None = None
    matrix: MatrixOptions = MatrixOptions()

    def __post_init__(self) -> None:
        if self.horizon < 1:
            raise ValueError("horizon must be positive")
        if self.max_rounds < 1:
            raise ValueError("max_rounds must be positive")


@dataclass(frozen=True, slots=True)
class Split:
    """A seeded train/holdout partition of the selected problems."""

    seed: int
    holdout_fraction: float
    train: tuple[Problem, ...]
    holdout: tuple[Problem, ...]

    def to_json(self) -> dict[str, Any]:
        return {
            "seed": self.seed,
            "holdout_fraction": self.holdout_fraction,
            "train": [str(problem.path) for problem in self.train],
            "holdout": [str(problem.path) for problem in self.holdout],
        }


def make_split(
    problems: Sequence[Problem], *, holdout_fraction: float, seed: int
) -> Split:
    train, holdout = holdout_split(
        problems, holdout_fraction=holdout_fraction, seed=seed
    )
    return Split(
        seed=seed, holdout_fraction=holdout_fraction, train=train, holdout=holdout
    )


# The base chooser.


@dataclass(slots=True)
class RandomChooser:
    """Uniform over the shown candidates, from its own generator."""

    rng: random.Random

    def __call__(self, state: State, actions: Sequence[Action]) -> Action:
        _ = state
        return actions[self.rng.randrange(len(actions))]


def random_base(seed: int) -> Explore:
    """Replace the first-action base chooser by a uniform random one.

    Each episode gets its own generator, seeded by the seed, the problem
    and the trajectory index, so an episode does not depend on which
    others ran before it or beside it. Learned choosers pass unchanged.
    """

    def explore(choose: Chooser, task: EpisodeTask) -> Chooser:
        if choose is not first_action:
            return choose
        return RandomChooser(
            random.Random(f"{seed}:{task.problem.path}:{task.trajectory_index}")
        )

    return explore


# Episode outcomes, read off at the driver.


@dataclass(frozen=True, slots=True)
class Outcome:
    """How one episode ended.

    ``status`` is the agent's status, or the truncation when a budget cut
    the episode off. ``seconds`` runs from the first to the last agent
    call: acting and the critic, not reading the problem.
    """

    problem: str
    trajectory: int
    status: str
    measures: AttemptMeasures
    seconds: float | None


class _Clocked(Agent):
    """An actor that notes when it was first and last called."""

    def __init__(self, inner: Agent) -> None:
        super().__init__(inner.options)
        self.inner = inner
        self.first: float | None = None
        self.last: float | None = None

    def __call__(self, state: State) -> Action | None:
        if self.first is None:
            self.first = time.perf_counter()
        action = self.inner(state)
        self.status = self.inner.status
        self.last = time.perf_counter()
        return action


class EpisodeLog:
    """Outcomes and wall times of the episodes of one agent.

    Both hooks run on the driver's thread: actors are requested and
    episodes reported there, whatever the executor.
    """

    def __init__(self) -> None:
        self._clocks: dict[tuple[str, int], _Clocked] = {}
        self._outcomes: list[Outcome] = []

    def wrap(self, task: EpisodeTask | None, actor: Agent) -> Agent:
        if task is None:
            return actor
        clocked = _Clocked(actor)
        self._clocks[(str(task.problem.path), task.trajectory_index)] = clocked
        return clocked

    def note(self, task: EpisodeTask, attempt: Rollout) -> None:
        key = (str(task.problem.path), task.trajectory_index)
        clock = self._clocks.pop(key, None)
        seconds = None
        if clock is not None and clock.first is not None and clock.last is not None:
            seconds = clock.last - clock.first
        if attempt.status is not None:
            status = attempt.status.value
        else:
            status = "none" if attempt.truncation is None else attempt.truncation.value
        measures = from_rollout(attempt)
        self._outcomes.append(
            Outcome(
                problem=key[0],
                trajectory=key[1],
                status=status,
                measures=measures,
                seconds=seconds,
            )
        )

    def drain(self) -> tuple[Outcome, ...]:
        outcomes = tuple(self._outcomes)
        self._outcomes.clear()
        return outcomes


class AggregationAgent(DAggerAgent):
    """The DAgger agent with an episode log."""

    def __init__(
        self,
        recipe: PerformanceRecipe,
        *,
        log: EpisodeLog,
        output_dir: str | Path,
        critic: Critic,
        learner: MixingLearner,
        explore: Explore | None = None,
    ) -> None:
        super().__init__(
            recipe,
            output_dir=output_dir,
            critic=critic,
            learner=learner,
            explore=explore,
        )
        self.log = log

    def subagent(self, task: EpisodeTask | None) -> Agent:
        return self.log.wrap(task, super().subagent(task))

    def observe_episode(self, task: EpisodeTask, attempt: Rollout) -> None:
        super().observe_episode(task, attempt)
        self.log.note(task, attempt)


class FrozenAgent(ActorLearnerAgent):
    """A fixed policy with an episode log: evaluation only.

    ``build`` makes the actor for an episode's task.
    """

    def __init__(
        self, build: Callable[[EpisodeTask | None], Agent], *, log: EpisodeLog
    ) -> None:
        super().__init__(build)
        self.log = log

    def subagent(self, task: EpisodeTask | None) -> Agent:
        return self.log.wrap(task, super().subagent(task))

    def observe_episode(self, task: EpisodeTask, attempt: Rollout) -> None:
        super().observe_episode(task, attempt)
        self.log.note(task, attempt)


def evaluate(
    build: Callable[[EpisodeTask | None], Agent],
    problems: Sequence[Problem],
    *,
    plan: Plan,
    executor: Executor | None = None,
) -> tuple[Outcome, ...]:
    """One episode per problem of a fixed policy at budget H."""

    if not problems:
        return ()
    log = EpisodeLog()
    run_experiment(
        FrozenAgent(build, log=log),
        problems,
        horizon=plan.horizon,
        total_steps=0,
        timeout_seconds=plan.timeout_seconds,
        executor=executor,
        matrix=plan.matrix,
    )
    return log.drain()


# The run.


@dataclass(frozen=True, slots=True)
class RoundSummary:
    """One round: the pass over the training split and the barrier after it.

    ``policy`` names the policy that acted (``base`` or ``pi_k``, as in the
    examples' ``behavior_name``); ``policy_round`` is its index, which keys
    the critic's counts. ``seconds`` is the whole round, ``train_seconds``
    the barrier's retraining, ``episode_seconds`` the summed episode
    clocks. ``commanded`` and ``reached`` count the unique choicepoints the
    barrier trained on.
    """

    round: int
    policy: str
    policy_round: int
    episodes: int
    solved: int
    steps: int
    seconds: float
    episode_seconds: float
    trained: bool
    train_seconds: float | None
    checkpoint: str | None
    commanded: int | None
    reached: int | None
    feedback: int
    replay_failures: int


@dataclass(frozen=True, slots=True)
class ArmReport:
    rounds: tuple[RoundSummary, ...]
    stopped: str
    final_round: int
    training: tuple[tuple[int, tuple[Outcome, ...]], ...]
    evaluation: tuple[tuple[str, str, tuple[Outcome, ...]], ...]
    seconds: float


def run_arm(
    *,
    recipe: PerformanceRecipe,
    critic: Critic,
    learner: MixingLearner,
    split: Split,
    plan: Plan,
    arm: Arm,
    output: str | Path,
    executor: Executor | None = None,
    explore: Explore | None = None,
    evaluate_final: bool = True,
    settings: Mapping[str, Any] | None = None,
) -> ArmReport:
    """Train one arm for the plan's rounds, then evaluate it; write the files.

    ``explore`` is passed to the agent, e.g. ``random_base(seed)``.
    """

    started = time.perf_counter()
    output = Path(output)
    _claim(output)
    _write_json(
        output / "config.json",
        {
            "arm": dataclasses.asdict(arm),
            "plan": dataclasses.asdict(plan),
            "surface_key": recipe.surface_key(),
            "settings": dict(settings or {}),
            "provenance": provenance(),
        },
    )
    _write_json(output / "split.json", split.to_json())
    (output / "training.jsonl").write_text("", encoding="utf-8")

    log = EpisodeLog()
    agent = AggregationAgent(
        recipe,
        log=log,
        output_dir=output,
        critic=MixingCritic(inner=critic, alpha=arm.alpha),
        learner=learner,
        explore=explore,
    )
    rounds: list[RoundSummary] = []
    training: list[tuple[int, tuple[Outcome, ...]]] = []
    spent = 0
    stopped = "max_rounds"
    for round_index in range(plan.max_rounds):
        policy_round = agent.round_index
        policy = "base" if agent.model is None else f"pi_{policy_round}"
        updates = len(learner.history)
        round_started = time.perf_counter()
        run_experiment(
            agent,
            split.train,
            horizon=plan.horizon,
            total_steps=0,
            episodes_per_problem=plan.episodes_per_problem,
            timeout_seconds=plan.timeout_seconds,
            executor=executor,
            matrix=plan.matrix,
        )
        seconds = time.perf_counter() - round_started
        outcomes = log.drain()
        training.append((round_index, outcomes))
        spent += sum(outcome.measures.steps for outcome in outcomes)
        update = learner.history[-1] if len(learner.history) > updates else None
        summary = RoundSummary(
            round=round_index,
            policy=policy,
            policy_round=policy_round,
            episodes=len(outcomes),
            solved=sum(1 for outcome in outcomes if outcome.measures.success),
            steps=sum(outcome.measures.steps for outcome in outcomes),
            seconds=seconds,
            episode_seconds=sum(outcome.seconds or 0.0 for outcome in outcomes),
            trained=update is not None,
            train_seconds=None if update is None else update.seconds,
            checkpoint=None if update is None else update.output_dir,
            commanded=None if update is None else update.commanded,
            reached=None if update is None else update.reached,
            feedback=len(critic.feedback()),
            replay_failures=len(critic.failures),
        )
        rounds.append(summary)
        logger.info(
            "round %d (%s): %d/%d solved, %.1fs, %s",
            round_index,
            policy,
            summary.solved,
            summary.episodes,
            seconds,
            "retrained" if update is not None else "no retraining",
        )
        _append_lines(
            output / "training.jsonl",
            (
                _line(
                    outcome,
                    arm=arm,
                    agent=policy,
                    split="train",
                    round_index=round_index,
                    plan=plan,
                    seed=learner.training.seed,
                    split_seed=split.seed,
                )
                for outcome in outcomes
            ),
        )
        if arm.critic != "proof":
            _write_json(output / "relabelling.json", relabelling(critic, arm=arm))
        _write_rounds(output, rounds, stopped=None, final_round=agent.round_index)
        if agent.halted:
            stopped = "halted"
        elif plan.total_steps is not None and spent >= plan.total_steps:
            stopped = "total_steps"
        if stopped != "max_rounds":
            logger.info("stopping after round %d: %s", round_index, stopped)
            break
    _write_rounds(output, rounds, stopped=stopped, final_round=agent.round_index)
    training_seconds = time.perf_counter() - started

    def final(task: EpisodeTask | None) -> Agent:
        # Untrained, the final agent is the base, random or not.
        if agent.model is None and explore is not None and task is not None:
            return recipe.with_chooser(explore(first_action, task))
        return agent.performance_copy()

    def leancop(task: EpisodeTask | None) -> Agent:
        _ = task
        return OnlineIDAgent(first_action, recipe.options)

    evaluation: list[tuple[str, str, tuple[Outcome, ...]]] = []
    lines: list[dict[str, Any]] = []
    candidates = (
        (arm.agent, final, agent.round_index),
        (BASE_AGENT, leancop, None),
    )
    for name, build, round_index in candidates if evaluate_final else ():
        for split_name, problems in (("train", split.train), ("holdout", split.holdout)):
            outcomes = evaluate(build, problems, plan=plan, executor=executor)
            evaluation.append((name, split_name, outcomes))
            lines.extend(
                _line(
                    outcome,
                    arm=arm,
                    agent=name,
                    split=split_name,
                    round_index=round_index,
                    plan=plan,
                    seed=learner.training.seed,
                    split_seed=split.seed,
                )
                for outcome in outcomes
            )
    if evaluate_final:
        _write_lines(output / "evaluation.jsonl", lines)
    write_examples(output / "examples.jsonl", critic.feedback())
    seconds = time.perf_counter() - started
    _write_rounds(
        output,
        rounds,
        stopped=stopped,
        final_round=agent.round_index,
        seconds={
            "training": training_seconds,
            "evaluation": seconds - training_seconds,
            "total": seconds,
        },
    )
    return ArmReport(
        rounds=tuple(rounds),
        stopped=stopped,
        final_round=agent.round_index,
        training=tuple(training),
        evaluation=tuple(evaluation),
        seconds=seconds,
    )


def relabelling(critic: Critic, *, arm: Arm) -> dict[str, Any]:
    """The critic's relabelling counts per round and its reached sources.

    Count keys are the index of the policy that collected (the examples'
    ``round_index``), as strings. ``scheme_counts`` is written when the
    critic keeps it; other attributes a critic lacks are written empty.
    """

    payload: dict[str, Any] = {
        "critic": arm.critic,
        "alpha": arm.alpha,
        "counts": _per_round(getattr(critic, "counts", None) or {}),
        "reached_sources": dict(getattr(critic, "reached_sources", None) or {}),
        "replay_failures": len(critic.failures),
    }
    scheme_counts = getattr(critic, "scheme_counts", None)
    if scheme_counts is not None:
        payload["scheme_counts"] = _per_round(scheme_counts)
    return payload


def _per_round(counts: Mapping[int | None, Any]) -> dict[str, Any]:
    return {
        "none" if key is None else str(key): _as_dict(value)
        for key, value in sorted(
            counts.items(), key=lambda item: (item[0] is None, item[0] or 0)
        )
    }


def _write_rounds(
    output: Path,
    rounds: Sequence[RoundSummary],
    *,
    stopped: str | None,
    final_round: int,
    seconds: Mapping[str, float] | None = None,
) -> None:
    """``stopped`` is ``None`` while the rounds are still going, and
    ``seconds`` is filled in once the evaluation is done."""

    _write_json(
        output / "rounds.json",
        {
            "rounds": [dataclasses.asdict(summary) for summary in rounds],
            "stopped": stopped,
            "final_round": final_round,
            "seconds": None if seconds is None else dict(seconds),
        },
    )


def _as_dict(value: Any) -> Any:
    as_dict = getattr(value, "as_dict", None)
    if callable(as_dict):
        return as_dict()
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return dataclasses.asdict(value)
    return value


def _line(
    outcome: Outcome,
    *,
    arm: Arm,
    agent: str,
    split: str,
    round_index: int | None,
    plan: Plan,
    seed: int,
    split_seed: int,
) -> dict[str, Any]:
    measures = outcome.measures
    return {
        "method": arm.method,
        "critic": arm.critic,
        "alpha": arm.alpha,
        "seed": seed,
        "split_seed": split_seed,
        "agent": agent,
        "round": round_index,
        "split": split,
        "problem": outcome.problem,
        "trajectory": outcome.trajectory,
        "status": outcome.status,
        "solved": measures.success,
        "T": measures.steps,
        "proof_size": measures.proof_size,
        "horizon": plan.horizon,
        "seconds": outcome.seconds,
    }


def _claim(output: Path) -> None:
    """Refuse an output directory that already holds a run."""

    output.mkdir(parents=True, exist_ok=True)
    existing = [name for name in ARTIFACTS if (output / name).exists()]
    if existing:
        raise FileExistsError(
            f"{output} already holds a run ({', '.join(existing)}); "
            "choose a fresh output directory"
        )


def _write_json(path: Path, payload: Mapping[str, Any]) -> None:
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    tmp.replace(path)


def _write_lines(path: Path, lines: Sequence[Mapping[str, Any]]) -> None:
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    with tmp.open("w", encoding="utf-8") as file:
        for line in lines:
            file.write(json.dumps(line, sort_keys=True))
            file.write("\n")
    tmp.replace(path)


def _append_lines(path: Path, lines: Iterable[Mapping[str, Any]]) -> None:
    with path.open("a", encoding="utf-8") as file:
        for line in lines:
            file.write(json.dumps(line, sort_keys=True))
            file.write("\n")


__all__ = [
    "ARTIFACTS",
    "AggregationAgent",
    "Arm",
    "ArmReport",
    "BASE_AGENT",
    "EpisodeLog",
    "FrozenAgent",
    "Outcome",
    "Plan",
    "RoundSummary",
    "Split",
    "RandomChooser",
    "evaluate",
    "make_split",
    "random_base",
    "relabelling",
    "run_arm",
]
