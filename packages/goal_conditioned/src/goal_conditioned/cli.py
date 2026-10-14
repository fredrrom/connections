"""Command line entry point: one arm of the Chapter 6 comparison.

Proof aggregation is ``--critic proof``; goal-conditioned aggregation is
any relabelling critic with its mixing weight ``--alpha``. The two arms of
a comparison are two runs with the same arguments apart from those, so
they share the split, the option profile, the budgets and the rounds.

The options are ``imitation-experiment``'s plus the ones below. Its
``--rounds`` stays the number of message rounds of the graph network; the
aggregation rounds are ``--max-rounds``, each one pass over the training
split followed by the retraining barrier. The rounds, not
``--total-steps``, are the budget here: ``--total-steps`` is an optional
cap, checked between rounds.

``--seed`` seeds training and the random base chooser; ``--split-seed``
(by default the same) selects the problems and the holdout, so runs with
different training seeds can share one holdout.

Use ``--workers 1``. Workers are threads: they buy little for the Python
search, and they slow each episode, so a ``--timeout`` cuts episodes off
earlier and distorts T. A run is reproducible from its arguments with one
worker and the default ``--torch-threads 1``: torch's parallel CPU kernels
sum in an order that varies between runs, and the differences grow
through training.

A closure at exactly T = H counts as solved (``solved`` with ``T == H``),
as in the thesis's T = min(H, first t with s_t : omega). This is one step
more than ``imitation``'s ``success_curve``, which counts T < H'.
"""

from __future__ import annotations

import argparse
import importlib
import inspect
import logging
import sys
from collections.abc import Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import torch

from connections.agent import AgentOptions

from imitation.cli import SURFACES, build_parser as imitation_parser, select_problems
from imitation.critic import Critic, ProofCloningCritic
from imitation.experiment import aggregate
from imitation.learning.trainer import TrainingConfig
from imitation.model import GraphModelConfig
from imitation.performance import PerformanceRecipe
from imitation.representation.preprocess import GraphPreprocessor

from goal_conditioned.experiment import (
    Arm,
    Outcome,
    Plan,
    make_split,
    random_base,
    run_arm,
)
from goal_conditioned.mixing import MixingLearner

logger = logging.getLogger(__name__)

CRITICS = ("proof", "hindsight", "own-action", "corrective")

AGENT_NAMES = {
    "id": "pi_id",
    "dfs": "pi_dfs",
    "all-actions": "pi_markov",
    "markov": "pi_markov_narrow",
}


def build_parser() -> argparse.ArgumentParser:
    parser = imitation_parser()
    parser.prog = "goal-conditioned-experiment"
    parser.description = (
        "Run one arm of proof aggregation (--critic proof) or goal-conditioned "
        "aggregation (a relabelling critic) and evaluate it. Use --workers 1: "
        "more workers slow each episode, so --timeout truncates more of them, "
        "and they make runs harder to reproduce."
    )
    parser.set_defaults(
        output=Path("artifacts") / "goal-conditioned",
        total_steps=None,
        evaluation=True,
    )

    method = parser.add_argument_group("aggregation")
    method.add_argument(
        "--critic",
        choices=CRITICS,
        required=True,
        help="proof: proof aggregation; hindsight: proof relabelling; "
        "own-action, corrective: run relabelling schemes.",
    )
    method.add_argument(
        "--alpha",
        type=float,
        default=0.5,
        help="Weight of reached-task examples; commanded ones get 1 - alpha. "
        "Ignored by the proof critic.",
    )
    method.add_argument(
        "--max-rounds",
        type=int,
        default=5,
        help="Aggregation rounds: passes over the training split, each "
        "followed by retraining.",
    )
    method.add_argument(
        "--context",
        choices=("matrix", "used"),
        default="matrix",
        help="Clauses of a reached task besides its unit: the whole source "
        "matrix, or the clauses the sub-tableau uses.",
    )
    method.add_argument(
        "--min-applications",
        type=int,
        default=2,
        help="Smallest closed sub-tableau, in rule applications, to relabel.",
    )
    method.add_argument(
        "--subtableaux",
        choices=("all", "outermost", "with-units"),
        default="all",
        help="Which closed sub-tableaux to relabel.",
    )
    method.add_argument(
        "--base",
        choices=("first", "random"),
        default="first",
        help="Chooser before any training: the first action (pi_leanCoP's "
        "chooser), or uniform over the shown actions, seeded per episode "
        "from --seed.",
    )
    method.add_argument(
        "--split-seed",
        type=int,
        default=None,
        help="Seed for the problem selection and the holdout; None means --seed.",
    )
    method.add_argument(
        "--no-evaluation",
        dest="evaluation",
        action="store_false",
        default=argparse.SUPPRESS,
        help="Skip the final evaluation; evaluation.jsonl is not written.",
    )
    method.add_argument(
        "--torch-threads",
        type=int,
        default=1,
        help="Intra-op threads for torch. More than one makes training "
        "differ between otherwise identical runs.",
    )

    profile = parser.add_argument_group("option profile")
    profile.add_argument("--cut", action="store_true", help="leanCoP's cut.")
    profile.add_argument("--scut", action="store_true", help="Start-clause cut.")
    profile.add_argument(
        "--comp",
        type=int,
        default=None,
        metavar="N",
        help="Complete mode from depth N.",
    )
    profile.add_argument(
        "--start",
        choices=("positive", "conjecture"),
        default="positive",
        help="Start clauses.",
    )
    return parser


