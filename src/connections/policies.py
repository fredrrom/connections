"""The policies of Chapter 3: pi_leanCoP, pi_unif and pi_undo.

A policy is a callable from a state and the actions offered there to one of
them (D45). A stochastic policy owns its random generator, so a search is
fixed by the policy's seed.
"""

from __future__ import annotations

import random
from collections.abc import Callable

from connections.dynamics import Label, Tableau, Undo

Policy = Callable[[Tableau, list[Label]], Label]


def leancop(x: Tableau, actions: list[Label]) -> Label:
    """pi_leanCoP: the first action, which is leanCoP's order."""

    return actions[0]


def uniform(rng: random.Random) -> Policy:
    """pi_unif: every action equally likely."""

    def policy(x: Tableau, actions: list[Label]) -> Label:
        return rng.choice(actions)

    return policy


def undo_weights(x: Tableau, actions: list[Label], c: int, delta: float) -> list[float]:
    """pi_undo's probabilities: uniform below ``c`` inferences; from ``c`` on,
    an undo with probability 1/2 + delta, uniform among the undos, and
    otherwise an inference, uniform among the inferences (D43). The size of
    the tableau then drifts down above c, so on -||- the search returns to
    small tableaux infinitely often."""

    undos = [isinstance(action, Undo) for action in actions]
    n_undo = sum(undos)
    n_inference = len(actions) - n_undo
    if len(x.inferences) < c or not n_undo or not n_inference:
        return [1.0 / len(actions)] * len(actions)
    p_undo = 0.5 + delta
    return [
        p_undo / n_undo if is_undo else (1 - p_undo) / n_inference for is_undo in undos
    ]


def undo(rng: random.Random, c: int, delta: float = 0.1) -> Policy:
    """pi_undo, sampled with ``rng``."""

    if not 0 < delta < 0.5:
        raise ValueError("delta must be in (0, 1/2)")

    def policy(x: Tableau, actions: list[Label]) -> Label:
        weights = undo_weights(x, actions, c, delta)
        return rng.choices(actions, weights=weights, k=1)[0]

    return policy


__all__ = ["Policy", "leancop", "undo", "undo_weights", "uniform"]
