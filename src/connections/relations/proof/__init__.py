"""The proof relation: the tableau and the symmetric closure -||- on it."""

from connections.relations.proof.inferences import (
    ROOT,
    Extension,
    Factorization,
    Inference,
    Path,
    Position,
    Reduction,
    Start,
    Step,
    Undo,
)
from connections.relations.proof.regularity import leancop_admits, regular
from connections.relations.proof.relation import SymmetricClosure
from connections.relations.proof.settings import ProofSettings
from connections.relations.proof.tableau import Tableau

__all__ = [
    "ROOT",
    "Extension",
    "Factorization",
    "Inference",
    "Path",
    "Position",
    "ProofSettings",
    "Reduction",
    "Start",
    "Step",
    "SymmetricClosure",
    "Tableau",
    "Undo",
    "leancop_admits",
    "regular",
]