def build_critic(
    name: str,
    recipe: PerformanceRecipe,
    *,
    context: str,
    min_applications: int,
    subtableaux: str,
) -> Critic:
    """The critic for ``--critic``, passed only the options it accepts."""

    if name == "proof":
        return ProofCloningCritic(recipe=recipe)
    required: dict[str, Any] = {}
    if name == "hindsight":
        module, class_name = "goal_conditioned.critic", "HindsightCritic"
    else:
        module, class_name = "goal_conditioned.schemes", "RunRelabellingCritic"
        required["scheme"] = name
    try:
        critic_class = getattr(importlib.import_module(module), class_name)
    except (ImportError, AttributeError) as error:
        raise SystemExit(
            f"--critic {name} needs {module}.{class_name}, which is not "
            f"available: {error}"
        ) from error
    options: dict[str, Any] = {
        "context": context,
        "min_applications": min_applications,
        "subtableaux": subtableaux,
    }
    accepted = inspect.signature(critic_class).parameters
    ignored = sorted(key for key in options if key not in accepted)
    if ignored:
        logger.warning(
            "%s does not accept %s; those options are ignored",
            class_name,
            ", ".join(ignored),
        )
    passed = {key: value for key, value in options.items() if key in accepted}
    return critic_class(recipe, **required, **passed)


def report_outcomes(label: str, outcomes: Iterable[Outcome]) -> None:
    measures = aggregate(outcome.measures for outcome in outcomes)
    j_t = "-" if measures.j_t is None else f"{measures.j_t:8.1f}"
    j_l = "-" if measures.j_l is None else f"{measures.j_l:6.1f}"
    j_d = "-" if measures.j_d is None else f"{measures.j_d:5.2f}"
    print(
        f"  {label:<24} solved {measures.successes:4d}/{measures.attempts:<4d}"
        f"  J_S {measures.j_s:5.3f}  J_T {j_t}  J_L {j_l}  J_D {j_d}"
    )


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    level = (
        logging.DEBUG
        if args.verbose
        else logging.WARNING
        if args.quiet
        else logging.INFO
    )
    logging.basicConfig(
        level=level,
        stream=sys.stderr,
        format="%(asctime)s %(levelname).1s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    if not 0.0 <= args.alpha <= 1.0:
        raise SystemExit("--alpha must be within [0, 1]")
    torch.set_num_threads(args.torch_threads)

    split_seed = args.seed if args.split_seed is None else args.split_seed
    problems = select_problems(
        args.problems, pattern=args.pattern, limit=args.limit, seed=split_seed
    )
    split = make_split(problems, holdout_fraction=args.holdout, seed=split_seed)
    print(f"corpus: {len(split.train)} training problems, {len(split.holdout)} held out")

    options = AgentOptions(
        cut=args.cut, scut=args.scut, comp=args.comp, start=args.start
    )
    recipe = PerformanceRecipe(
        agent_class=SURFACES[args.surface],
        options=options,
        preprocess=GraphPreprocessor(start=args.start),
    )
    critic = build_critic(
        args.critic,
        recipe,
        context=args.context,
        min_applications=args.min_applications,
        subtableaux=args.subtableaux,
    )
    # Proof aggregation trains on commanded examples alone, whatever --alpha says.
    alpha = 0.0 if args.critic == "proof" else args.alpha
    arm = Arm(
        method="PA" if args.critic == "proof" else "GC",
        critic=args.critic,
        alpha=alpha,
        agent=AGENT_NAMES[args.surface],
        base=args.base,
    )
    learner = MixingLearner(
        model_config=GraphModelConfig(
            hidden_dim=args.hidden, message_rounds=args.rounds
        ),
        training=TrainingConfig(
            epochs=args.epochs,
            batch_size=args.batch_size,
            learning_rate=args.lr,
            lr_schedule=args.lr_schedule,
            patience=args.patience,
            target_train_accuracy=args.target_accuracy,
            seed=args.seed,
            device=args.device,
        ),
        device="cpu",
        alpha=alpha,
    )
    plan = Plan(
        horizon=args.horizon,
        max_rounds=args.max_rounds,
        total_steps=args.total_steps,
        episodes_per_problem=args.episodes_per_problem,
        timeout_seconds=args.timeout,
    )
    settings = {
        key: str(value) if isinstance(value, Path) else value
        for key, value in vars(args).items()
    }
    executor = None if args.workers <= 1 else ThreadPoolExecutor(args.workers)
    try:
        report = run_arm(
            recipe=recipe,
            critic=critic,
            learner=learner,
            split=split,
            plan=plan,
            arm=arm,
            output=args.output,
            executor=executor,
            explore=random_base(args.seed) if args.base == "random" else None,
            evaluate_final=args.evaluation,
            settings=settings,
        )
    except FileExistsError as error:
        raise SystemExit(str(error)) from error
    finally:
        if executor is not None:
            executor.shutdown()

    print(f"== training ({arm.method}, critic {arm.critic}, alpha {arm.alpha}) ==")
    for summary, (_, outcomes) in zip(report.rounds, report.training, strict=True):
        report_outcomes(f"round {summary.round} ({summary.policy})", outcomes)
        trained = (
            f"trained on {summary.commanded} commanded + {summary.reached} reached"
            f" in {summary.train_seconds:.1f}s"
            if summary.trained
            else "no retraining"
        )
        print(
            f"    {summary.seconds:.1f}s, {summary.episode_seconds:.1f}s in episodes,"
            f" {trained}"
        )
    print(f"  stopped: {report.stopped}; final agent pi_{report.final_round}")
    if args.evaluation:
        print(f"== evaluation (horizon {args.horizon}) ==")
    for name, split_name, outcomes in report.evaluation:
        if outcomes:
            report_outcomes(f"{name} {split_name}", outcomes)
    print(f"artifacts written to {args.output} ({report.seconds:.1f}s)")
    return 0


__all__ = ["build_critic", "build_parser", "main"]


if __name__ == "__main__":
    raise SystemExit(main())
