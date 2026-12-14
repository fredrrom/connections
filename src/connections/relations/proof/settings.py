"""The settings of the proof relation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

StartSet = Literal["positive", "conjecture"]
FactorizationTest = Literal["identity", "unify"]
RegularityCheck = Literal["letz", "leancop", "none"]


@dataclass(frozen=True, slots=True)
class ProofSettings:
    """What the proof relation allows.

    ``start``: the start clauses, leanCoP's positive clauses or the
    conjecture clauses (conj). ``factorization``: pessimistic factorization
    tests the two literals for identity under the substitution, as leanCoP
    does, or unifies them, as Letz and Stenz do. ``regularity``: Letz and
    Stenz's, no branch with the same literal twice; leanCoP's check when a
    goal is acted on, the switch for the parity with leanCoP; or none.
    """

    start: StartSet = "positive"
    factorization: FactorizationTest = "identity"
    regularity: RegularityCheck = "letz"


__all__ = ["FactorizationTest", "ProofSettings", "RegularityCheck", "StartSet"]
