"""A marked tableau over a matrix, determined by its inferences.

The tableau is its inferences, each under the goal it acts on, with the
substitution of their equations: the same inferences give the same tableau
whatever order they were made in. The nodes are stored as well, kept up to
date by ``add`` and ``remove``: the children of each goal an inference
attached a clause copy to, the open goals, and for every node the number of
open goals at or below it (a node is solved when it is zero). Both are local
updates along one path, so the undo of any inference stays cheap. A literal
of the tableau is a matrix literal with the copy it belongs to; the copy of
a node is the path of its parent.
"""

from __future__ import annotations

from collections.abc import Iterator

from connections.problem.matrix import Literal, Matrix
from connections.relations.proof.inferences import (
    ROOT,
    Extension,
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

    __slots__ = (
        "bindings",
        "inferences",
        "matrix",
        "settings",
        "_children",
        "_nodes",
        "_open",
        "_open_below",
        "_terms",
    )

    def __init__(self, matrix: Matrix, settings: ProofSettings | None = None) -> None:
        self.matrix = matrix
        self.settings = settings if settings is not None else ProofSettings()
        self.inferences: dict[Path, Inference] = {}
        self.bindings = Bindings()
        self._terms: dict[Position, Function] = {}
        self._children: dict[Path, tuple[Path, ...]] = {}
        self._nodes: set[Path] = set()
        self._open: set[Path] = set()
        self._open_below: dict[Path, int] = {ROOT: 0}

    # Changing the tableau: the structure only; the caller keeps the bindings.

    def new_nodes(self, inference: Inference) -> tuple[Path, ...]:
        """The nodes an inference attaches: its clause copy, if it has one."""

        if isinstance(inference, (Start, Extension)):
            size = len(self.matrix.clauses[inference.clause].literals)
            return tuple(inference.goal + ((inference.clause, k),) for k in range(size))
        return ()

    def add(self, inference: Inference) -> None:
        """Put the inference and its nodes in; its goal must be open."""

        goal = inference.goal
        self.inferences[goal] = inference
        children = self.new_nodes(inference)
        opened = 0
        if children:
            self._children[goal] = children
            self._nodes.update(children)
            for child in children:
                connected = isinstance(inference, Extension) and child[-1] == (
                    inference.clause,
                    inference.literal,
                )
                self._open_below[child] = 0 if connected else 1
                if not connected:
                    self._open.add(child)
                    opened += 1
        before = self._open_below[goal]
        self._open.discard(goal)
        self._open_below[goal] = opened
        self._count_above(goal, opened - before)

    def remove(self, goal: Path) -> Inference:
        """Take out the inference at ``goal``; nothing may act below it."""

        inference = self.inferences.pop(goal)
        for child in self._children.pop(goal, ()):
            self._nodes.discard(child)
            self._open.discard(child)
            del self._open_below[child]
        before = self._open_below[goal]
        after = 0 if goal == ROOT else 1
        if goal != ROOT:
            self._open.add(goal)
        self._open_below[goal] = after
        self._count_above(goal, after - before)
        return inference

    def _count_above(self, goal: Path, delta: int) -> None:
        if delta and goal != ROOT:
            for ancestor in self.ancestors(goal):
                self._open_below[ancestor] += delta
            self._open_below[ROOT] += delta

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
        return self._children.get(node, ())

    def is_connected(self, node: Path) -> bool:
        """Whether the node is the literal its parent's extension connected."""

        inference = self.inferences.get(node[:-1])
        return isinstance(inference, Extension) and node[-1] == (
            inference.clause,
            inference.literal,
        )

    def is_open(self, node: Path) -> bool:
        if node == ROOT:
            return not self.started
        return node in self._open

    def nodes(self) -> list[Path]:
        """Every node below the root, leftmost first (preorder)."""

        return sorted(self._nodes)

    def below(self, node: Path) -> Iterator[Path]:
        """The nodes strictly below ``node``."""

        stack = list(self.children(node))
        while stack:
            current = stack.pop()
            yield current
            stack.extend(self.children(current))

    def open_goals(self) -> list[Path]:
        """The open goals, leftmost first."""

        return sorted(self._open)

    def solved(self, node: Path) -> bool:
        """Whether every leaf at or below the node is closed."""

        return self._open_below[node] == 0

    @staticmethod
    def ancestors(node: Path) -> list[Path]:
        """The nodes above ``node``, nearest first, the root excluded."""

        return [node[:i] for i in range(len(node) - 1, 0, -1)]

    @property
    def success(self) -> bool:
        return self.started and not self._open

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
