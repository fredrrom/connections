"""Mixing: commanded and reached feedback, weighted 1 - alpha and alpha.

The objective is still the commanded task distribution, so reached-task
examples enter the loss as a separate group with a fixed share of it. A
reached example is one whose ``problem_path`` carries ``#reached:``.

Within each group the examples are weighted as the proof-aggregation
learner weights all of its feedback (``imitation.records.weighted``): one
example per choicepoint and chosen action, every proof counting once, its
weight split between the trajectories it was collected in. The commanded
group then gets total weight 1 - alpha and the reached group alpha. A pair
in both groups adds its two weights. A group with no examples or with zero
weight is left out, so with alpha = 0, or with no reached examples, the
examples, their order and their weights up to scale are exactly proof
aggregation's, and since the trainer rescales weights to mean one, so is
the loss.

The barrier of the actor-learner counts new choicepoints in the critic's
feedback to decide whether to retrain. ``MixingCritic`` hides the groups
with zero weight from it, so at alpha = 0 the barrier fires exactly when
proof aggregation's would.
"""

from __future__ import annotations

import math
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from connections.environment.state import State

from imitation.critic import Critic, ObservationContext
from imitation.learning.trainer import SupervisedLearner
from imitation.model import CheckpointActionModel
from imitation.records import Example, ReplayFailure, choicepoint_key, weighted

REACHED_MARK = "#reached:"


def is_reached(example: Example) -> bool:
    """Whether an example is a decision on a reached task."""

    return REACHED_MARK in example.problem_path


@dataclass(frozen=True, slots=True)
class Mixture:
    """A training set: examples in canonical order and their weights.

    ``commanded`` and ``reached`` count the choicepoint-action pairs of
    each group before they are merged.
    """

    examples: tuple[Example, ...]
    weights: tuple[float, ...]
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
    """Weight each group by proof, give the groups their shares, order canonically."""

    kept = usable(feedback, alpha=alpha)
    commanded = weighted(example for example in kept if not is_reached(example))
    reached = weighted(example for example in kept if is_reached(example))
    totals: dict[tuple[object, ...], tuple[Example, float]] = {}
    for pairs, share in ((commanded, 1.0 - alpha), (reached, alpha)):
        if not pairs or share == 0.0:
            continue
        mass = math.fsum(weight for _, weight in pairs)
        for example, weight in pairs:
            key = (*choicepoint_key(example), example.chosen_index)
            first, total = totals.get(key, (example, 0.0))
            totals[key] = (first, total + share * weight / mass)
    ordered = sorted(
        totals.values(),
        key=lambda pair: (choicepoint_key(pair[0]), pair[0].chosen_index),
    )
    return Mixture(
        examples=tuple(example for example, _ in ordered),
        weights=tuple(weight for _, weight in ordered),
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
    """The proof-aggregation learner, fitting the mixture instead of all feedback.

    Everything but the training set is the parent's: a fresh network per
    update, initialised from the training seed. ``history`` keeps one
    ``MixReport`` per update.
    """

    alpha: float = 0.5
    history: list[MixReport] = field(default_factory=list)

    def __post_init__(self) -> None:
        _check_alpha(self.alpha)

    def examples(
        self, feedback: Sequence[Example]
    ) -> tuple[tuple[Example, float], ...]:
        mixture = mix(feedback, alpha=self.alpha)
        return tuple(zip(mixture.examples, mixture.weights, strict=True))

    def improve(
        self, feedback: Sequence[Example], *, output_dir: Path
    ) -> CheckpointActionModel:
        started = time.perf_counter()
        mixture = mix(feedback, alpha=self.alpha)
        # Explicit, since zero-argument super() does not work in a slotted
        # dataclass.
        model = SupervisedLearner.improve(self, feedback, output_dir=output_dir)
        self.history.append(
            MixReport(
                output_dir=str(output_dir),
                alpha=self.alpha,
                commanded=mixture.commanded,
                reached=mixture.reached,
                weighted=mixture.commanded > 0 and mixture.reached > 0
                and 0.0 < self.alpha < 1.0,
                seconds=time.perf_counter() - started,
            )
        )
        return model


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
