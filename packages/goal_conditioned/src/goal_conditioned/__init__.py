"""Goal-conditioned learning over connections.

The task is part of the state, so a policy over states is already
conditioned on the task it pursues, and a search that failed on its task
may still have succeeded on another. ``extraction`` turns a closed
sub-tableau of any state into a task of its own together with a closed
tableau for it; ``critic`` relabels the searches an agent makes with the
tasks they reached, and hands the replayed proofs of those tasks to the
learning element alongside the proofs of the tasks it was given;
``schemes`` relabels the runs themselves, with their own actions or with
corrections back towards the reached proof. ``experiment`` and ``cli`` run
proof aggregation with any of these critics, and ``report`` turns the runs
into the thesis's tables and figures.
"""

from __future__ import annotations

from goal_conditioned.critic import HindsightCritic, RelabellingCounts, SubTableaux
from goal_conditioned.extraction import (
    ExtractedTask,
    StartMode,
    closed_subtableau_roots,
    extract_task,
    is_self_contained,
)
from goal_conditioned.schemes import RunRelabellingCritic, SchemeCounts

__all__ = [
    "ExtractedTask",
    "HindsightCritic",
    "RelabellingCounts",
    "RunRelabellingCritic",
    "SchemeCounts",
    "StartMode",
    "SubTableaux",
    "closed_subtableau_roots",
    "extract_task",
    "is_self_contained",
]
