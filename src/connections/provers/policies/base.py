"""What a policy is: a distribution over the steps a search relation offers.

A policy sees the observation of a state, the tableau and the enabled
steps A(x), and nothing else of mu (D33). Called, it returns a sampled step
of A(x); ``distribution`` gives the probabilities of all of A(x), for bits
and training, and is computed only when asked for. A policy owns its random
generator, seeded per search, so that a search is fixed by its key.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
import random

from connections.relations.proof.inferences import Step
from connections.relations.proof.tableau import Tableau


@dataclass(frozen=True, slots=True)
class Observation:
    """What a policy sees: the tableau and the steps enabled at the state."""

    tableau: Tableau
    steps: list[Step]


class Policy(ABC):
    """A distribution over the enabled steps, with its own generator."""

    name: str = "policy"

    def __init__(self) -> None:
        self.rng = random.Random(0)

    def seed(self, seed: int) -> None:
        """Seed the generator for one search."""

        self.rng = random.Random(seed)

    @abstractmethod
    def distribution(self, observation: Observation) -> list[float]:
        """The probability of each enabled step, in the order offered."""

    def __call__(self, observation: Observation) -> Step:
        """A step sampled from the distribution."""

        weights = self.distribution(observation)
        return self.rng.choices(observation.steps, weights=weights, k=1)[0]


__all__ = ["Observation", "Policy"]
