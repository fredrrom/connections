"""The symmetric closure of the connection calculus, the bottom layer.

``SymmetricClosure`` is -||- on tableaux: its steps are the inferences the
proof relation allows on a tableau and the undos of the inferences some
derivation of the tableau ends with (D37). Every search relation is built
on it as a restriction of its steps.

This is the reference implementation, the simplest correct one (D55): an
inference unifies its equation into the substitution and is checked
against regularity on the whole tableau; an undo removes the inference and
rebuilds the substitution from the equations that remain; whether an
inference can be undone is checked directly, by removing it and asking
whether what remains is a tableau the inference can be made on. Every step
costs time polynomial in the size of the tableau.

The inferences come in leanCoP's order, so that the parity with leanCoP
holds: open goals leftmost first, and for each goal factorizations
(nearest level first, nearest node first), reductions (nearest ancestor
first), extensions (in the order of the matrix); the undos after them.
"""

from __future__ import annotations

from connections.problem.matrix import Matrix
from connections.relations.proof.inferences import (
    ROOT,
    Extension,
    Factorization,
    Inference,
    Path,
    Reduction,
    Start,
    Step,
    Undo,
)
from connections.relations.proof.regularity import (
    RegularityIndex,
    leancop_admits,
    regular_after,
    regularity_index,
)
from connections.relations.proof.settings import ProofSettings
from connections.relations.proof.tableau import Tableau


class SymmetricClosure:
    """-||-: the inferences of the proof relation and their undos."""

    def __init__(self, matrix: Matrix, settings: ProofSettings | None = None) -> None:
        self.matrix = matrix
        self.settings = settings if settings is not None else ProofSettings()

    def initial(self) -> Tableau:
        """The empty tableau."""

        return Tableau(self.matrix, self.settings)

    def tableau(self, tableau: Tableau) -> Tableau:
        """The projection to the tableau: the state is the tableau."""

        return tableau

    def enabled(self, tableau: Tableau) -> list[Step]:
        """Every step from the tableau: the inferences, then the undos."""

        steps: list[Step] = list(self.inferences(tableau))
        steps.extend(self.undos(tableau))
        return steps

    def step(self, tableau: Tableau, step: Step) -> None:
        """Make an enabled step on the tableau, in place."""

        if isinstance(step, Undo):
            del tableau.inferences[step.inference.goal]
            tableau.rebuild()
            return
        equation = tableau.equation(step)
        if equation is not None and tableau.bindings.unify(*equation) is None:
            raise ValueError(f"{step} is not enabled: its equation does not unify")
        tableau.inferences[step.goal] = step

    # The inferences.

    def inferences(self, tableau: Tableau) -> list[Inference]:
        """The enabled inferences, in leanCoP's order."""

        if not tableau.started:
            return self.inferences_at(tableau, ROOT, RegularityIndex())
        index = self.regularity_index(tableau)
        found: list[Inference] = []
        for goal in tableau.open_goals():
            found.extend(self.inferences_at(tableau, goal, index))
        return found

    def regularity_index(self, tableau: Tableau) -> RegularityIndex:
        """What the regularity check of one tableau needs, once per state."""

        if self.settings.regularity != "letz":
            return RegularityIndex()
        return regularity_index(tableau)

    def inferences_at(
        self, tableau: Tableau, goal: Path, index: RegularityIndex
    ) -> list[Inference]:
        """The enabled inferences at one open goal (the root: the starts)."""

        if goal == ROOT:
            candidates: list[Inference] = [
                Start(clause) for clause in self._start_clauses()
            ]
        else:
            candidates = self._candidates(tableau, goal)
        return [
            inference
            for inference in candidates
            if self._admissible(tableau, inference, index)
        ]

    def _start_clauses(self) -> tuple[int, ...]:
        if self.settings.start == "conjecture":
            return self.matrix.conjecture_clauses
        return self.matrix.positive_clauses

    def _candidates(self, tableau: Tableau, goal: Path) -> list[Inference]:
        literal = tableau.literal(goal)
        candidates: list[Inference] = []
        for level in [goal, *tableau.ancestors(goal)]:
            for node in _siblings_nearest_first(tableau, level):
                if tableau.literal(node).signed_symbol == literal.signed_symbol:
                    if tableau.solved(node):
                        candidates.append(Factorization(goal, node))
        for ancestor in tableau.ancestors(goal):
            if tableau.literal(ancestor).signed_symbol == literal.complement_symbol:
                candidates.append(Reduction(goal, ancestor))
        for clause, position in self.matrix.connection_graph.get(
            literal.complement_symbol, ()
        ):
            candidates.append(Extension(goal, clause, position))
        return candidates

    def _admissible(
        self,
        tableau: Tableau,
        inference: Inference,
        index: RegularityIndex | None,
    ) -> bool:
        """Whether the proof relation allows the inference on the tableau.

        ``index`` is the regularity index of the tableau;
        ``None`` skips Letz and Stenz's check, for a tableau known to stay
        regular.
        """

        goal = inference.goal
        if goal != ROOT and (
            self.settings.regularity == "leancop" and not leancop_admits(tableau, goal)
        ):
            return False
        if (
            isinstance(inference, Factorization)
            and self.settings.factorization == "identity"
            and not tableau.same_literal(goal, inference.node)
        ):
            return False
        equation = tableau.equation(inference)
        added = [] if equation is None else tableau.bindings.unify(*equation)
        if added is None:
            return False
        tableau.inferences[goal] = inference
        try:
            if self.settings.regularity != "letz" or index is None:
                return True
            return regular_after(tableau, tableau.children(goal), added, index)
        finally:
            del tableau.inferences[goal]
            tableau.bindings.forget(added)

    # The undos.

    def undos(self, tableau: Tableau) -> list[Undo]:
        """The undos of the inferences some derivation of the tableau ends with."""

        return [
            Undo(tableau.inferences[goal])
            for goal in sorted(tableau.inferences)
            if self._removable(tableau, tableau.inferences[goal])
        ]

    def _removable(self, tableau: Tableau, inference: Inference) -> bool:
        """Whether the tableau without the inference is one it can be made on."""

        goal = inference.goal
        if isinstance(inference, Start):
            return len(tableau.inferences) == 1
        if any(child in tableau.inferences for child in tableau.children(goal)):
            return False
        bindings = tableau.bindings
        del tableau.inferences[goal]
        try:
            tableau.rebuild()
            for other in tableau.inferences.values():
                if isinstance(other, Factorization) and not (
                    tableau.solved(other.node)
                    and (
                        self.settings.factorization == "unify"
                        or tableau.same_literal(other.goal, other.node)
                    )
                ):
                    return False
            # The tableau is regular, and so is what remains without the
            # inference (the substitution only gets more general): no check.
            return self._admissible(tableau, inference, None)
        finally:
            tableau.inferences[goal] = inference
            tableau.bindings = bindings


def _siblings_nearest_first(tableau: Tableau, node: Path) -> list[Path]:
    """The other children of the node's parent, nearest first, left first."""

    siblings = [s for s in tableau.children(node[:-1]) if s != node]
    position = node[-1][1]
    return sorted(
        siblings, key=lambda s: (abs(s[-1][1] - position), s[-1][1] > position)
    )


__all__ = ["SymmetricClosure"]
