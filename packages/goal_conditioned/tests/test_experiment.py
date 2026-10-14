"""The harness: mixing, the budget boundary, the split, and alpha = 0 as PA."""

from __future__ import annotations

import dataclasses
import json
import types
from dataclasses import dataclass, field
from pathlib import Path

import pytest
import torch

from connections.agent import AgentOptions, OnlineDFSAgent, OnlineIDAgent
from connections.environment.state import State
from connections.interaction.rollout import rollout
from connections.interaction.run import Problem, build_state
from connections.interaction.strategy import MatrixOptions

from imitation.actor_learner import first_action
from imitation.critic import ObservationContext, ProofCloningCritic
from imitation.learning.trainer import SupervisedLearner, TrainingConfig
from imitation.model import GraphModelConfig
from imitation.performance import PerformanceRecipe
from imitation.records import weighted, Example, ReplayFailure, choicepoint_key

from goal_conditioned import cli
from goal_conditioned.experiment import (
    BASE_AGENT,
    Arm,
    Plan,
    Split,
    evaluate,
    make_split,
    random_base,
    run_arm,
)
from goal_conditioned.mixing import MixingCritic, MixingLearner, is_reached, mix

PROBLEMS = {
    "via_p.p": (
        "fof(a0, axiom, p).\n"
        "fof(a1, axiom, p => q).\n"
        "fof(a2, axiom, r => q).\n"
        "fof(goal, conjecture, q).\n"
    ),
    "via_r.p": (
        "fof(a0, axiom, r).\n"
        "fof(a1, axiom, p => q).\n"
        "fof(a2, axiom, r => q).\n"
        "fof(goal, conjecture, q).\n"
    ),
    "via_t.p": (
        "fof(a0, axiom, t).\n"
        "fof(a1, axiom, p => q).\n"
        "fof(a2, axiom, r => q).\n"
        "fof(a3, axiom, t => q).\n"
        "fof(goal, conjecture, q).\n"
    ),
    "transitivity.p": (
        "fof(p_implies_q, axiom, ![X] : (p(X) => q(X))).\n"
        "fof(q_implies_s, axiom, ![X] : (q(X) => s(X))).\n"
        "fof(distractor, axiom, ![X] : (r(X) => s(X))).\n"
        "fof(p_holds, axiom, p(a)).\n"
        "fof(goal, conjecture, s(a)).\n"
    ),
    "socrates.p": (
        "fof(all_men_mortal, axiom, ![X] : (man(X) => mortal(X))).\n"
        "fof(socrates_man, axiom, man(socrates)).\n"
        "fof(goal, conjecture, mortal(socrates)).\n"
    ),
    "not_provable.p": (
        "fof(p_implies_q, axiom, ![X] : (p(X) => q(X))).\n"
        "fof(p_holds, axiom, p(a)).\n"
        "fof(goal, conjecture, q(b)).\n"
    ),
}


def _problem(tmp_path: Path, name: str) -> Problem:
    path = tmp_path / "corpus" / name
    path.parent.mkdir(exist_ok=True)
    path.write_text(PROBLEMS[name], encoding="utf-8")
    return Problem(path)


def _recipe() -> PerformanceRecipe:
    return PerformanceRecipe(agent_class=OnlineDFSAgent, options=AgentOptions())


def _examples(tmp_path: Path, name: str) -> tuple[Example, ...]:
    """The base agent's proof of a problem, replayed into examples."""

    problem = _problem(tmp_path, name)
    critic = ProofCloningCritic(recipe=_recipe())
    state = build_state(problem, matrix_options=MatrixOptions())
    rollout(state, OnlineIDAgent(first_action, AgentOptions()), step_limit=200)
    critic.observe(state, ObservationContext(problem_path=str(problem.path)))
    assert critic.examples and not critic.failures
    return critic.feedback()


def _as_reached(examples, source: str = "src.p") -> tuple[Example, ...]:
    return tuple(
        dataclasses.replace(example, problem_path=f"{source}#reached:{index:016d}")
        for index, example in enumerate(examples)
    )


