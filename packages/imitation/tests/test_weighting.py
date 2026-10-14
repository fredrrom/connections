"""Per-example loss weights: uniform weights are the unweighted objective."""

from __future__ import annotations

import pytest
import torch

from connections.agent import OnlineIDAgent

from conftest import EITHER_VIA_P, EITHER_VIA_R, collect_examples

from imitation.learning.objective import segmented_cross_entropy
from imitation.learning.trainer import TrainingConfig, train
from imitation.model import GraphModelConfig, GraphNetwork
from imitation.performance import PerformanceRecipe
from imitation.representation.batch import GraphDataset, collate


def _dataset(tmp_path) -> GraphDataset:
    recipe = PerformanceRecipe(agent_class=OnlineIDAgent)
    examples = []
    for name, text in (("via_p.p", EITHER_VIA_P), ("via_r.p", EITHER_VIA_R)):
        problem = tmp_path / name
        problem.write_text(text, encoding="utf-8")
        examples.extend(collect_examples(problem, recipe))
    return GraphDataset(examples)


def _model() -> GraphNetwork:
    torch.manual_seed(0)
    return GraphNetwork(GraphModelConfig(hidden_dim=16, message_rounds=2))


def _fit(tmp_path, name, dataset, weights):
    model = _model()
    report = train(
        dataset,
        model=model,
        config=TrainingConfig(epochs=5, batch_size=1, learning_rate=1e-2),
        output_dir=tmp_path / name,
        weights=weights,
    )
    return report, model


def test_uniform_weights_reproduce_unweighted_training(tmp_path):
    dataset = _dataset(tmp_path)
    assert len(dataset) >= 2

    plain, plain_model = _fit(tmp_path, "plain", dataset, None)
    for scale in (1.0, 0.5):
        weighted, weighted_model = _fit(
            tmp_path, f"w{scale}", dataset, [scale] * len(dataset)
        )
        assert weighted.history == plain.history
        for key, value in plain_model.state_dict().items():
            assert torch.equal(weighted_model.state_dict()[key], value), key


def test_the_reported_loss_is_the_weighted_mean_of_example_losses(tmp_path):
    dataset = _dataset(tmp_path)
    weights = [float(i + 1) for i in range(len(dataset))]

    model = _model()
    initial = {key: value.clone() for key, value in model.state_dict().items()}
    report = train(
        dataset,
        model=model,
        config=TrainingConfig(epochs=1, learning_rate=0.0),
        output_dir=tmp_path / "out",
        weights=weights,
    )

    probe = _model()
    probe.load_state_dict(initial)
    probe.eval()
    with torch.no_grad():
        losses = []
        for item in dataset.items:
            batch = collate([item])
            losses.append(
                float(
                    segmented_cross_entropy(
                        probe.score_batch(batch),
                        batch.action_counts,
                        batch.chosen_indices,
                    )
                )
            )
    expected = sum(w * loss for w, loss in zip(weights, losses)) / sum(weights)
    assert report.history[0]["loss"] == pytest.approx(expected, rel=1e-5)


def test_a_weighted_segment_loss_scales_each_term():
    logits = torch.tensor([0.0, 1.0, 2.0, 3.0, 4.0])
    counts = torch.tensor([2, 3])
    chosen = torch.tensor([1, 0])
    terms = segmented_cross_entropy(
        logits, counts, chosen, reduction="sum", weights=torch.tensor([1.0, 0.0])
    )
    first = segmented_cross_entropy(logits[:2], counts[:1], chosen[:1])
    assert torch.isclose(terms, first)


def test_weights_must_match_the_dataset(tmp_path):
    dataset = _dataset(tmp_path)
    with pytest.raises(ValueError, match="weights for"):
        train(
            dataset,
            model=_model(),
            output_dir=tmp_path / "out",
            weights=[1.0] * (len(dataset) + 1),
        )
    with pytest.raises(ValueError, match="non-negative"):
        train(
            dataset,
            model=_model(),
            output_dir=tmp_path / "out",
            weights=[-1.0] + [1.0] * (len(dataset) - 1),
        )
