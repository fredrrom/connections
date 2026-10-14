"""The imitation objective: variable-arity softmax cross-entropy.

A batch's logits are one flat concatenation of every example's candidate
scores; ``action_counts`` segments it. Per segment the loss is
logsumexp - logit[chosen]: behaviour cloning over a per-state variable-size
action set, and each term a bound on that trajectory's probability under
the policy. Optional per-example weights scale the terms before reduction,
so weights of one give the unweighted loss.
"""

from __future__ import annotations

import torch


def segmented_cross_entropy(
    logits: torch.Tensor,
    action_counts: torch.Tensor,
    chosen_indices: torch.Tensor,
    *,
    reduction: str = "mean",
    weights: torch.Tensor | None = None,
) -> torch.Tensor:
    losses: list[torch.Tensor] = []
    start = 0
    for count, chosen_index in zip(
        action_counts.tolist(),
        chosen_indices.tolist(),
        strict=True,
    ):
        segment = logits[start : start + count]
        losses.append(torch.logsumexp(segment, dim=0) - segment[chosen_index])
        start += count
    stacked = torch.stack(losses)
    if weights is not None:
        if weights.shape != stacked.shape:
            raise ValueError(
                f"weights of shape {tuple(weights.shape)} "
                f"for {stacked.shape[0]} examples"
            )
        stacked = stacked * weights
    if reduction == "mean":
        return stacked.mean()
    if reduction == "sum":
        return stacked.sum()
    raise ValueError(f"unsupported segmented loss reduction: {reduction!r}")


def segmented_hits(
    logits: torch.Tensor,
    action_counts: torch.Tensor,
    chosen_indices: torch.Tensor,
) -> list[bool]:
    """Per example: whether the argmax is the chosen candidate."""

    hits: list[bool] = []
    start = 0
    for count, chosen_index in zip(
        action_counts.tolist(),
        chosen_indices.tolist(),
        strict=True,
    ):
        prediction = int(torch.argmax(logits[start : start + count]))
        hits.append(prediction == chosen_index)
        start += count
    return hits


def segmented_accuracy(
    logits: torch.Tensor,
    action_counts: torch.Tensor,
    chosen_indices: torch.Tensor,
) -> int:
    return sum(segmented_hits(logits, action_counts, chosen_indices))


__all__ = ["segmented_accuracy", "segmented_cross_entropy", "segmented_hits"]
