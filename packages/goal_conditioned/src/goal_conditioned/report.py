"""Chapter 6 tables and figures, computed from run directories.

A run directory is what one ``goal_conditioned.cli`` invocation writes
(see ``goal_conditioned.experiment``). This module reads the files that
carry measures -- ``config.json``, ``split.json``, ``training.jsonl``,
``rounds.json``, ``relabelling.json`` and ``evaluation.jsonl`` -- and turns
them into the LaTeX table bodies and the pgfplots data files of the
chapter's evaluation. A manifest says which run fills which cell.

The measures are those of Chapter 3, taken per commanded task. A run at
budget H stops at T = min(H, first t with s_t : omega); a solved task has
search cost T, proof size |s_T|, directness J_D = |s_T| / T and regret
W = T - |s_T|. Comparisons between agents are made on the tasks all of
them solve. The budget curve is read off the stopping times of one set of
runs at H: a task counts as solved under H' <= H when its run closed after
T <= H' steps. The whole corpus and the holdout are separate cells, and
reached tasks are never measured; they appear only in the yield counts of
relabelling.

A file a run does not have makes its cells missing ("--") and is listed in
``notes.txt``; it never stops the report.

Usage::

    python -m goal_conditioned.report manifest.toml --out results/gc
"""

from __future__ import annotations

import argparse
import glob
import json
import math
import re
import statistics
import sys
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, TypeVar

from imitation.experiment import AttemptMeasures, aggregate

# Names in the run files and in the manifest.

BASE_AGENT = "pi_leancop"
TRAIN = "train"
HOLDOUT = "holdout"
WHOLE = "whole"

CORPORA = ("M2k", "MPTP", "TPTP")
SURFACES = ("markov", "dfs", "id")
SURFACE_NAMES = {"all-actions": "markov", "dfs": "dfs", "id": "id", "markov": "markov"}
SCHEMES = ("PA", "PPO", "GC", "corrective", "own-action")
CRITIC_SCHEMES = {
    "proof": "PA",
    "hindsight": "GC",
    "corrective": "corrective",
    "own-action": "own-action",
}
DEFAULT = "default"

# The settings an ablation varies, with their defaults; a run's variant is
# the list of those it changes, e.g. "alpha=0.25" or "context=used".
FACTOR_DEFAULTS: tuple[tuple[str, str, object], ...] = (
    ("alpha", "alpha", 0.5),
    ("context", "context", "matrix"),
    ("subtableaux", "subtableaux", "all"),
    ("min_applications", "min-applications", 2),
    ("start", "start", "positive"),
)
# The option profile every Chapter 6 run is expected to use.
PROFILE = {"cut": True, "scut": False, "comp": 7}

AGENT_LABELS = {
    "leancop": r"\(\pi_{\text{leanCoP}}\)",
    "markov": r"\(\pi_{\mathrm{markov}}\)",
    "dfs": r"\(\pi_{\mathrm{dfs}}\)",
    "id": r"\(\pi_{\mathrm{id}}\)",
}
SCHEME_LABELS = {
    "PA": "PA",
    "PPO": "PPO",
    "GC": "proof relabelling",
    "corrective": "corrective relabelling",
    "own-action": "own-action relabelling",
}

# Ablation rows: (factor label, setting label, variant of the GC dfs run).
# ``None`` as the variant is the alpha = 0 row: the PA dfs run.
ABLATION_ROWS: tuple[tuple[str, str, str | None], ...] = (
    (r"mix \(\alpha\)", r"\(0\) (PA)", None),
    ("", r"\(0.25\)", "alpha=0.25"),
    ("", r"\(0.5\) (default)", DEFAULT),
    ("", r"\(0.75\)", "alpha=0.75"),
    ("context", "whole matrix (default)", DEFAULT),
    ("", "used clauses", "context=used"),
    ("sub-tableaux", "all self-contained (default)", DEFAULT),
    ("", "outermost only", "subtableaux=outermost"),
    ("", "with units for outside sources", "subtableaux=with-units"),
    ("minimum size", "2 (default)", DEFAULT),
    ("", "4", "min-applications=4"),
    ("start mode", "positive, reversed (default)", DEFAULT),
    ("", "conjecture, no reversal", "start=conjecture"),
)

MISSING = "--"

# Reading run directories.


@dataclass(frozen=True, slots=True)
class Attempt:
    """One episode of an agent on a commanded task, as the harness recorded it.

    ``problem`` is the task's key (see ``problem_key``). ``round_index`` is
    the round of a training episode, or the final agent's round in an
    evaluation; ``horizon`` is the run's budget H when the record has it.
    """

    agent: str
    split: str
    problem: str
    solved: bool
    steps: int
    proof_size: int | None
    status: str | None = None
    round_index: int | None = None
    horizon: int | None = None
    seconds: float | None = None

    @property
    def measures(self) -> AttemptMeasures:
        """The attempt's measures, as ``imitation.experiment`` defines them."""

        if not self.solved:
            return AttemptMeasures(
                success=False,
                steps=self.steps,
                elapsed_seconds=self.seconds,
                proof_size=None,
                directness=None,
                waste=None,
            )
        if self.proof_size is None or self.proof_size > self.steps:
            raise ValueError(
                f"{self.problem}: a solved attempt needs |s_T| <= T, "
                f"got |s_T| = {self.proof_size}, T = {self.steps}"
            )
        return AttemptMeasures(
            success=True,
            steps=self.steps,
            elapsed_seconds=self.seconds,
            proof_size=self.proof_size,
            directness=self.proof_size / self.steps if self.steps else None,
            waste=self.steps - self.proof_size,
        )


@dataclass(frozen=True, slots=True)
class Split:
    seed: int | None
    train: frozenset[str]
    holdout: frozenset[str]


@dataclass(frozen=True, slots=True)
class Counts:
    """One round's relabelling tally (``goal_conditioned.critic``).

    ``closed_sized`` and ``self_contained_sized``, when the critic records
    them, restrict the first two counts to sub-tableaux of at least
    ``min_applications`` rule applications; one-step sub-tableaux dominate
    the unrestricted counts.
    """

    closed_seen: int
    self_contained: int
    reached_new: int
    replay_failures: int
    examples_commanded: int
    examples_reached: int
    closed_sized: int | None = None
    self_contained_sized: int | None = None


@dataclass(frozen=True, slots=True)
class Relabelling:
    """``relabelling.json``: counts by the index of the policy that collected,
    and the commanded task each reached task was first reached from."""

    counts: Mapping[int, Counts]
    reached_sources: Mapping[str, str]


@dataclass(frozen=True, slots=True)
class Round:
    """One line of ``rounds.json``: a pass over the training split and the
    retraining after it. ``commanded`` and ``reached`` count the unique
    choicepoints of each group the retraining used."""

    round_index: int
    policy_round: int
    episodes: int
    solved: int
    seconds: float
    episode_seconds: float
    trained: bool
    train_seconds: float | None
    commanded: int | None
    reached: int | None


