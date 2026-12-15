"""A search: the loop of a policy on a state, and its replay.

The loop is the same for -||- and for DFS: ask the state for its actions,
let the policy choose one, apply it; stop at a closed tableau, when no
action is left, or when the step budget or the wall-clock guard runs out.
A search is recorded as its labels: the state is deterministic, so the
labels give back every state and its actions (``replay``), and with them
every measure (steps, undos, the proof found, |A(x)|).
"""

from __future__ import annotations

import time
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Literal

from connections.provers.policies import Policy
from connections.tableau import Label, Tableau, Undo

Verdict = Literal["proved", "exhausted", "budget", "time"]


@dataclass(slots=True)
class Search:
    """The labels a search took and how it ended.

    ``verdict``: proved (the tableau is closed), exhausted (no action left),
    budget (the step budget ran out) or time (the wall-clock guard).
    """

    labels: list[Label]
    verdict: Verdict
    seconds: float

    @property
    def steps(self) -> int:
        return len(self.labels)

    @property
    def undos(self) -> int:
        return sum(isinstance(label, Undo) for label in self.labels)


def run(
    x: Tableau, policy: Policy, budget: int, timeout: float | None = None
) -> Search:
    """Search from ``x``, in place, for at most ``budget`` steps."""

    labels: list[Label] = []
    start = time.perf_counter()
    verdict: Verdict = "budget"
    while True:
        if x.closed:
            verdict = "proved"
            break
        if len(labels) >= budget:
            break
        if timeout is not None and time.perf_counter() - start > timeout:
            verdict = "time"
            break
        actions = x.actions()
        if not actions:
            verdict = "exhausted"
            break
        label = policy(x, actions)
        x.apply(label)
        labels.append(label)
    return Search(labels, verdict, time.perf_counter() - start)


def replay(
    x: Tableau, labels: Iterable[Label]
) -> Iterator[tuple[Tableau, list[Label], Label]]:
    """Each state of a recorded search, its actions and the label taken.

    ``x`` is the initial state, changed in place: use each state before
    asking for the next. After the last, ``x`` is the final state.
    """

    for label in labels:
        actions = x.actions()
        if label not in actions:
            raise ValueError(f"{label} is not an action of the state")
        yield x, actions, label
        x.apply(label)


__all__ = ["Search", "Verdict", "replay", "run"]
