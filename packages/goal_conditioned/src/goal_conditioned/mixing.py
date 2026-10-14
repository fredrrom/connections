"""Mixing: commanded and reached feedback, weighted 1 - alpha and alpha.

The objective is still the commanded task distribution, so reached-task
examples enter the loss as a separate group with a fixed share of it. Each
group is normalised by its own size: every commanded example weighs
(1 - alpha) / |C| and every reached one alpha / |R|, where C and R are the
groups after deduplication. A reached example is one whose
``problem_path`` carries ``#reached:``.

Deduplication happens per group, keeping the first example per choicepoint
as the trainer always has, so a choicepoint seen many times still counts
once. A choicepoint in both groups counts as commanded. A group with no
examples, or with zero weight, is dropped, and the other group is trained
on alone and unweighted: with alpha = 0, or with no reached examples, the
training set, its order and the loss are exactly proof aggregation's.

The barrier of the actor-learner counts new choicepoints in the critic's
feedback to decide whether to retrain. ``MixingCritic`` hides the groups
with zero weight from it, so at alpha = 0 the barrier fires exactly when
proof aggregation's would.
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import torch

from connections.environment.state import State

from imitation.critic import Critic, ObservationContext
from imitation.learning.trainer import SupervisedLearner, train
from imitation.model import CheckpointActionModel, GraphNetwork
from imitation.records import Example, ReplayFailure, choicepoint_key, dedupe
from imitation.representation.batch import GraphDataset

REACHED_MARK = "#reached:"


def is_reached(example: Example) -> bool:
    """Whether an example is a decision on a reached task."""

    return REACHED_MARK in example.problem_path


@dataclass(frozen=True, slots=True)
class Mixture:
    """A training set: examples in canonical order and their weights.

    ``weights`` is ``None`` when only one group is trained on, which is
    the unweighted objective.
    """

    examples: tuple[Example, ...]
    weights: tuple[float, ...] | None
    commanded: int
    reached: int


def _check_alpha(alpha: float) -> None:
    if not 0.0 <= alpha <= 1.0:
        raise ValueError(f"alpha must be within [0, 1], got {alpha}")


def usable(feedback: Sequence[Example], *, alpha: float) -> tuple[Example, ...]:
    """The feedback without the group whose weight is zero."""

    _check_alpha(alpha)
    if alpha == 0.0:
        return tuple(example for example in feedback if not is_reached(example))
    if alpha == 1.0:
        return tuple(example for example in feedback if is_reached(example))
    return tuple(feedback)


def mix(feedback: Sequence[Example], *, alpha: float) -> Mixture:
    """Deduplicate each group, weight the groups, order canonically."""

    kept = usable(feedback, alpha=alpha)
    commanded = dedupe(example for example in kept if not is_reached(example))
    commanded_keys = {choicepoint_key(example) for example in commanded}
    reached = tuple(
        example
        for example in dedupe(example for example in kept if is_reached(example))
        if choicepoint_key(example) not in commanded_keys
    )
    if not reached or not commanded:
        alone = commanded or reached
        return Mixture(
            examples=tuple(sorted(alone, key=choicepoint_key)),
            weights=None,
            commanded=len(commanded),
            reached=len(reached),
        )
    weighted = sorted(
        [(example, (1.0 - alpha) / len(commanded)) for example in commanded]
        + [(example, alpha / len(reached)) for example in reached],
        key=lambda pair: choicepoint_key(pair[0]),
    )
    return Mixture(
        examples=tuple(example for example, _ in weighted),
        weights=tuple(weight for _, weight in weighted),
        commanded=len(commanded),
        reached=len(reached),
    )


@dataclass(frozen=True, slots=True)
class MixReport:
    """One barrier update: what was trained on, and how long it took."""

    output_dir: str
    alpha: float
    commanded: int
    reached: int
    weighted: bool
    seconds: float


@dataclass(slots=True)
class MixingLearner(SupervisedLearner):
    """The supervised learner, fitting the mixture instead of all feedback.

    A fresh network per update, as in proof aggregation, initialised from
    the training seed: torch seeds its global generator randomly in every
    process, so without this the initial weights, and with them the run,
    would differ from one process to the next. ``history`` keeps one
    ``MixReport`` per update.
    """

    alpha: float = 0.5
    history: list[MixReport] = field(default_factory=list)

    def __post_init__(self) -> None:
        _check_alpha(self.alpha)

    def improve(
        self, feedback: Sequence[Example], *, output_dir: Path
    ) -> CheckpointActionModel:
        started = time.perf_counter()
        mixture = mix(feedback, alpha=self.alpha)
        torch.manual_seed(self.training.seed)
        network = GraphNetwork(self.model_config)
        train(
            GraphDataset(mixture.examples),
            model=network,
            config=self.training,
            output_dir=output_dir,
            weights=mixture.weights,
        )
        self.history.append(
            MixReport(
                output_dir=str(output_dir),
                alpha=self.alpha,
                commanded=mixture.commanded,
                reached=mixture.reached,
                weighted=mixture.weights is not None,
                seconds=time.perf_counter() - started,
            )
        )
        return CheckpointActionModel(output_dir, device=self.device)


@dataclass(slots=True)
class MixingCritic:
    """A critic whose feedback leaves out the group with zero weight."""

    inner: Critic
    alpha: float

    def __post_init__(self) -> None:
        _check_alpha(self.alpha)

    @property
    def failures(self) -> Sequence[ReplayFailure]:
        return self.inner.failures

    def observe(self, state: State, context: ObservationContext) -> None:
        self.inner.observe(state, context)

    def feedback(self) -> tuple[Example, ...]:
        return usable(self.inner.feedback(), alpha=self.alpha)


__all__ = [
    "REACHED_MARK",
    "MixReport",
    "MixingCritic",
    "MixingLearner",
    "Mixture",
    "is_reached",
    "mix",
    "usable",
]