# Mixing.


def test_each_group_gets_its_share_whatever_its_size(tmp_path):
    commanded = _examples(tmp_path, "via_p.p") + _examples(tmp_path, "transitivity.p")
    reached = _as_reached(_examples(tmp_path, "via_r.p"))
    mixture = mix(commanded + reached, alpha=0.3)

    assert mixture.commanded == len(weighted(commanded))
    assert mixture.reached == len(weighted(reached))
    shares = {True: 0.0, False: 0.0}
    for example, weight in zip(mixture.examples, mixture.weights, strict=True):
        shares[is_reached(example)] += weight
    assert shares[False] == pytest.approx(0.7)
    assert shares[True] == pytest.approx(0.3)
    order = [(choicepoint_key(e), e.chosen_index) for e in mixture.examples]
    assert order == sorted(order)


def test_alpha_zero_or_no_reached_examples_is_proof_aggregations_set(tmp_path):
    # Proof aggregation's training set is the shared learner's, weighted by
    # proof; the mixture equals it up to the scale of the weights, which the
    # trainer removes.
    commanded = _examples(tmp_path, "via_p.p") + _examples(tmp_path, "transitivity.p")
    reached = _as_reached(_examples(tmp_path, "via_r.p"))
    learner = SupervisedLearner()

    def same_up_to_scale(mixture, pairs):
        assert mixture.examples == tuple(example for example, _ in pairs)
        scale = mixture.weights[0] / pairs[0][1]
        assert mixture.weights == pytest.approx([w * scale for _, w in pairs])

    for feedback, alpha in ((commanded + reached, 0.0), (commanded, 0.5)):
        same_up_to_scale(mix(feedback, alpha=alpha), learner.examples(commanded))
    same_up_to_scale(mix(commanded + reached, alpha=1.0), learner.examples(reached))
    same_up_to_scale(mix(reached, alpha=0.5), learner.examples(reached))


def test_duplicates_add_nothing_and_a_shared_pair_adds_its_weights(tmp_path):
    commanded = _examples(tmp_path, "transitivity.p")
    reached = _as_reached(_examples(tmp_path, "via_r.p"))
    shared = _as_reached(commanded[:1], source="other.p")
    twice = mix(commanded + commanded + reached + reached + shared, alpha=0.5)
    once = mix(commanded + reached + shared, alpha=0.5)

    assert twice.examples == once.examples
    assert twice.weights == pytest.approx(once.weights)
    assert sum(once.weights) == pytest.approx(1.0)
    assert len(once.examples) <= once.commanded + once.reached


def test_alpha_outside_the_unit_interval_is_refused():
    with pytest.raises(ValueError):
        mix((), alpha=1.5)
    with pytest.raises(ValueError):
        MixingLearner(alpha=-0.1)


def _learner_config():
    return {
        "model_config": GraphModelConfig(hidden_dim=16, message_rounds=2),
        "training": TrainingConfig(epochs=20, learning_rate=5e-3, seed=3),
    }


def _metrics(directory: Path) -> dict:
    return json.loads((directory / "metrics.json").read_text(encoding="utf-8"))


def _state_dict(directory: Path) -> dict[str, torch.Tensor]:
    return torch.load(directory / "model.pt", weights_only=False)["model_state_dict"]


def _same_weights(left: Path, right: Path) -> bool:
    a, b = _state_dict(left), _state_dict(right)
    return a.keys() == b.keys() and all(torch.equal(a[k], b[k]) for k in a)


