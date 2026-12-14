"""A marked tableau over a matrix, determined by its inferences.

The tableau keeps the inferences, each under the goal it acts on, and the
substitution of their equations. Everything else is read off them: the
nodes (the children of a goal are the literals of the clause copy an
inference attached there), which goals are open, which nodes are solved.
The same inferences give the same tableau whatever order they were made
in. A literal of the tableau is a matrix literal with the copy it belongs
to; the copy of a node is the path of its parent.
"""

from __future__ import annotations

from collections.abc import Iterator

from connections.problem.matrix import Literal, Matrix
from connections.relations.proof.inferences import (
    ROOT,
    Extension,
    Factorization,
    Inference,
    Path,
    Position,
    Reduction,
    Start,
)
from connections.relations.proof.settings import ProofSettings
from connections.syntax.formula import Function
from connections.syntax.unify import Bindings, Bound, Equation


class Tableau:
    """The inferences of a tableau and the substitution of their equations."""

    __slots__ = ("bindings", "inferences", "matrix", "settings", "_terms")

    def __init__(self, matrix: Matrix, settings: ProofSettings | None = None) -> None:
        self.matrix = matrix
        self.settings = settings if settings is not None else ProofSettings()
        self.inferences: dict[Path, Inference] = {}
        self.bindings = Bindings()
        self._terms: dict[Position, Function] = {}

    # What the tableau is.

    @property
    def started(self) -> bool:
        return ROOT in self.inferences

    def key(self) -> frozenset[Inference]:
        """The tableau's identity: the set of its inferences."""

        return frozenset(self.inferences.values())

    def literal(self, node: Path) -> Literal:
        clause, literal = node[-1]
        return self.matrix.clauses[clause].literals[literal]

    def term(self, node: Path) -> Bound:
        """The atom of a node as a term of its copy, for unification."""

        position = node[-1]
        term = self._terms.get(position)
        if term is None:
            atom = self.literal(node).atom
            term = Function(atom.symbol, atom.args)
            self._terms[position] = term
        return term, node[:-1]

    def children(self, node: Path) -> tuple[Path, ...]:
        inference = self.inferences.get(node)
        if isinstance(inference, (Start, Extension)):
            size = len(self.matrix.clauses[inference.clause].literals)
            return tuple(node + ((inference.clause, k),) for k in range(size))
        return ()

    def is_connected(self, node: Path) -> bool:
        """Whether the node is the literal its parent's extension connected."""

        inference = self.inferences.get(node[:-1])
        return isinstance(inference, Extension) and node[-1] == (
            inference.clause,
            inference.literal,
        )

    def is_open(self, node: Path) -> bool:
        return node not in self.inferences and not self.is_connected(node)

    def nodes(self) -> Iterator[Path]:
        """Every node below the root, leftmost first (preorder)."""

        stack = list(reversed(self.children(ROOT)))
        while stack:
            node = stack.pop()
            yield node
            stack.extend(reversed(self.children(node)))

    def below(self, node: Path) -> Iterator[Path]:
        """The nodes strictly below ``node``."""

        stack = list(self.children(node))
        while stack:
            current = stack.pop()
            yield current
            stack.extend(self.children(current))

    def open_goals(self) -> list[Path]:
        """The open goals, leftmost first."""

        return [node for node in self.nodes() if self.is_open(node)]

    def solved(self, node: Path) -> bool:
        """Whether every leaf at or below the node is closed."""

        if self.is_connected(node):
            return True
        inference = self.inferences.get(node)
        if inference is None:
            return False
        if isinstance(inference, (Reduction, Factorization)):
            return True
        return all(self.solved(child) for child in self.children(node))

    @staticmethod
    def ancestors(node: Path) -> list[Path]:
        """The nodes above ``node``, nearest first, the root excluded."""

        return [node[:i] for i in range(len(node) - 1, 0, -1)]

    @property
    def success(self) -> bool:
        return self.started and not self.open_goals()

    # Equations and the substitution.

    def equation(self, inference: Inference) -> Equation | None:
        """The equation an inference contributes, if any."""

        if isinstance(inference, Start):
            return None
        goal = self.term(inference.goal)
        if isinstance(inference, Extension):
            connected = inference.goal + ((inference.clause, inference.literal),)
            return goal, self.term(connected)
        if isinstance(inference, Reduction):
            return goal, self.term(inference.ancestor)
        if self.settings.factorization == "unify":
            return goal, self.term(inference.node)
        return None

    def equations(self) -> list[Equation]:
        """The equations of all inferences, in the order of their goals."""

        found = []
        for goal in sorted(self.inferences):
            equation = self.equation(self.inferences[goal])
            if equation is not None:
                found.append(equation)
        return found

    def same_literal(self, left: Path, right: Path) -> bool:
        """Whether two nodes carry the same literal under the substitution."""

        return self.literal(left).polarity == self.literal(
            right
        ).polarity and self.bindings.identical(self.term(left), self.term(right))

    def rebuild(self) -> None:
        """Make the substitution the unifier of the equations present."""

        bindings = Bindings.from_equations(self.equations())
        if bindings is None:  # a subset of jointly unifiable equations
            raise AssertionError("the equations of a tableau must unify")
        self.bindings = bindings


__all__ = ["Tableau"]