@dataclass(frozen=True, slots=True)
class Run:
    """What a run directory holds; ``None`` where a file is missing."""

    path: Path
    config: Mapping[str, Any] | None
    split: Split | None
    training: tuple[Attempt, ...] | None
    rounds: tuple[Round, ...] | None
    relabelling: Relabelling | None
    evaluation: tuple[Attempt, ...] | None
    stopped: str | None = None
    total_seconds: float | None = None
    notes: tuple[str, ...] = ()

    @property
    def halted(self) -> bool:
        """Whether a round changed nothing, so that later rounds would repeat it."""

        return self.stopped == "halted"

    @property
    def settings(self) -> Mapping[str, Any]:
        return {} if self.config is None else dict(self.config.get("settings", {}))

    @property
    def final_agent(self) -> str | None:
        """The name of the learned agent in the records, e.g. ``pi_dfs``."""

        if self.config is not None:
            agent = self.config.get("arm", {}).get("agent")
            if agent is not None:
                return str(agent)
        names = {a.agent for a in self.evaluation or ()} - {BASE_AGENT}
        return names.pop() if len(names) == 1 else None


def problem_key(path: str) -> str:
    """A task's identity across runs: the problem file's name.

    Runs may name the same file by different paths (relative, absolute), so
    the key is the base name; a run in which two problems share one is
    refused. A reached-task suffix (``#reached:...``) is dropped.
    """

    return Path(path.split("#", 1)[0]).name


def read_run(path: str | Path) -> Run:
    """Read a run directory; a missing or unreadable file is noted, not fatal."""

    root = Path(path)
    if not root.is_dir():
        return Run(root, None, None, None, None, None, None, notes=(f"{root}: no such run",))
    notes: list[str] = []
    config = _optional(root / "config.json", _parse_json, notes)
    split = _optional(root / "split.json", _parse_split, notes)
    training = _optional(root / "training.jsonl", _parse_attempts, notes)
    rounds = _optional(root / "rounds.json", _parse_rounds, notes)
    proof_critic = config is not None and config.get("arm", {}).get("critic") == "proof"
    relabelling = _optional(
        root / "relabelling.json", _parse_relabelling, [] if proof_critic else notes
    )
    evaluation = _optional(root / "evaluation.jsonl", _parse_attempts, notes)
    return Run(
        path=root,
        config=config,
        split=split,
        training=training,
        rounds=None if rounds is None else rounds[0],
        relabelling=relabelling,
        evaluation=evaluation,
        stopped=None if rounds is None else rounds[1],
        total_seconds=None if rounds is None else rounds[2],
        notes=tuple(notes),
    )


T = TypeVar("T")


def _optional(path: Path, parse: Callable[[Path], T], notes: list[str]) -> T | None:
    if not path.exists():
        notes.append(f"{path}: missing")
        return None
    try:
        return parse(path)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        notes.append(f"{path}: unreadable ({type(error).__name__}: {error})")
        return None