def test_alpha_zero_reproduces_proof_aggregations_loss(tmp_path):
    commanded = _examples(tmp_path, "via_p.p") + _examples(tmp_path, "transitivity.p")
    reached = _as_reached(_examples(tmp_path, "via_r.p"))

    torch.manual_seed(_learner_config()["training"].seed)
    SupervisedLearner(**_learner_config()).improve(commanded, output_dir=tmp_path / "pa")
    torch.manual_seed(12345)
    mixing = MixingLearner(**_learner_config(), alpha=0.0)
    mixing.improve(commanded + reached, output_dir=tmp_path / "gc0")

    pa, gc0 = _metrics(tmp_path / "pa"), _metrics(tmp_path / "gc0")
    assert gc0["history"] == pa["history"]
    assert gc0["examples"] == pa["examples"]
    assert _same_weights(tmp_path / "pa", tmp_path / "gc0")
    assert mixing.history[-1].reached == 0

    MixingLearner(**_learner_config(), alpha=0.5).improve(
        commanded + reached, output_dir=tmp_path / "gc5"
    )
    assert _metrics(tmp_path / "gc5")["examples"] > pa["examples"]


def test_the_mixing_critic_hides_the_group_with_zero_weight(tmp_path):
    commanded = _examples(tmp_path, "via_p.p")
    reached = _as_reached(_examples(tmp_path, "via_r.p"))
    inner = PoolCritic(recipe=_recipe(), pool=())
    inner.commanded.examples.extend(commanded)
    inner.reached.extend(reached)

    assert MixingCritic(inner=inner, alpha=0.0).feedback() == commanded
    assert MixingCritic(inner=inner, alpha=1.0).feedback() == reached
    assert MixingCritic(inner=inner, alpha=0.5).feedback() == commanded + reached


# The budget boundary.


def test_a_closure_at_exactly_the_horizon_counts(tmp_path):
    problem = _problem(tmp_path, "socrates.p")
    recipe = _recipe()

    def base(task):
        return recipe.with_chooser(first_action)

    (free,) = evaluate(base, [problem], plan=Plan(horizon=100))
    assert free.measures.success
    closing = free.measures.steps

    (exact,) = evaluate(base, [problem], plan=Plan(horizon=closing))
    assert exact.measures.success and exact.measures.steps == closing
    assert exact.status == "closed"

    (short,) = evaluate(base, [problem], plan=Plan(horizon=closing - 1))
    assert not short.measures.success
    assert short.measures.steps == closing - 1, "T stops at the horizon"
    assert short.status == "steps"


# The harness.


@dataclass
class Counts:
    observations: int = 0

    def as_dict(self) -> dict[str, int]:
        return {"observations": self.observations}


@dataclass
class PoolCritic:
    """Proof cloning, plus a fixed pool of reached examples per new problem.

    Stands in for a relabelling critic: it yields reached examples on every
    task it observes, solved or not, and records which tasks it saw.
    """

    recipe: PerformanceRecipe
    pool: tuple[Example, ...]
    commanded: ProofCloningCritic = field(init=False)
    reached: list[Example] = field(default_factory=list)
    counts: dict[int | None, Counts] = field(default_factory=dict)
    reached_sources: dict[str, str] = field(default_factory=dict)
    observed: set[str] = field(default_factory=set)

    def __post_init__(self) -> None:
        self.commanded = ProofCloningCritic(recipe=self.recipe)

    @property
    def failures(self) -> list[ReplayFailure]:
        return self.commanded.failures

    def observe(self, state: State, context: ObservationContext) -> None:
        self.commanded.observe(state, context)
        counts = self.counts.setdefault(context.round_index, Counts())
        counts.observations += 1
        if context.problem_path in self.observed:
            return
        self.observed.add(context.problem_path)
        for example in _as_reached(self.pool, source=context.problem_path):
            key = example.problem_path.split("#reached:")[1]
            self.reached_sources[key] = context.problem_path
            self.reached.append(example)

    def feedback(self) -> tuple[Example, ...]:
        return self.commanded.feedback() + tuple(self.reached)


def _split(tmp_path: Path) -> Split:
    return Split(
        seed=0,
        holdout_fraction=0.4,
        train=tuple(
            _problem(tmp_path, name)
            for name in ("via_p.p", "transitivity.p", "not_provable.p")
        ),
        holdout=tuple(_problem(tmp_path, name) for name in ("via_r.p", "socrates.p")),
    )


