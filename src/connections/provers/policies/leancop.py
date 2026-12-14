"""pi_leanCoP: the first step offered, which is leanCoP's order."""

from __future__ import annotations

from connections.provers.policies.base import Observation, Policy
from connections.relations.proof.inferences import Step


class LeanCopPolicy(Policy):
    """The first enabled step: the search relations offer leanCoP's order."""

    name = "leancop"

    def distribution(self, observation: Observation) -> list[float]:
        return [1.0] + [0.0] * (len(observation.steps) - 1)

    def __call__(self, observation: Observation) -> Step:
        return observation.steps[0]


__all__ = ["LeanCopPolicy"]