def _parse_json(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("expected a JSON object")
    return payload


def _parse_split(path: Path) -> Split:
    payload = _parse_json(path)
    train = [str(p) for p in payload["train"]]
    holdout = [str(p) for p in payload["holdout"]]
    _check_unique_keys(train + holdout, path)
    seed = payload.get("seed")
    return Split(
        seed=None if seed is None else int(seed),
        train=frozenset(problem_key(p) for p in train),
        holdout=frozenset(problem_key(p) for p in holdout),
    )


def _parse_rounds(path: Path) -> tuple[tuple[Round, ...], str | None, float | None]:
    """The rounds, why the run stopped and its wall time (``None`` while it runs)."""

    payload = _parse_json(path)
    rounds = tuple(
        Round(
            round_index=int(entry["round"]),
            policy_round=int(entry["policy_round"]),
            episodes=int(entry["episodes"]),
            solved=int(entry["solved"]),
            seconds=float(entry["seconds"]),
            episode_seconds=float(entry["episode_seconds"]),
            trained=bool(entry["trained"]),
            train_seconds=_maybe(float, entry.get("train_seconds")),
            commanded=_maybe(int, entry.get("commanded")),
            reached=_maybe(int, entry.get("reached")),
        )
        for entry in payload["rounds"]
    )
    total = (payload.get("seconds") or {}).get("total")
    return rounds, _maybe(str, payload.get("stopped")), _maybe(float, total)


def _parse_relabelling(path: Path) -> Relabelling:
    payload = _parse_json(path)
    counts = {}
    for key, entry in dict(payload["counts"]).items():
        if key == "none":
            continue
        counts[int(key)] = Counts(
            closed_seen=int(entry["closed_seen"]),
            self_contained=int(entry["self_contained"]),
            reached_new=int(entry["reached_new"]),
            replay_failures=int(entry["replay_failures"]),
            examples_commanded=int(entry["examples_commanded"]),
            examples_reached=int(entry["examples_reached"]),
            closed_sized=_maybe(int, entry.get("closed_sized")),
            self_contained_sized=_maybe(int, entry.get("self_contained_sized")),
        )
    sources = {
        str(key): problem_key(str(value))
        for key, value in dict(payload.get("reached_sources", {})).items()
    }
    return Relabelling(counts=counts, reached_sources=sources)


def _parse_attempts(path: Path) -> tuple[Attempt, ...]:
    attempts: list[Attempt] = []
    paths: set[str] = set()
    with path.open("r", encoding="utf-8") as file:
        for line in file:
            if not line.strip():
                continue
            row = json.loads(line)
            paths.add(str(row["problem"]))
            attempts.append(
                Attempt(
                    agent=str(row["agent"]),
                    split=str(row["split"]),
                    problem=problem_key(str(row["problem"])),
                    solved=bool(row["solved"]),
                    steps=int(row["T"]),
                    proof_size=_maybe(int, row.get("proof_size")),
                    status=_maybe(str, row.get("status")),
                    round_index=_maybe(int, row.get("round")),
                    horizon=_maybe(int, row.get("horizon")),
                    seconds=_maybe(float, row.get("seconds")),
                )
            )
    _check_unique_keys(sorted(paths), path)
    return tuple(attempts)


def _maybe(cast: Callable[[Any], T], value: Any) -> T | None:
    return None if value is None else cast(value)


def _check_unique_keys(paths: Sequence[str], source: Path) -> None:
    seen: dict[str, str] = {}
    for path in paths:
        key = problem_key(path)
        if key in seen and seen[key] != path:
            raise ValueError(
                f"{source}: {seen[key]} and {path} share the key {key!r}; "
                "the report identifies tasks by file name"
            )
        seen[key] = path


def identity(run: Run) -> dict[str, str]:
    """Corpus, scheme, surface and variant, as the run's config records them."""

    found: dict[str, str] = {}
    settings = run.settings
    problems = str(settings.get("problems", "")).lower()
    for corpus in CORPORA:
        if corpus.lower() in problems:
            found["corpus"] = corpus
    critic = settings.get("critic")
    if critic in CRITIC_SCHEMES:
        found["scheme"] = CRITIC_SCHEMES[str(critic)]
    surface = settings.get("surface")
    if surface == "all-actions" or surface in ("dfs", "id"):
        found["surface"] = SURFACE_NAMES[str(surface)]
    if settings:
        changed = []
        for key, name, default in FACTOR_DEFAULTS:
            if found.get("scheme") == "PA" and key != "start":
                continue
            value = settings.get(key, default)
            if value != default:
                shown = f"{value:g}" if isinstance(value, float) else str(value)
                changed.append(f"{name}={shown}")
        found["variant"] = ",".join(changed) or DEFAULT
    return found


# Measures over the attempts of one agent.

Outcomes = Mapping[str, Attempt]


def outcomes(
    run: Run, agent: str | None, splits: Sequence[str]
) -> dict[str, Attempt] | None:
    """The agent's evaluation attempt per task on the given splits.

    ``None`` when the run has no evaluation or none of this agent on these
    splits, which makes the cell missing rather than zero. The agents are
    deterministic and run once per task; a second attempt on a task is an
    error, since the measures below would silently pick one.
    """

    if run.evaluation is None or agent is None:
        return None
    found: dict[str, Attempt] = {}
    for attempt in run.evaluation:
        if attempt.agent != agent or attempt.split not in splits:
            continue
        if attempt.problem in found:
            raise ValueError(
                f"{run.path}: two evaluation attempts of {agent} on {attempt.problem}"
            )
        found[attempt.problem] = attempt
    return found or None


def solved(attempts: Outcomes) -> frozenset[str]:
    return frozenset(task for task, attempt in attempts.items() if attempt.solved)


def common_solved(*agents: Outcomes) -> frozenset[str]:
    """The tasks every agent solves: where task-level measures are compared."""

    if not agents:
        return frozenset()
    common = solved(agents[0])
    for attempts in agents[1:]:
        common &= solved(attempts)
    return common


@dataclass(frozen=True, slots=True)
class TaskLevel:
    """Means over a set of solved tasks of T, |s_T|, J_D and W."""

    tasks: int
    steps: float | None
    proof_size: float | None
    directness: float | None
    waste: float | None


def task_level(attempts: Outcomes, tasks: Iterable[str]) -> TaskLevel:
    """The task-level measures of one agent, averaged over ``tasks``.

    Every task must be one the agent solved: pass the common solved set.
    J_D is the mean of the per-task ratios, not the ratio of the means.
    """

    chosen = sorted(tasks)
    measures = [attempts[task].measures for task in chosen]
    for task, measure in zip(chosen, measures):
        if not measure.success:
            raise ValueError(f"{task} is not solved; compare on the common solved set")
    corpus = aggregate(measures)
    wastes = [m.waste for m in measures if m.waste is not None]
    return TaskLevel(
        tasks=len(chosen),
        steps=corpus.j_t,
        proof_size=corpus.j_l,
        directness=corpus.j_d,
        waste=sum(wastes) / len(wastes) if wastes else None,
    )


def directness_values(attempts: Outcomes, tasks: Iterable[str]) -> tuple[float, ...]:
    """J_D of each task in ``tasks``, sorted: the points of its distribution."""

    values = (attempts[task].measures.directness for task in tasks)
    return tuple(sorted(value for value in values if value is not None))


def budget_points(attempts: Outcomes, horizon: int) -> tuple[int, ...]:
    """The budgets where J_S(H') changes, with 1 and H: every T of a success.

    Also checks that the records fit the budget: T <= H for every attempt,
    and the attempt's own horizon, when recorded, is H.
    """

    for attempt in attempts.values():
        if attempt.horizon is not None and attempt.horizon != horizon:
            raise ValueError(
                f"{attempt.problem}: recorded at H = {attempt.horizon}, not {horizon}"
            )
        if attempt.steps > horizon:
            raise ValueError(
                f"{attempt.problem}: T = {attempt.steps} exceeds the budget H = {horizon}"
            )
    return tuple(sorted({1, horizon} | {a.steps for a in attempts.values() if a.solved}))


def budget_curve(
    attempts: Outcomes, budgets: Sequence[int], horizon: int
) -> tuple[float, ...]:
    """J_S(pi; Omega; H') at each budget, from the stopping times of one run set.

    A task counts under H' when its run closed after T <= H' steps: the
    agents' choices do not depend on the budget, so the run at H' is a
    prefix of the run at H. (``goal_conditioned.experiment`` records a
    closure at exactly H as a success with T = H, as Chapter 3 defines T;
    ``imitation.experiment.success_curve`` follows the library's rollout,
    which cuts it off, and is not used here.) A budget above H is refused,
    since the runs say nothing about it.
    """

    budget_points(attempts, horizon)
    for budget in budgets:
        if budget > horizon:
            raise ValueError(
                f"budget {budget} exceeds the run budget {horizon}: "
                "the runs carry no information beyond it"
            )
    if not attempts:
        return tuple(0.0 for _ in budgets)
    times = [a.steps for a in attempts.values() if a.solved]
    return tuple(
        sum(1 for steps in times if steps <= budget) / len(attempts) for budget in budgets
    )


# Relabelling yield and the rounds of a run.


def policy_index(name: str) -> int | None:
    """The index k of ``pi_k``; 0 for the base chooser that acts first."""

    if name == "base":
        return 0
    match = re.fullmatch(r"pi_(\d+)", name)
    return None if match is None else int(match.group(1))


def solved_by_policy(run: Run) -> dict[int, frozenset[str]] | None:
    """The training tasks each acting policy solved in its pass, by index."""

    if run.training is None:
        return None
    passes: dict[int, tuple[int, set[str]]] = {}
    for attempt in run.training:
        index = policy_index(attempt.agent)
        if index is None or attempt.round_index is None:
            continue
        latest, found = passes.get(index, (-1, set()))
        if attempt.round_index > latest:
            latest, found = attempt.round_index, set()
        if attempt.round_index == latest and attempt.solved:
            found.add(attempt.problem)
        passes[index] = (latest, found)
    return {index: frozenset(found) for index, (_, found) in sorted(passes.items())}


@dataclass(frozen=True, slots=True)
class Yield:
    """What relabelling produced over the rounds of one run.

    ``reached`` counts distinct reached tasks. ``from_unsolved`` counts
    those first reached from a commanded task that no training pass of the
    run solved; ``unsolved_sources`` counts those commanded tasks. Both are
    ``None`` without ``training.jsonl``. ``examples_commanded`` and
    ``examples_reached`` are the unique choicepoints of each group in the
    last retraining, the data the final agent was trained on (``None``
    without ``rounds.json``); ``added_commanded`` and ``added_reached`` are
    the critic's tallies of examples added, repeats across rounds included.
    ``sized_share`` is the self-contained share among sub-tableaux of at
    least ``min_applications`` applications, when the critic counts them.
    """

    rounds: int
    closed_seen: int
    self_contained: int
    reached: int
    from_unsolved: int | None
    unsolved_sources: int | None
    replay_failures: int
    examples_commanded: int | None
    examples_reached: int | None
    added_commanded: int = 0
    added_reached: int = 0
    sized_share: float | None = None

    @property
    def self_contained_share(self) -> float | None:
        return self.self_contained / self.closed_seen if self.closed_seen else None


def relabelling_yield(run: Run) -> Yield | None:
    """Sum the per-round counts of a run and check its sources against its passes."""

    if run.relabelling is None:
        return None
    counts = list(run.relabelling.counts.values())
    sources = run.relabelling.reached_sources
    from_unsolved = None
    unsolved_sources = None
    by_policy = solved_by_policy(run)
    if by_policy is not None:
        ever = frozenset().union(*by_policy.values())
        unsolved = [source for source in sources.values() if source not in ever]
        from_unsolved = len(unsolved)
        unsolved_sources = len(set(unsolved))
    trained = [r for r in run.rounds or () if r.trained]
    last = trained[-1] if trained else None
    sized = [(c.closed_sized, c.self_contained_sized) for c in counts]
    sized_share = None
    if sized and all(a is not None and b is not None for a, b in sized):
        closed = sum(a or 0 for a, _ in sized)
        sized_share = sum(b or 0 for _, b in sized) / closed if closed else None
    return Yield(
        rounds=len(run.rounds) if run.rounds is not None else len(counts),
        closed_seen=sum(c.closed_seen for c in counts),
        self_contained=sum(c.self_contained for c in counts),
        reached=len(sources) if sources else sum(c.reached_new for c in counts),
        from_unsolved=from_unsolved,
        unsolved_sources=unsolved_sources,
        replay_failures=sum(c.replay_failures for c in counts),
        examples_commanded=None if last is None else last.commanded,
        examples_reached=None if last is None else last.reached,
        added_commanded=sum(c.examples_commanded for c in counts),
        added_reached=sum(c.examples_reached for c in counts),
        sized_share=sized_share,
    )


@dataclass(frozen=True, slots=True)
class RoundPoint:
    """pi_k on the training split, and the reached tasks that trained it.

    ``solved`` counts the training tasks pi_k solves (from its pass, or
    from the final evaluation for the final agent); ``ever_solved`` those
    solved by any of pi_0..pi_k. ``reached`` counts reached tasks
    extracted from the runs of pi_{k-1}, which pi_k was trained on.
    pi_0 is the base chooser.
    """

    index: int
    solved: int | None
    ever_solved: int | None
    reached: int | None


def rounds_series(run: Run, *, rounds: int | None = None) -> tuple[RoundPoint, ...] | None:
    """pi_0 up to the final agent; a halted run is carried on to pi_rounds.

    A run halts when a round changed nothing, and deterministic agents
    would repeat that round: the later agents equal the final one and add
    no reached tasks, so carrying the last point on is exact.
    """

    by_policy = solved_by_policy(run)
    if by_policy is None:
        return None
    sets = dict(by_policy)
    final = outcomes(run, run.final_agent, (TRAIN,))
    if final is not None:
        index = next(iter(final.values())).round_index
        if index is not None and index not in sets:
            sets[index] = solved(final)
    counts = {} if run.relabelling is None else run.relabelling.counts
    points = []
    ever: frozenset[str] = frozenset()
    for index in sorted(sets):
        ever |= sets[index]
        tally = counts.get(index - 1)
        points.append(
            RoundPoint(
                index=index,
                solved=len(sets[index]),
                ever_solved=len(ever),
                reached=None if tally is None else tally.reached_new,
            )
        )
    if run.halted and rounds is not None and points:
        last = points[-1]
        reached = None if run.relabelling is None else 0
        points += [
            replace(last, index=index, reached=reached)
            for index in range(last.index + 1, rounds + 1)
        ]
    return tuple(points)


# Transfer.


@dataclass(frozen=True, slots=True)
class TransferPoint:
    """J_S and J_D of the corpus agent and of the single-task agent on one task.

    J_S is the share of the task's attempts that succeed (0 or 1 for one
    deterministic attempt); J_D the mean directness over the successful
    ones, ``None`` when there are none.
    """

    problem: str
    success_corpus: float
    success_task: float
    directness_corpus: float | None
    directness_task: float | None
    base_solved: bool | None

    @property
    def delta_success(self) -> float:
        return self.success_corpus - self.success_task

    @property
    def delta_directness(self) -> float | None:
        if self.directness_corpus is None or self.directness_task is None:
            return None
        return self.directness_corpus - self.directness_task


def transfer(
    corpus: Mapping[str, Sequence[Attempt]],
    per_task: Mapping[str, Sequence[Attempt]],
    base: Mapping[str, bool] | None = None,
) -> tuple[TransferPoint, ...]:
    """Delta_J(omega) = J(pi_Omega, omega) - J(pi_omega, omega) per task.

    Only tasks with attempts on both sides count. ``base`` says, per task,
    whether the seed agent solved it, which splits the effect into
    interference (solved) and pure transfer (not solved).
    """

    points = []
    for task in sorted(set(corpus) & set(per_task)):
        left = aggregate(a.measures for a in corpus[task])
        right = aggregate(a.measures for a in per_task[task])
        points.append(
            TransferPoint(
                problem=task,
                success_corpus=left.j_s,
                success_task=right.j_s,
                directness_corpus=left.j_d,
                directness_task=right.j_d,
                base_solved=None if base is None else base.get(task),
            )
        )
    return tuple(points)


def histogram(
    values: Iterable[float], *, low: float = -1.0, high: float = 1.0, width: float = 0.1
) -> tuple[tuple[float, int], ...]:
    """Counts in bins of ``width`` centred on low, low + width, ..., high.

    Centring the bins on the grid puts the values -1, 0 and 1 of a
    deterministic Delta_{J_S} each in a bin of its own.
    """

    bins = round((high - low) / width) + 1
    counts = [0] * bins
    for value in values:
        if not low - width / 2 <= value < high + width / 2:
            raise ValueError(f"{value} is outside [{low}, {high}]")
        counts[math.floor((value - low) / width + 0.5)] += 1
    return tuple((round(low + i * width, 10), counts[i]) for i in range(bins))


@dataclass(frozen=True, slots=True)
class Summary:
    """A distribution of Delta_J over tasks, summarised as Chapter 3 asks."""

    tasks: int
    mean: float | None
    median: float | None
    lower_quartile: float | None
    upper_quartile: float | None
    better: float | None
    worse: float | None


def summarise(values: Sequence[float]) -> Summary:
    if not values:
        return Summary(0, None, None, None, None, None, None)
    quartiles = (
        statistics.quantiles(values, n=4, method="inclusive")
        if len(values) > 1
        else [values[0]] * 3
    )
    return Summary(
        tasks=len(values),
        mean=statistics.fmean(values),
        median=statistics.median(values),
        lower_quartile=quartiles[0],
        upper_quartile=quartiles[2],
        better=sum(1 for v in values if v > 0) / len(values),
        worse=sum(1 for v in values if v < 0) / len(values),
    )


# Checks: the holdout stays out of training, comparisons share a split.


_PROBLEM_PATH = re.compile(r'"problem_path":\s*"([^"]*)"')


def holdout_leaks(run: Run) -> frozenset[str]:
    """Holdout tasks found in training: a pass, a reached source, an example."""

    if run.split is None or not run.split.holdout:
        return frozenset()
    touched = {attempt.problem for attempt in run.training or ()}
    if run.relabelling is not None:
        touched.update(run.relabelling.reached_sources.values())
    examples = run.path / "examples.jsonl"
    if examples.exists():
        with examples.open("r", encoding="utf-8") as file:
            for line in file:
                match = _PROBLEM_PATH.search(line)
                if match is not None:
                    touched.add(problem_key(match.group(1)))
    return frozenset(touched & run.split.holdout)


def same_split(runs: Iterable[Run]) -> bool:
    """Whether the runs were trained and held out on the same tasks."""

    splits = {
        (run.split.train, run.split.holdout) for run in runs if run.split is not None
    }
    return len(splits) <= 1


# The manifest: which run fills which cell.


@dataclass(frozen=True, slots=True)
class RunSpec:
    """A run and its cell identity; fields left ``None`` come from its config."""

    dir: Path
    corpus: str | None = None
    scheme: str | None = None
    surface: str | None = None
    variant: str | None = None


@dataclass(frozen=True, slots=True)
class TransferSpec:
    """pi_Omega's run and the glob of per-task pi_omega runs."""

    corpus: str
    scheme: str
    surface: str
    corpus_run: Path
    per_task: str


@dataclass(frozen=True, slots=True)
class Manifest:
    runs: tuple[RunSpec, ...]
    leancop: Mapping[str, Path] = field(default_factory=dict)
    transfer: tuple[TransferSpec, ...] = ()
    horizon: int = 1000
    whole: tuple[str, ...] = (TRAIN, HOLDOUT)
    rounds: int = 5
    surface: str = "dfs"


def load_manifest(path: str | Path) -> Manifest:
    """Read a TOML or JSON manifest; relative paths are against its folder."""

    source = Path(path)
    text = source.read_text(encoding="utf-8")
    if source.suffix == ".toml":
        if sys.version_info < (3, 11):
            raise SystemExit("TOML manifests need Python 3.11; use JSON")
        import tomllib

        payload = tomllib.loads(text)
    else:
        payload = json.loads(text)
    base = source.parent

    def resolve(value: object) -> Path:
        candidate = Path(str(value)).expanduser()
        return candidate if candidate.is_absolute() else base / candidate

    def surface(value: object) -> str | None:
        if value is None:
            return None
        if str(value) not in SURFACE_NAMES:
            raise ValueError(f"{source}: unknown surface {value!r}")
        return SURFACE_NAMES[str(value)]

    runs = []
    for entry in payload.get("runs", []):
        if not isinstance(entry, dict):
            entry = {"dir": entry}
        scheme = entry.get("scheme")
        if scheme is not None and scheme not in SCHEMES:
            raise ValueError(f"{source}: unknown scheme {scheme!r}")
        runs.append(
            RunSpec(
                dir=resolve(entry["dir"]),
                corpus=_maybe(str, entry.get("corpus")),
                scheme=_maybe(str, scheme),
                surface=surface(entry.get("surface")),
                variant=_maybe(str, entry.get("variant")),
            )
        )
    transfers = tuple(
        TransferSpec(
            corpus=str(entry.get("corpus", "M2k")),
            scheme=str(entry["scheme"]),
            surface=surface(entry["surface"]) or "",
            corpus_run=resolve(entry["corpus_run"]),
            per_task=str(resolve(entry["per_task"])),
        )
        for entry in payload.get("transfer", [])
    )
    return Manifest(
        runs=tuple(runs),
        leancop={
            str(corpus): resolve(value)
            for corpus, value in dict(payload.get("leancop", {})).items()
        },
        transfer=transfers,
        horizon=int(payload.get("horizon", 1000)),
        whole=tuple(str(s) for s in payload.get("whole", (TRAIN, HOLDOUT))),
        rounds=int(payload.get("rounds", 5)),
        surface=surface(payload.get("surface", "dfs")) or "dfs",
    )


# Building the outputs.

Key = tuple[str, str, str, str]


@dataclass(slots=True)
class Report:
    """The runs of a manifest, read once, and the notes the build collects."""

    manifest: Manifest
    runs: dict[Key, Run] = field(default_factory=dict)
    cache: dict[Path, Run] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    @classmethod
    def load(cls, manifest: Manifest) -> Report:
        report = cls(manifest)
        for spec in manifest.runs:
            run = report.read(spec.dir)
            key = report.identify(spec, run)
            if key is None:
                continue
            if key in report.runs:
                report.notes.append(f"{spec.dir}: a second run for {key}; ignored")
                continue
            report.runs[key] = run
        return report

    def identify(self, spec: RunSpec, run: Run) -> Key | None:
        """The run's cell, from the manifest and checked against its config."""

        recorded = identity(run)
        chosen = {}
        for name in ("corpus", "scheme", "surface", "variant"):
            given = getattr(spec, name)
            found = recorded.get(name)
            if given is not None and found is not None and given != found:
                self.notes.append(
                    f"{spec.dir}: manifest says {name} {given!r}, config says {found!r}"
                )
            chosen[name] = given if given is not None else found
        if chosen["variant"] is None:
            chosen["variant"] = DEFAULT
        unknown = [name for name, value in chosen.items() if value is None]
        if unknown:
            self.notes.append(f"{spec.dir}: no {', '.join(unknown)}; run not used")
            return None
        settings = run.settings
        for option, expected in PROFILE.items():
            if option in settings and settings[option] != expected:
                self.notes.append(
                    f"{spec.dir}: {option} = {settings[option]!r}, "
                    f"not the chapter's {expected!r}"
                )
        if "horizon" in settings and settings["horizon"] != self.manifest.horizon:
            self.notes.append(
                f"{spec.dir}: horizon {settings['horizon']}, "
                f"manifest {self.manifest.horizon}"
            )
        rounds = settings.get("max_rounds")
        if rounds is not None and rounds != self.manifest.rounds:
            self.notes.append(
                f"{spec.dir}: {rounds} rounds, manifest {self.manifest.rounds}"
            )
        return (chosen["corpus"], chosen["scheme"], chosen["surface"], chosen["variant"])

    def read(self, path: Path) -> Run:
        if path not in self.cache:
            run = read_run(path)
            self.cache[path] = run
            self.notes.extend(run.notes)
            leaks = holdout_leaks(run)
            if leaks:
                self.notes.append(
                    f"{path}: holdout tasks reached training: {sorted(leaks)[:5]}"
                )
        return self.cache[path]

    def run(
        self, corpus: str, scheme: str, surface: str, variant: str = DEFAULT
    ) -> Run | None:
        return self.runs.get((corpus, scheme, surface, variant))

    def final(
        self, corpus: str, scheme: str, surface: str, split: str, variant: str = DEFAULT
    ) -> dict[str, Attempt] | None:
        run = self.run(corpus, scheme, surface, variant)
        if run is None:
            return None
        return self.outcomes(run, run.final_agent, split)

    def leancop(self, split: str, corpus: str) -> dict[str, Attempt] | None:
        """pi_leanCoP on the corpus: the manifest's choice of run, else the
        first run of the corpus that evaluated it under the default start
        mode. Those runs evaluate it under the same options, so they should
        agree; when they do not (a wall-clock guard on a loaded machine), it
        is noted."""

        path = self.manifest.leancop.get(corpus)
        if path is not None:
            return self.outcomes(self.read(path), BASE_AGENT, split)
        found = [
            attempts
            for (run_corpus, _, _, variant), run in self.runs.items()
            if run_corpus == corpus
            and "start=" not in variant
            and (attempts := self.outcomes(run, BASE_AGENT, split)) is not None
        ]
        if not found:
            return None
        if len({solved(attempts) for attempts in found}) > 1:
            self.notes.append(
                f"{corpus}: pi_leanCoP solves different {split} tasks in different runs"
            )
        return found[0]

    def outcomes(
        self, run: Run, agent: str | None, split: str
    ) -> dict[str, Attempt] | None:
        """``outcomes`` on a split or the whole corpus; a malformed run is noted."""

        try:
            return outcomes(run, agent, self.splits(split))
        except ValueError as error:
            self.notes.append(str(error))
            return None

    def splits(self, split: str) -> tuple[str, ...]:
        return self.manifest.whole if split == WHOLE else (split,)

    def check_split(self, label: str, runs: Iterable[Run | None]) -> None:
        present = [run for run in runs if run is not None]
        if not same_split(present):
            self.notes.append(
                f"{label}: runs differ in their train/holdout split: "
                + ", ".join(str(run.path) for run in present)
            )


def _count(value: int | None) -> str:
    if value is None:
        return MISSING
    return f"{value:,}".replace(",", "{,}") if value >= 10_000 else str(value)


def _number(value: float | None, digits: int) -> str:
    return MISSING if value is None else f"{value:.{digits}f}"


def _solved_count(attempts: Outcomes | None) -> int | None:
    return None if attempts is None else len(solved(attempts))


def _row(cells: Sequence[str], comment: str = "") -> str:
    line = " & ".join(cells) + r" \\"
    return f"{line} % {comment}" if comment else line


def relabelling_rows(report: Report) -> list[str]:
    """tab:gc-relabelling: GC with pi_dfs (the manifest's surface), per corpus."""

    rows = []
    for corpus in CORPORA:
        run = report.run(corpus, "GC", report.manifest.surface)
        found = None if run is None else relabelling_yield(run)
        if run is None or found is None:
            rows.append(_row([corpus] + [MISSING] * 7))
            continue
        if found.rounds != report.manifest.rounds and not run.halted:
            report.notes.append(f"relabelling {corpus}: the run has {found.rounds} rounds")
        cells = [
            corpus,
            _count(found.closed_seen),
            _number(found.self_contained_share, 2),
            _count(found.reached),
            _count(found.from_unsolved),
            _count(found.replay_failures),
            _count(found.examples_commanded),
            _count(found.examples_reached),
        ]
        sources = "n/a" if found.unsolved_sources is None else found.unsolved_sources
        sized = "n/a" if found.sized_share is None else f"{found.sized_share:.2f}"
        comment = (
            f"{found.rounds} rounds; never-solved commanded tasks yielding a reached "
            f"task: {sources}; self-contained share at min size: {sized}; examples "
            f"added: {found.added_commanded} commanded, {found.added_reached} reached"
        )
        rows.append(_row(cells, comment))
    return rows


def task_level_rows(
    report: Report, corpora: Sequence[str] = ("M2k", "MPTP")
) -> list[str]:
    """tab:gc-task-level: PA and GC on the tasks both solve, whole corpus."""

    rows = []
    for corpus in corpora:
        for index, surface in enumerate(SURFACES):
            pa = report.final(corpus, "PA", surface, WHOLE)
            gc = report.final(corpus, "GC", surface, WHOLE)
            report.check_split(
                f"task level {corpus} {surface}",
                (report.run(corpus, "PA", surface), report.run(corpus, "GC", surface)),
            )
            label = corpus if index == 0 else ""
            if pa is None or gc is None:
                rows.append(_row([label, AGENT_LABELS[surface]] + [MISSING] * 8))
                continue
            common = common_solved(pa, gc)
            left, right = task_level(pa, common), task_level(gc, common)
            cells = [label, AGENT_LABELS[surface]]
            for a, b, digits in (
                (left.steps, right.steps, 1),
                (left.proof_size, right.proof_size, 1),
                (left.directness, right.directness, 2),
                (left.waste, right.waste, 1),
            ):
                cells += [_number(a, digits), _number(b, digits)]
            rows.append(_row(cells, f"common solved set: {len(common)} tasks"))
    return rows


def corpus_level_rows(report: Report) -> list[str]:
    """tab:gc-corpus-level: tasks solved by the final agents, whole and holdout."""

    rows = []
    for corpus in CORPORA:
        whole = _solved_count(report.leancop(WHOLE, corpus))
        held = _solved_count(report.leancop(HOLDOUT, corpus))
        rows.append(
            _row(
                [
                    corpus,
                    AGENT_LABELS["leancop"],
                    rf"\multicolumn{{2}}{{c}}{{{_count(whole)}}}",
                    rf"\multicolumn{{2}}{{c}}{{{_count(held)}}}",
                ]
            )
        )
        for surface in SURFACES:
            report.check_split(
                f"corpus level {corpus} {surface}",
                (report.run(corpus, "PA", surface), report.run(corpus, "GC", surface)),
            )
            cells = ["", AGENT_LABELS[surface]]
            for split in (WHOLE, HOLDOUT):
                for scheme in ("PA", "GC"):
                    found = report.final(corpus, scheme, surface, split)
                    cells.append(_count(_solved_count(found)))
            rows.append(_row(cells))
    return rows


def scheme_rows(report: Report, corpus: str = "M2k") -> list[str]:
    """tab:gc-scheme-comparison: tasks solved per scheme, and W of pi_markov.

    The W column is on the tasks every scheme with a pi_markov run solves,
    so adding a scheme's run can move the others' W.
    """

    markov = {
        scheme: report.final(corpus, scheme, "markov", WHOLE) for scheme in SCHEMES
    }
    present = {scheme: found for scheme, found in markov.items() if found is not None}
    common = common_solved(*present.values()) if present else frozenset()
    report.check_split(
        "scheme comparison",
        (report.run(corpus, s, surface) for s in SCHEMES for surface in ("dfs", "markov")),
    )
    rows = []
    for scheme in SCHEMES:
        cells = [SCHEME_LABELS[scheme]]
        for surface in ("dfs", "markov"):
            for split in (WHOLE, HOLDOUT):
                found = report.final(corpus, scheme, surface, split)
                cells.append(_count(_solved_count(found)))
        attempts = present.get(scheme)
        waste = None if attempts is None else task_level(attempts, common).waste
        cells.append(_number(waste, 1))
        comment = (
            f"W on {len(common)} tasks solved by {', '.join(sorted(present))}"
            if attempts is not None
            else ""
        )
        rows.append(_row(cells, comment))
    return rows


def ablation_rows(report: Report, corpus: str = "M2k") -> list[str]:
    """tab:gc-ablation: GC with pi_dfs (the manifest's surface), one factor at a
    time from the default."""

    report.check_split(
        "ablation",
        [report.run(corpus, "PA", report.manifest.surface)]
        + [
            report.run(corpus, "GC", report.manifest.surface, v)
            for _, _, v in ABLATION_ROWS
            if v
        ],
    )
    rows = []
    for factor, setting, variant in ABLATION_ROWS:
        scheme, chosen = ("PA", DEFAULT) if variant is None else ("GC", variant)
        cells = [factor, setting]
        for split in (WHOLE, HOLDOUT):
            found = report.final(corpus, scheme, report.manifest.surface, split, chosen)
            cells.append(_count(_solved_count(found)))
        rows.append(_row(cells))
    return rows


# Figure data: whitespace-separated columns for pgfplots, nan where missing.


def _dat(columns: Sequence[str], rows: Iterable[Sequence[object]], header: str) -> str:
    lines = [f"# {line}" for line in header.splitlines()]
    lines.append(" ".join(columns))
    lines.extend(" ".join(_cell(value) for value in row) for row in rows)
    return "\n".join(lines) + "\n"


def _cell(value: object) -> str:
    if value is None:
        return "nan"
    if isinstance(value, float):
        return f"{value:.6g}"
    return str(value)


def directness_data(report: Report, corpus: str, surface: str) -> str | None:
    """fig:gc-directness: the distribution of J_D, PA and GC, common solved set.

    Row i holds the i-th smallest J_D of each agent and F = i / n; plot each
    column against F with ``const plot`` for the distribution function.
    """

    pa = report.final(corpus, "PA", surface, WHOLE)
    gc = report.final(corpus, "GC", surface, WHOLE)
    if pa is None or gc is None:
        return None
    common = common_solved(pa, gc)
    left, right = directness_values(pa, common), directness_values(gc, common)
    n = min(len(left), len(right))
    rows: list[Sequence[object]] = [(0.0, 0.0, 0.0)]
    rows += [(left[i], right[i], (i + 1) / n) for i in range(n)]
    rows.append((1.0, 1.0, 1.0))
    header = (
        f"fig:gc-directness, {corpus}, pi_{surface}: J_D per task on the {n} tasks "
        "PA and GC both solve"
    )
    return _dat(("pa", "gc", "F"), rows, header)


def rounds_data(report: Report, corpus: str) -> str | None:
    """fig:gc-rounds: training tasks pi_k solves, and the reached tasks it learnt from."""

    surface = report.manifest.surface
    pa_run = report.run(corpus, "PA", surface)
    gc_run = report.run(corpus, "GC", surface)
    rounds = report.manifest.rounds
    pa = None if pa_run is None else rounds_series(pa_run, rounds=rounds)
    gc = None if gc_run is None else rounds_series(gc_run, rounds=rounds)
    if pa is None and gc is None:
        return None
    leancop = _solved_count(report.leancop(TRAIN, corpus))
    by_index = {
        name: {point.index: point for point in series or ()}
        for name, series in (("pa", pa), ("gc", gc))
    }
    rows = []
    for index in sorted(set(by_index["pa"]) | set(by_index["gc"])):
        a, b = by_index["pa"].get(index), by_index["gc"].get(index)
        rows.append(
            (
                index,
                leancop,
                None if a is None else a.solved,
                None if b is None else b.solved,
                None if b is None else b.reached,
                None if a is None else a.ever_solved,
                None if b is None else b.ever_solved,
            )
        )
    header = (
        f"fig:gc-rounds, {corpus}, pi_{surface}: training tasks solved by pi_k "
        "(pi_0 is the base chooser),\nreached tasks extracted from the runs of "
        "pi_(k-1), which trained pi_k, and tasks solved by any of pi_0..pi_k"
    )
    columns = ("round", "leancop", "pa", "gc", "gc_reached", "pa_ever", "gc_ever")
    return _dat(columns, rows, header)


def budget_data(report: Report, corpus: str) -> str | None:
    """fig:gc-budget: J_S(pi; Omega; H') over the whole corpus, every H' <= H."""

    horizon = report.manifest.horizon
    series: dict[str, Outcomes] = {}
    leancop = report.leancop(WHOLE, corpus)
    if leancop is not None:
        series["leancop"] = leancop
    for surface in SURFACES:
        for scheme in ("PA", "GC"):
            found = report.final(corpus, scheme, surface, WHOLE)
            if found is not None:
                series[f"{scheme.lower()}_{surface}"] = found
    usable = {}
    for name, found in series.items():
        try:
            usable[name] = (found, budget_points(found, horizon))
        except ValueError as error:
            report.notes.append(f"budget {corpus} {name}: {error}")
    if not usable:
        return None
    budgets = sorted(set().union(*(points for _, points in usable.values())))
    curves = {
        name: budget_curve(found, budgets, horizon) for name, (found, _) in usable.items()
    }
    rows = [
        (budget, *(curves[name][i] for name in usable)) for i, budget in enumerate(budgets)
    ]
    sizes = ", ".join(f"{name} {len(found)}" for name, (found, _) in usable.items())
    header = (
        f"fig:gc-budget, {corpus}: J_S at budget H' from one run set at H = {horizon};\n"
        f"plot with const plot (J_S steps up at H' = T). Tasks per series: {sizes}"
    )
    return _dat(("H", *usable), rows, header)


def _grouped(run: Run, agent: str | None, splits: Sequence[str]) -> dict[str, list[Attempt]]:
    found: dict[str, list[Attempt]] = {}
    for attempt in run.evaluation or ():
        if attempt.agent == agent and attempt.split in splits:
            found.setdefault(attempt.problem, []).append(attempt)
    return found


def transfer_points(report: Report, spec: TransferSpec) -> tuple[TransferPoint, ...]:
    """pi_Omega from the corpus run, pi_omega from each per-task run, on train."""

    corpus_run = report.read(spec.corpus_run)
    corpus = _grouped(corpus_run, corpus_run.final_agent, (TRAIN,))
    per_task: dict[str, list[Attempt]] = {}
    base: dict[str, bool] = {}
    for path in sorted(glob.glob(spec.per_task)):
        run = report.read(Path(path))
        for task, attempts in _grouped(run, run.final_agent, (TRAIN,)).items():
            per_task.setdefault(task, []).extend(attempts)
        for task, attempts in _grouped(run, BASE_AGENT, (TRAIN,)).items():
            base[task] = any(a.solved for a in attempts)
    if not per_task:
        report.notes.append(f"transfer {spec.scheme}: no runs match {spec.per_task}")
    return transfer(corpus, per_task, base or None)


def transfer_outputs(report: Report, spec: TransferSpec) -> dict[str, str]:
    """fig:gc-transfer: histograms of Delta_{J_S} and Delta_{J_D}, and per-task rows."""

    points = transfer_points(report, spec)
    if not points:
        return {}
    stem = f"fig-gc-transfer-{spec.corpus.lower()}-{spec.scheme.lower()}-{spec.surface}"
    success = [p.delta_success for p in points]
    directness = [d for d in (p.delta_directness for p in points) if d is not None]
    outputs = {}
    for suffix, values, label in (
        ("js", success, "Delta_{J_S}"),
        ("jd", directness, "Delta_{J_D} (tasks both agents solve)"),
    ):
        header = (
            f"fig:gc-transfer, {spec.corpus}, {spec.scheme}, pi_{spec.surface}: "
            f"{label} over {len(values)} tasks; bins of width 0.1 centred on 'center'"
        )
        rows = [
            (center, count, count / len(values) if values else None)
            for center, count in histogram(values)
        ]
        outputs[f"{stem}-{suffix}.dat"] = _dat(("center", "count", "share"), rows, header)
    table = [("problem", "js_corpus", "js_task", "jd_corpus", "jd_task", "delta_js",
              "delta_jd", "base_solved")]
    table += [
        (
            p.problem,
            p.success_corpus,
            p.success_task,
            p.directness_corpus,
            p.directness_task,
            p.delta_success,
            p.delta_directness,
            p.base_solved,
        )
        for p in points
    ]
    outputs[f"{stem}-tasks.csv"] = _csv(table)
    parts: list[tuple[str, Sequence[TransferPoint]]] = [("all", points)]
    if any(p.base_solved is not None for p in points):
        parts.append(("base solved", [p for p in points if p.base_solved]))
        parts.append(("base unsolved", [p for p in points if p.base_solved is False]))
    summary = [("measure", "part", "tasks", "mean", "median", "q1", "q3", "better",
                "worse")]
    for part, chosen in parts:
        for measure, values in (
            ("delta_js", [p.delta_success for p in chosen]),
            ("delta_jd", [d for d in (p.delta_directness for p in chosen) if d is not None]),
        ):
            s = summarise(values)
            summary.append(
                (measure, part, s.tasks, s.mean, s.median, s.lower_quartile,
                 s.upper_quartile, s.better, s.worse)
            )
    outputs[f"{stem}-summary.csv"] = _csv(summary)
    return outputs


def _csv(rows: Iterable[Sequence[object]]) -> str:
    return "".join(",".join(_cell(value) for value in row) + "\n" for row in rows)


def cost_table(report: Report) -> str:
    """Wall time per run, from ``rounds.json`` and the evaluation records.

    Not a thesis table: the measured cost that recalibrates the run plan.
    """

    rows: list[Sequence[object]] = [
        ("corpus", "scheme", "surface", "variant", "rounds", "stopped", "episodes",
         "solved_last", "episode_s", "train_s", "rounds_s", "evaluation_s", "total_s",
         "dir")
    ]
    for (corpus, scheme, surface, variant), run in sorted(report.runs.items()):
        rounds = run.rounds or ()
        evaluated = [a.seconds for a in run.evaluation or () if a.seconds is not None]
        rows.append(
            (
                corpus,
                scheme,
                surface,
                variant,
                len(rounds),
                run.stopped,
                sum(r.episodes for r in rounds),
                rounds[-1].solved if rounds else None,
                sum(r.episode_seconds for r in rounds),
                sum(r.train_seconds or 0.0 for r in rounds),
                sum(r.seconds for r in rounds),
                sum(evaluated),
                run.total_seconds,
                run.path,
            )
        )
    return _csv(rows)


def build(report: Report) -> dict[str, str]:
    """Every output file of the chapter, by name."""

    def lines(rows: Sequence[str]) -> str:
        return "\n".join(rows) + "\n"

    outputs: dict[str, str] = {
        "tab-gc-relabelling.tex": lines(relabelling_rows(report)),
        "tab-gc-task-level.tex": lines(task_level_rows(report)),
        "tab-gc-task-level-tptp.tex": lines(task_level_rows(report, ("TPTP",))),
        "tab-gc-corpus-level.tex": lines(corpus_level_rows(report)),
        "tab-gc-scheme-comparison.tex": lines(scheme_rows(report)),
        "tab-gc-ablation.tex": lines(ablation_rows(report)),
        "runs.csv": cost_table(report),
    }
    for corpus in CORPORA:
        stem = corpus.lower()
        for surface in SURFACES:
            data = directness_data(report, corpus, surface)
            if data is not None:
                outputs[f"fig-gc-directness-{stem}-{surface}.dat"] = data
        for name, data in (
            (f"fig-gc-rounds-{stem}.dat", rounds_data(report, corpus)),
            (f"fig-gc-budget-{stem}.dat", budget_data(report, corpus)),
        ):
            if data is not None:
                outputs[name] = data
    for spec in report.manifest.transfer:
        outputs.update(transfer_outputs(report, spec))
    return outputs


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m goal_conditioned.report",
        description="Chapter 6 tables and figure data from run directories.",
    )
    parser.add_argument("manifest", type=Path, help="TOML or JSON manifest.")
    parser.add_argument("--out", type=Path, required=True, help="Output directory.")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    report = Report.load(load_manifest(args.manifest))
    outputs = build(report)
    args.out.mkdir(parents=True, exist_ok=True)
    for name, text in sorted(outputs.items()):
        (args.out / name).write_text(text, encoding="utf-8")
    notes = sorted(set(report.notes))
    (args.out / "notes.txt").write_text("".join(f"{n}\n" for n in notes), encoding="utf-8")
    missing = sum(
        line.split("%", 1)[0].count(MISSING)
        for name, text in outputs.items()
        if name.endswith(".tex")
        for line in text.splitlines()
    )
    print(f"wrote {len(outputs)} files to {args.out}; {missing} table cells missing")
    for note in notes:
        print(f"  note: {note}", file=sys.stderr)
    return 0


__all__ = [
    "Attempt",
    "Counts",
    "Manifest",
    "Relabelling",
    "Report",
    "Round",
    "Run",
    "RunSpec",
    "Split",
    "TaskLevel",
    "TransferPoint",
    "TransferSpec",
    "Yield",
    "budget_curve",
    "budget_points",
    "build",
    "common_solved",
    "histogram",
    "identity",
    "load_manifest",
    "main",
    "outcomes",
    "read_run",
    "relabelling_yield",
    "rounds_series",
    "solved",
    "solved_by_policy",
    "summarise",
    "task_level",
    "transfer",
    "transfer_points",
]


if __name__ == "__main__":
    raise SystemExit(main())
