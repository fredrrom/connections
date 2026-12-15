"""A configuration of our prover: clausal form, settings, policy and budget.

A configuration says how a problem becomes a matrix (the clausal form), what
the proof relation allows (``ProofSettings``), which search runs on it
(``DfsSettings``, or none for -||-), which policy chooses, and the step
budget H. It is read from a TOML run file or from leanCoP's options, as
leanCoP 2.1 takes them (``[cut,comp(7)]``). leanCoP is a Prolog program; its
options name the settings of our prover that model its search: ``def`` and
``nodef``, ``reo(n)`` and ``conj`` the clausal form, ``conj`` the start
clauses, ``cut`` and ``comp(k)`` the search, always with iterative
deepening, under leanCoP's order of inferences. ``scut`` is not modelled.

A run file::

    budget = 100000
    relation = "dfs"            # or "closure" for -||-
    leancop = "[cut,comp(7)]"   # optional, sets the next three tables

    [clausal_form]
    translation = "default"     # "def", "nodef"
    reorder = 0
    conjecture = false

    [proof]
    start = "positive"          # "conjecture"
    factorization = "identity"  # "unify"
    regularity = "letz"         # "leancop", "none"

    [search]
    iterative_deepening = true
    cut = false
    early_backtracking = false
    completeness_bound = 7

    [policy]
    name = "leancop"            # "uniform", "undo"
    seed = 0
    c = 10
    delta = 0.1
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
import random
import re
import tomllib
from typing import Any, Literal

from connections.dynamics import (
    DfsSettings,
    DfsTableau,
    ProofSettings,
    Tableau,
)
from connections.dynamics.settings import RegularityCheck
from connections.policies import Policy, leancop, undo, uniform
from connections.problem.clausify import matrix_from_file
from connections.problem.matrix import Matrix

Translation = Literal["default", "def", "nodef"]
PolicyName = Literal["leancop", "uniform", "undo"]


@dataclass(frozen=True, slots=True)
class ClausalForm:
    """How a problem becomes a matrix: leanCoP's ``def``, ``nodef``, ``reo``, ``conj``."""

    translation: Translation = "default"
    reorder: int = 0
    conjecture: bool = False

    def matrix(self, problem: Path, source_dirs: Sequence[str | Path] = ()) -> Matrix:
        return matrix_from_file(
            problem,
            translation=self.translation,
            reorder=self.reorder,
            mark_conjecture=self.conjecture,
            source_file_dirs=source_dirs,
        )


@dataclass(frozen=True, slots=True)
class Config:
    """One configuration of the prover."""

    clausal_form: ClausalForm = field(default_factory=ClausalForm)
    proof: ProofSettings = field(default_factory=ProofSettings)
    search: DfsSettings | None = field(
        default_factory=lambda: DfsSettings(iterative_deepening=True)
    )
    policy: PolicyName = "leancop"
    seed: int = 0
    c: int = 10
    delta: float = 0.1
    budget: int = 100_000

    def initial(self, matrix: Matrix) -> Tableau:
        """The initial state on a matrix: the empty tableau, marked for DFS."""

        if self.search is None:
            return Tableau(matrix, self.proof)
        return DfsTableau(matrix, self.proof, self.search)

    def make_policy(self) -> Policy:
        """The policy, with its own random generator seeded by ``seed``."""

        if self.policy == "leancop":
            return leancop
        rng = random.Random(self.seed)
        if self.policy == "uniform":
            return uniform(rng)
        return undo(rng, self.c, self.delta)

    @classmethod
    def from_leancop(
        cls,
        options: str | Sequence[str],
        *,
        regularity: RegularityCheck = "leancop",
        budget: int = 100_000,
    ) -> Config:
        """leanCoP's options as a configuration, under leanCoP's order."""

        tokens = split_options(options) if isinstance(options, str) else list(options)
        translation: Translation = "default"
        reorder = 0
        conjecture = cut = False
        comp: int | None = None
        for token in tokens:
            if token == "nodef":
                translation = "nodef"
            elif token == "def":
                if translation != "nodef":
                    translation = "def"
            elif token == "conj":
                conjecture = True
            elif token == "cut":
                cut = True
            elif match := re.fullmatch(r"reo[(=](\d+)\)?", token):
                reorder = int(match.group(1))
            elif match := re.fullmatch(r"comp[(=](\d+)\)?", token):
                comp = int(match.group(1))
            elif token == "scut":
                raise ValueError("scut is not modelled by our search")
            else:
                raise ValueError(f"unknown leanCoP option: {token!r}")
        return cls(
            clausal_form=ClausalForm(translation, reorder, conjecture),
            proof=ProofSettings(
                start="conjecture" if conjecture else "positive",
                factorization="identity",
                regularity=regularity,
            ),
            search=DfsSettings(
                iterative_deepening=True, cut=cut, completeness_bound=comp
            ),
            budget=budget,
        )

    @classmethod
    def from_toml(cls, path: Path) -> Config:
        """A configuration from a run file (see the module docstring)."""

        data = tomllib.loads(Path(path).read_text(encoding="utf-8"))
        return cls.from_dict(data)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Config:
        config = cls()
        if "leancop" in data:
            config = cls.from_leancop(
                data["leancop"],
                regularity=data.get("proof", {}).get("regularity", "leancop"),
            )
        if "clausal_form" in data:
            config = replace(
                config,
                clausal_form=replace(config.clausal_form, **data["clausal_form"]),
            )
        if "proof" in data:
            config = replace(config, proof=replace(config.proof, **data["proof"]))
        relation = data.get("relation", "dfs")
        if relation == "closure":
            config = replace(config, search=None)
        elif relation != "dfs":
            raise ValueError(f"unknown relation: {relation!r}")
        elif "search" in data:
            search = config.search if config.search is not None else DfsSettings()
            config = replace(config, search=replace(search, **data["search"]))
        policy = dict(data.get("policy", {}))
        if "name" in policy:
            policy["policy"] = policy.pop("name")
        config = replace(config, **policy)
        if "budget" in data:
            config = replace(config, budget=int(data["budget"]))
        return config


def split_options(text: str) -> list[str]:
    """leanCoP's list of options, ``[cut,comp(7)]``; brackets optional."""

    text = text.strip()
    if text.startswith("[") and text.endswith("]"):
        text = text[1:-1]
    tokens: list[str] = []
    depth = 0
    current = ""
    for char in text:
        if char == "," and depth == 0:
            if current.strip():
                tokens.append(current.strip())
            current = ""
            continue
        depth += {"(": 1, ")": -1}.get(char, 0)
        current += char
    if current.strip():
        tokens.append(current.strip())
    return tokens


__all__ = ["ClausalForm", "Config", "split_options"]
