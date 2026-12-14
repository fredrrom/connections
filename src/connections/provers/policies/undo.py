"""pi_undo: uniform, with undo more likely than an inference on large tableaux.

Below ``c`` inferences in the tableau the choice is uniform. From ``c`` on, an
undo is taken with probability 1/2 + delta, chosen uniformly among the
enabled undos, and otherwise an inference, chosen uniformly (D43). The size
of the tableau then drifts down above c, so on -||- the search returns to
small tableaux infinitely often: almost-sure success, from the policy.
"""

from __future__ import annotations

from connections.provers.policies.base import Observation, Policy
from connections.relations.proof.inferences import Undo


class UndoPolicy(Policy):
    name = "undo"

    def __init__(self, c: int, delta: float = 0.1) -> None:
        super().__init__()
        if not 0 < delta < 0.5:
            raise ValueError("delta must be in (0, 1/2)")
        self.c = c
        self.delta = delta

    def distribution(self, observation: Observation) -> list[float]:
        steps = observation.steps
        undos = [isinstance(step, Undo) for step in steps]
        n_undo = sum(undos)
        n_inference = len(steps) - n_undo
        if (
            len(observation.tableau.inferences) < self.c
            or not n_undo
            or not n_inference
        ):
            return [1.0 / len(steps)] * len(steps)
        p_undo = 0.5 + self.delta
        return [
            p_undo / n_undo if is_undo else (1 - p_undo) / n_inference
            for is_undo in undos
        ]


__all__ = ["UndoPolicy"]
