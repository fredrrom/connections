"""pi_unif: every enabled step equally likely."""

from __future__ import annotations

from connections.provers.policies.base import Observation, Policy
from connections.relations.proof.inferences import Step


class UniformPolicy(Policy):
    name = "uniform"

    def distribution(self, observation: Observation) -> list[float]:
        return [1.0 / len(observation.steps)] * len(observation.steps)

    def __call__(self, observation: Observation) -> Step:
        return self.rng.choice(observation.steps)


__all__ = ["UniformPolicy"]
