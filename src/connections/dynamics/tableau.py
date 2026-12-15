"""The tableau, the state of -||-: its actions are the steps of -||-.

The tableau is its inferences, each under the goal it acts on, with the
substitution of their equations: the same inferences give the same tableau
whatever order they were made in. The nodes are stored as well, kept up to
date as inferences are added and removed: the children of each goal an
inference attached a clause copy to, the open goals, and for every node the
number of open goals at or below it (a node is solved when it is zero). A
literal of the tableau is a matrix literal with the copy it belongs to; the
copy of a node is the path of its parent.

``actions`` are the labels of the steps of -||- from the tableau: the
inferences the proof relation allows, in leanCoP's order (open goals
leftmost first; at each goal factorizations, nearest level and node first,
then reductions, nearest ancestor first, then extensions in the order of
the matrix), then the undos of the inferences some derivation of the
tableau ends with (D37). ``apply`` makes one of them. This is the simplest
correct implementation (D55): an inference is checked against regularity
on the whole tableau, an undo rebuilds the substitution from the equations
that remain, and whether an inference can be undone is checked by removing
it. Every step costs time polynomial in the size of the tableau.
"""

from __future__ import annotations

from collections.abc import Iterator

from connections.problem.matrix import Literal, Matrix
from connections.syntax.formula import Function
from connections.dynamics.bindings import Bindings, Bound, Equation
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
from connections.dynamics.regularity import (
    RegularityIndex,
    leancop_admits,
    regular_after,
    regularity_index,
)
from connections.dynamics.settings import ProofSettings


class Tableau:
    """A tableau over a matrix, with the steps of -||- from it."""

    __slots__ = (
        "bindings",
        "inferences",
        "matrix",
        "settings",
        "_actions",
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
        self._actions: list[Label] | None = None

    # The steps.

    def actions(self) -> list[Label]:
        """A(s): the inferences, then the undos; computed once per state."""

        if self._actions is None:
            self._actions = [*self.enabled_inferences(), *self.undos()]
        return self._actions

    def apply(self, label: Label) -> None:
        """Make the step the label names, in place."""

        self._actions = None
        if isinstance(label, Undo):
            self._remove(label.inference.goal)
            self.rebuild()
            return
        equation = self.equation(label)
        if equation is not None and self.bindings.unify(*equation) is None:
            raise ValueError(f"{label} is not enabled: its equation does not unify")
        self._add(label)

    @property
    def closed(self) -> bool:
        return self.started and not self._open

    # The inferences.

    def enabled_inferences(self) -> list[Inference]:
        """The inferences the proof relation allows, in leanCoP's order."""

        if not self.started:
            return self.inferences_at(ROOT, RegularityIndex())
        index = self.regularity_index()
        found: list[Inference] = []
        for goal in self.open_goals():
            found.extend(self.inferences_at(goal, index))
        return found

    def regularity_index(self) -> RegularityIndex:
        """What the regularity check of this state needs, once per state."""

        if self.settings.regularity != "letz":
            return RegularityIndex()
        return regularity_index(self)

    def inferences_at(self, goal: Path, index: RegularityIndex) -> list[Inference]:
        """The inferences allowed at one open goal (the root: the starts)."""

        if goal == ROOT:
            candidates: list[Inference] = [
                Start(clause) for clause in self.start_clauses()
            ]
        else:
            candidates = self._candidates(goal)
        return [
            inference for inference in candidates if self._admissible(inference, index)
        ]

    def start_clauses(self) -> tuple[int, ...]:
        if self.settings.start == "conjecture":
            return self.matrix.conjecture_clauses
        return self.matrix.positive_clauses

    def _candidates(self, goal: Path) -> list[Inference]:
        literal = self.literal(goal)
        candidates: list[Inference] = []
        for level in [goal, *self.ancestors(goal)]:
            for node in self._siblings_nearest_first(level):
                if self.literal(node).signed_symbol == literal.signed_symbol:
                    if self.solved(node):
                        candidates.append(Factorization(goal, node))
        for ancestor in self.ancestors(goal):
            if self.literal(ancestor).signed_symbol == literal.complement_symbol:
                candidates.append(Reduction(goal, ancestor))
        for clause, position in self.matrix.connection_graph.get(
            literal.complement_symbol, ()
        ):
            candidates.append(Extension(goal, clause, position))
        return candidates

    def _siblings_nearest_first(self, node: Path) -> list[Path]:
        """The other children of the node's parent, nearest first, left first."""

        siblings = [s for s in self.children(node[:-1]) if s != node]
        position = node[-1][1]
        return sorted(
            siblings, key=lambda s: (abs(s[-1][1] - position), s[-1][1] > position)
        )

    def _admissible(self, inference: Inference, index: RegularityIndex | None) -> bool:
        """Whether the proof relation allows the inference here.

        ``index`` is the regularity index of the tableau; ``None`` skips Letz
        and Stenz's check, for a tableau known to stay regular.
        """

        goal = inference.goal
        if goal != ROOT and (
            self.settings.regularity == "leancop" and not leancop_admits(self, goal)
        ):
            return False
        if (
            isinstance(inference, Factorization)
            and self.settings.factorization == "identity"
            and not self.same_literal(goal, inference.node)
        ):
            return False
        equation = self.equation(inference)
        added = [] if equation is None else self.bindings.unify(*equation)
        if added is None:
            return False
        try:
            if self.settings.regularity != "letz" or index is None:
                return True
            return regular_after(self, self.new_nodes(inference), added, index)
        finally:
            self.bindings.forget(added)

    # The undos.

    def undos(self) -> list[Undo]:
        """The undos of the inferences some derivation of the tableau ends with."""

        return [
            Undo(self.inferences[goal])
            for goal in sorted(self.inferences)
            if self._removable(self.inferences[goal])
        ]

    def _removable(self, inference: Inference) -> bool:
        """Whether the tableau without the inference is one it can be made on."""

        goal = inference.goal
        if isinstance(inference, Start):
            return len(self.inferences) == 1
        if any(child in self.inferences for child in self.children(goal)):
            return False
        bindings = self.bindings
        self._remove(goal)
        try:
            self.rebuild()
            for other in self.inferences.values():
                if isinstance(other, Factorization) and not (
                    self.solved(other.node)
                    and (
                        self.settings.factorization == "unify"
                        or self.same_literal(other.goal, other.node)
                    )
                ):
                    return False
            # The tableau is regular, and so is what remains without the
            # inference (the substitution only gets more general): no check.
            return self._admissible(inference, None)
        finally:
            self._add(inference)
            self.bindings = bindings

    # The structure; the caller keeps the bindings.

    def new_nodes(self, inference: Inference) -> tuple[Path, ...]:
        """The nodes an inference attaches: its clause copy, if it has one."""

        if isinstance(inference, (Start, Extension)):
            size = len(self.matrix.clauses[inference.clause].literals)
            return tuple(inference.goal + ((inference.clause, k),) for k in range(size))
        return ()

    def _add(self, inference: Inference) -> None:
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

    def _remove(self, goal: Path) -> Inference:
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
