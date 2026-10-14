"""Option profiles: leanCoP settings for the matrix and the agents.

A profile means what ``pycop --settings`` means. leanCoP's tokens (``cut``,
``scut``, ``comp(N)``, ``conj``, ``def``, ``nodef``, ``reo(N)``) are decoded
by pycop's codec into matrix options and agent options, with factorization
in equality mode, leanCoP's lemma. Regularity is this library's option, not
leanCoP's, and is set beside them. Every experiment command builds its
recipe here, so a learned agent and the leanCoP baseline it is compared with
run the same prover.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from typing import Any, get_args

from connections.agent import Agent, AgentOptions
from connections.environment.rules import RegularityMode
from connections.interaction.strategy import MatrixOptions
from pycop.settings_codec import LeancopSettingsCodec

from imitation.performance import PerformanceRecipe
from imitation.representation.preprocess import GraphPreprocessor


@dataclass(frozen=True, slots=True)
class Profile:
    """Matrix and agent options, and the settings tokens they came from."""

    settings: tuple[str, ...]
    matrix: MatrixOptions
    options: AgentOptions

    def to_json(self) -> dict[str, Any]:
        return {
            "settings": list(self.settings),
            "matrix": asdict(self.matrix),
            "options": asdict(self.options),
        }


def profile(
    settings: Sequence[str] | None = None,
    *,
    regularity: RegularityMode = "leancop",
) -> Profile:
    """The profile of leanCoP settings, as pycop's ``--settings`` reads them."""

    tokens = [
        token
        for group in settings or ()
        for token in LeancopSettingsCodec.split_token_list(group)
    ]
    strategy = LeancopSettingsCodec.from_tokens(tokens)
    options = AgentOptions(**dict(strategy.policy.args), regularity=regularity)
    return Profile(
        settings=tuple(LeancopSettingsCodec.to_tokens(strategy)),
        matrix=strategy.matrix,
        options=options,
    )


def recipe(agent_class: Callable[..., Agent], chosen: Profile) -> PerformanceRecipe:
    """The action surface of ``agent_class`` under a profile."""

    return PerformanceRecipe(
        agent_class=agent_class,
        options=chosen.options,
        preprocess=GraphPreprocessor(start=chosen.options.start),
    )


def add_profile_arguments(parser: argparse.ArgumentParser) -> None:
    group = parser.add_argument_group("option profile")
    group.add_argument(
        "--settings",
        action="append",
        nargs="+",
        default=[],
        metavar="TOKEN",
        help=(
            "leanCoP settings, as for pycop: space-separated tokens or list "
            "syntax, e.g. --settings cut comp=7 or --settings '[cut,comp(7)]'."
            " Factorization is leanCoP's lemma (equality mode)."
        ),
    )
    group.add_argument(
        "--regularity",
        choices=get_args(RegularityMode),
        default="leancop",
        help="How regularity is enforced; leancop is leanCoP's own check.",
    )


def profile_from_args(args: argparse.Namespace) -> Profile:
    groups = [chunk for group in args.settings for chunk in group]
    return profile(groups, regularity=args.regularity)


__all__ = [
    "Profile",
    "add_profile_arguments",
    "profile",
    "profile_from_args",
    "recipe",
]
