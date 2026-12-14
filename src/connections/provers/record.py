"""What a search leaves behind: a summary, and the steps if asked for.

A search is fixed by its key (the task, the search relation and its
settings, the policy and the seed), so a search without a network can be run
again exactly; the steps are recorded only when they are wanted (spec item
11). The summary is enough for every measure of Chapter 3 at any budget up
to the one run.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from connections.relations.proof.inferences import Step

Verdict = Literal["proved", "exhausted", "budget", "time"]


@dataclass(slots=True)
class Search:
    """The summary of one search, with its steps when they were recorded.

    ``verdict``: proved, exhausted (no step left: the search relation's
    search stopped), budget (the step budget ran out), or time (the
    wall-clock guard). ``steps`` counts every step, ``inferences`` and
    ``undos`` its two kinds; ``proof_inferences`` the inferences of the
    closed tableau. The time is split into computing the enabled steps, the
    policy and making the step. ``max_tableau`` and ``mean_enabled``
    describe the states met: the most inferences in the tableau, and the
    mean number of enabled steps.
    """

    verdict: Verdict
    seed: int
    steps: int = 0
    inferences: int = 0
    undos: int = 0
    proof_inferences: int | None = None
    seconds: float = 0.0
    seconds_enabled: float = 0.0
    seconds_policy: float = 0.0
    seconds_step: float = 0.0
    max_tableau: int = 0
    mean_enabled: float = 0.0
    trace: list[Step] | None = field(default=None)


__all__ = ["Search", "Verdict"]
