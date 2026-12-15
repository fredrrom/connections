"""The tableau and its steps: -||- on a tableau, DFS on a marked tableau.

A state of a prover is a ``Tableau`` (the base system, -||-) or a
``DfsTableau`` (the same tableau with the marks of depth-first search).
Either offers ``actions()``, the labels A(x) of its steps, and ``apply``,
which makes one in place (D56).
"""

from connections.tableau.dfs import DfsTableau
from connections.tableau.labels import (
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
from connections.tableau.regularity import leancop_admits, regular
from connections.tableau.settings import DfsSettings, ProofSettings
from connections.tableau.tableau import Tableau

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