def _run(tmp_path: Path, name: str, critic, *, alpha: float, label: str, **options):
    torch.manual_seed(len(name))  # the learner seeds its own initialisation
    return run_arm(
        recipe=_recipe(),
        critic=critic,
        learner=MixingLearner(**_learner_config(), alpha=alpha),
        split=_split(tmp_path),
        plan=Plan(horizon=50, max_rounds=3),
        arm=Arm(
            method="PA" if label == "proof" else "GC",
            critic=label,
            alpha=alpha,
            agent="pi_dfs",
        ),
        output=tmp_path / name,
        **options,
    )


def _lines(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


_EPISODE_FIELDS = ("agent", "round", "split", "problem", "status", "solved", "T", "proof_size")


def test_a_run_writes_its_artifacts_and_never_touches_the_holdout(tmp_path):
    pool = _as_reached(_examples(tmp_path, "via_t.p"))
    critic = PoolCritic(recipe=_recipe(), pool=pool)
    report = _run(tmp_path, "gc", critic, alpha=0.5, label="pool")
    output = tmp_path / "gc"
    split = _split(tmp_path)

    for name in (
        "config.json",
        "split.json",
        "training.jsonl",
        "rounds.json",
        "relabelling.json",
        "evaluation.jsonl",
        "examples.jsonl",
    ):
        assert (output / name).exists(), name
    assert (output / "round_000" / "model.pt").exists()

    holdout = {str(problem.path) for problem in split.holdout}
    assert not critic.observed & holdout, "no data-collecting episode saw the holdout"
    assert json.loads((output / "split.json").read_text())["holdout"] == [
        str(problem.path) for problem in split.holdout
    ]

    training = _lines(output / "training.jsonl")
    assert {line["problem"] for line in training} == {
        str(problem.path) for problem in split.train
    }
    assert sum(1 for _ in report.rounds) == len({line["round"] for line in training})

    evaluation = _lines(output / "evaluation.jsonl")
    assert len(evaluation) == 2 * (len(split.train) + len(split.holdout))
    assert {line["agent"] for line in evaluation} == {"pi_dfs", BASE_AGENT}
    for line in evaluation:
        assert line["T"] <= 50 and line["horizon"] == 50
        assert (line["proof_size"] is not None) == line["solved"]
        if line["agent"] == BASE_AGENT:
            assert line["round"] is None
        else:
            assert line["round"] == report.final_round >= 1

    relabelling = json.loads((output / "relabelling.json").read_text())
    assert relabelling["counts"]["0"] == {"observations": critic.counts[0].observations}
    assert set(relabelling["reached_sources"].values()) <= {
        str(problem.path) for problem in split.train
    }
    rounds = json.loads((output / "rounds.json").read_text())
    assert rounds["stopped"] in {"max_rounds", "halted"}
    assert rounds["rounds"][0]["reached"] > 0

    with pytest.raises(FileExistsError):
        _run(tmp_path, "gc", PoolCritic(recipe=_recipe(), pool=pool), alpha=0.5, label="pool")


def test_alpha_zero_is_proof_aggregation_run_for_run(tmp_path):
    pool = _as_reached(_examples(tmp_path, "via_t.p"))
    pa = _run(tmp_path, "pa", ProofCloningCritic(recipe=_recipe()), alpha=0.0, label="proof")
    critic = PoolCritic(recipe=_recipe(), pool=pool)
    gc = _run(tmp_path, "gc0", critic, alpha=0.0, label="pool")

    assert critic.reached, "the critic offered reached examples"
    assert pa.final_round >= 1, "proof aggregation trained"
    assert not (tmp_path / "pa" / "relabelling.json").exists()
    assert pa.stopped == gc.stopped and pa.final_round == gc.final_round

    def episodes(name: str, file: str) -> list[tuple]:
        return [
            tuple(line[key] for key in _EPISODE_FIELDS)
            for line in _lines(tmp_path / name / file)
        ]

    for file in ("training.jsonl", "evaluation.jsonl"):
        assert episodes("pa", file) == episodes("gc0", file)
    for round_index in range(pa.final_round):
        checkpoint = f"round_{round_index:03d}"
        assert _metrics(tmp_path / "pa" / checkpoint)["history"] == _metrics(
            tmp_path / "gc0" / checkpoint
        )["history"]
        assert _same_weights(tmp_path / "pa" / checkpoint, tmp_path / "gc0" / checkpoint)


def test_make_split_is_seeded_and_disjoint(tmp_path):
    problems = tuple(_problem(tmp_path, name) for name in PROBLEMS)
    split = make_split(problems, holdout_fraction=0.5, seed=7)
    assert split == make_split(problems, holdout_fraction=0.5, seed=7)
    assert len(split.holdout) == 3
    assert not set(split.train) & set(split.holdout)
    assert set(split.train) | set(split.holdout) == set(problems)


# The critic options.


def test_critic_options_pass_through_only_when_accepted(monkeypatch):
    seen = {}

    class Partial:
        def __init__(self, recipe, *, scheme, context="matrix"):
            seen.update(recipe=recipe, scheme=scheme, context=context)

    monkeypatch.setattr(
        cli.importlib,
        "import_module",
        lambda name: types.SimpleNamespace(RunRelabellingCritic=Partial),
    )
    recipe = _recipe()
    cli.build_critic(
        "corrective", recipe, context="used", min_applications=3, subtableaux="all"
    )
    assert seen == {"recipe": recipe, "scheme": "corrective", "context": "used"}


def test_a_missing_scheme_module_fails_clearly(monkeypatch):
    def missing(name):
        raise ModuleNotFoundError(f"No module named {name!r}")

    monkeypatch.setattr(cli.importlib, "import_module", missing)
    with pytest.raises(SystemExit, match="goal_conditioned.schemes.RunRelabellingCritic"):
        cli.build_critic(
            "own-action",
            _recipe(),
            context="matrix",
            min_applications=2,
            subtableaux="all",
        )
    assert isinstance(
        cli.build_critic(
            "proof", _recipe(), context="matrix", min_applications=2, subtableaux="all"
        ),
        ProofCloningCritic,
    )


# The base chooser, the evaluation switch, the split seed.


def test_a_random_base_is_the_same_in_every_run_with_its_seed(tmp_path):
    def run(name: str, seed: int) -> list[tuple]:
        _run(
            tmp_path,
            name,
            ProofCloningCritic(recipe=_recipe()),
            alpha=0.0,
            label="proof",
            explore=random_base(seed),
            evaluate_final=False,
        )
        assert not (tmp_path / name / "evaluation.jsonl").exists()
        return [
            tuple(line[key] for key in _EPISODE_FIELDS)
            for line in _lines(tmp_path / name / "training.jsonl")
        ]

    first = run("a", 5)
    assert run("b", 5) == first
    assert any(
        run(name, seed) != first for name, seed in (("c", 6), ("d", 7), ("e", 8))
    ), "the seed changes the random base's episodes"


def test_the_cli_seeds_training_and_the_split_apart(tmp_path):
    corpus = tmp_path / "corpus"
    for name in PROBLEMS:
        _problem(tmp_path, name)
    output = tmp_path / "out"
    common = ["--critic", "proof", "--surface", "dfs", "--horizon", "50"]
    common += ["--max-rounds", "1", "--epochs", "5", "--hidden", "16", "--rounds", "2"]
    cli.main(
        [str(corpus), *common, "--holdout", "0.4", "--seed", "1"]
        + ["--split-seed", "7", "--no-evaluation", "-q", "--output", str(output)]
    )

    split = json.loads((output / "split.json").read_text())
    expected = make_split(
        cli.select_problems(corpus, pattern="*.p", limit=None, seed=7),
        holdout_fraction=0.4,
        seed=7,
    )
    assert split == expected.to_json()
    assert not (output / "evaluation.jsonl").exists()
    lines = _lines(output / "training.jsonl")
    assert lines and all(
        line["seed"] == 1 and line["split_seed"] == 7 for line in lines
    )
    config = json.loads((output / "config.json").read_text())
    assert config["arm"]["base"] == "first"
