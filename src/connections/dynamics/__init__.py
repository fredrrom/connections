"""The prover's transition systems: -||- on a tableau, DFS on a marked tableau.

A state of a prover is a ``Tableau`` (the base system, -||-) or a
``DfsTableau`` (the same tableau with the marks of depth-first search).
Either offers ``actions()``, the labels A(x) of its steps, and ``apply``,
which makes one in place (D56). ``labels`` names the steps, ``bindings``
holds the substitution of a tableau, ``regularity`` the regularity checks,
and ``settings`` the proof and search settings.
"""

from connections.dynamics.dfs import DfsTableau
from connections.dynamics.labels import (
    ROOT,
    Extension,
    Factorization,
    Inference,
    Label,
    Path,
    Position,
    Reduction,
    Start,
    Undo,
)
from connections.dynamics.regularity import leancop_admits, regular
from connections.dynamics.settings import DfsSettings, ProofSettings
from connections.dynamics.tableau import Tableau

__all__ = [
    "ROOT",
    "DfsSettings",
    "DfsTableau",
    "Extension",
    "Factorization",
    "Inference",
    "Label",
    "Path",
    "Position",
    "ProofSettings",
    "Reduction",
    "Start",
    "Tableau",
    "Undo",
    "leancop_admits",
    "regular",
]
