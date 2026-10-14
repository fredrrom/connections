"""Profiles read leanCoP settings as pycop does, and training is seeded."""

from __future__ import annotations

import torch

from connections.agent import OnlineIDAgent

from conftest import EITHER_VIA_P, collect_examples

from imitation.cli import build_parser
from imitation.learning.trainer import SupervisedLearner, TrainingConfig
from imitation.model import GraphModelConfig, load_action_model
from imitation.performance import PerformanceRecipe
from imitation.profile import profile, profile_from_args, recipe


def test_settings_decode_as_in_pycop_with_lemma_factorization():
    chosen = profile(["cut", "comp(7)"])
    assert chosen.settings == ("cut", "comp(7)")
    assert chosen.options.cut and chosen.options.comp == 7
    assert chosen.options.factorization == "equal", "leanCoP's lemma"
    assert chosen.options.regularity == "leancop"
    assert profile(["[cut,comp(7)]"]) == chosen, "list syntax reads the same"


def test_no_settings_is_leancops_default_not_the_librarys():
    chosen = profile()
    assert not chosen.options.cut and chosen.options.comp is None
    assert chosen.options.factorization == "equal"


def test_conj_marks_the_conjecture_and_starts_from_it():
    chosen = profile(["conj"])
    assert chosen.matrix.mark_conjecture
    assert chosen.options.start == "conjecture"
    assert recipe(OnlineIDAgent, chosen).preprocess.start == "conjecture"


def test_the_command_line_reaches_the_profile():
    args = build_parser().parse_args(
        ["corpus", "--settings", "cut", "comp=7", "--regularity", "path"]
    )
    chosen = profile_from_args(args)
    assert chosen.options.comp == 7 and chosen.options.regularity == "path"


def test_two_updates_on_the_same_feedback_train_the_same_network(tmp_path):
    problem = tmp_path / "via_p.p"
    problem.write_text(EITHER_VIA_P, encoding="utf-8")
    examples = collect_examples(problem, PerformanceRecipe(agent_class=OnlineIDAgent))
    learner = SupervisedLearner(
        model_config=GraphModelConfig(hidden_dim=16, message_rounds=2),
        training=TrainingConfig(epochs=3, seed=7),
    )

    learner.improve(examples, output_dir=tmp_path / "first")
    torch.rand(5)  # whatever else drew from torch's generator in between
    learner.improve(examples, output_dir=tmp_path / "second")

    first = load_action_model(tmp_path / "first").model.state_dict()
    second = load_action_model(tmp_path / "second").model.state_dict()
    assert all(torch.equal(first[name], second[name]) for name in first)
