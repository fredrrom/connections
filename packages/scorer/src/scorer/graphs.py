"""Graph variants: what a decision looks like to a network.

A variant names the node features and relations it keeps. Every variant
shares one skeleton. The matrix tier has clause, literal, term, variable
and symbol nodes; ground terms and atoms are shared across the matrix, so
P(a) and -P(a) point at one atom, and non-ground ones are shared within
their clause, a variable's scope. The tableau tier has one node per goal.
Edges are stored in one orientation; which directions carry messages is
the network's business, not the graph's (see ``refinement``).

``M0`` is the smallest graph that keeps the distinctions Chapter 4 requires:
node types, the three labels the graph cannot supply (polarity, clause
role, goal open), membership, atom, head and argument edges with their
positions, instance and parent edges. ``CURRENT`` is the graph of
``imitation``'s preprocessor, with its features and their buckets.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from connections.environment.actions import Action, ApplyAction, UndoAction
from connections.environment.dynamics import start_clause_ids
from connections.environment.rules import Extension, Factorization, Reduction, Start
from connections.environment.state import State
from connections.syntax.formula import Atom, Function, Term, Variable
from connections.problem.matrix import Matrix

MATRIX_TYPES: tuple[str, ...] = ("symbol", "clause", "literal", "term", "var")

# name -> (source type, destination type); "term*" is a term or a variable.
RELATIONS: dict[str, tuple[str, str]] = {
    "contains": ("clause", "literal"),
    "atom": ("literal", "term"),
    "head": ("term", "symbol"),
    "arg": ("term", "term*"),
    "lit_sym": ("literal", "symbol"),
    "complement": ("literal", "literal"),
    "instance": ("goal", "literal"),
    "parent": ("goal", "goal"),
    "path": ("goal", "goal"),
}
MATRIX_RELATIONS: tuple[str, ...] = (
    "contains",
    "atom",
    "head",
    "arg",
    "lit_sym",
    "complement",
)
TABLEAU_RELATIONS: tuple[str, ...] = ("instance", "parent", "path")

# Features per node type. The first three are labels the graph cannot
# supply; the rest are shortcuts a network might derive.
FEATURES: dict[str, str] = {
    "polarity": "literal",
    "role": "clause",
    "open": "goal",
    "clause_size": "clause",
    "start": "clause",
    "clause_ground": "clause",
    "arity": "symbol",
    "symbol_kind": "symbol",
    "term_ground": "term",
    "depth": "goal",
}
LABELS: frozenset[str] = frozenset({"polarity", "role", "open"})

_ROLE = {"axiom": 0, "conjecture": 1}
_PREDICATE, _FUNCTION, _CONSTANT = 0, 1, 2


@dataclass(frozen=True, slots=True)
class GraphSpec:
    """A graph variant. ``position_buckets`` caps argument positions as the
    current schema does (positions from the cap up share one value);
    ``None`` keeps them exact."""

    name: str
    features: frozenset[str]
    relations: frozenset[str]
    position_buckets: int | None = None

    def __post_init__(self) -> None:
        unknown = (self.features - FEATURES.keys()) | (
            self.relations - RELATIONS.keys()
        )
        if unknown:
            raise ValueError(f"unknown features or relations: {sorted(unknown)}")

    def plus(
        self, name: str, *, features: Sequence[str] = (), relations: Sequence[str] = ()
    ) -> GraphSpec:
        return replace(
            self,
            name=name,
            features=self.features | frozenset(features),
            relations=self.relations | frozenset(relations),
        )

    def minus(
        self, name: str, *, features: Sequence[str] = (), relations: Sequence[str] = ()
    ) -> GraphSpec:
        return replace(
            self,
            name=name,
            features=self.features - frozenset(features),
            relations=self.relations - frozenset(relations),
        )


M0 = GraphSpec(
    name="M0",
    features=LABELS,
    relations=frozenset({"contains", "atom", "head", "arg", "instance", "parent"}),
)
CURRENT = GraphSpec(
    name="current",
    features=frozenset(FEATURES),
    relations=frozenset(RELATIONS),
    position_buckets=6,
)


@dataclass(slots=True)
class MatrixTier:
    """The static tier of one matrix under one variant: built once per problem."""

    types: list[str] = field(default_factory=list)
    labels: list[tuple[Any, ...]] = field(default_factory=list)
    # relation -> (source, destination, position or -1)
    edges: dict[str, list[tuple[int, int, int]]] = field(default_factory=dict)
    clause_node: list[int] = field(default_factory=list)
    literal_node: dict[tuple[int, int], int] = field(default_factory=dict)
    # Exact values of every shortcut, kept for the derivability check even
    # when the variant does not show them: node -> {feature: value}.
    quantities: dict[int, dict[str, int]] = field(default_factory=dict)
    _terms: dict[tuple[Any, ...], int] = field(default_factory=dict)
    _vars: dict[tuple[int, Variable], int] = field(default_factory=dict)
    _symbols: dict[tuple[str, int], int] = field(default_factory=dict)

    def __len__(self) -> int:
        return len(self.types)


def matrix_tier(matrix: Matrix, spec: GraphSpec, start: str = "positive") -> MatrixTier:
    tier = MatrixTier(
        edges={name: [] for name in MATRIX_RELATIONS if name in spec.relations}
    )
    starts = frozenset(start_clause_ids(matrix, start))
    builder = _Builder(tier, spec)
    for clause_idx, clause in enumerate(matrix.clauses):
        quantities = {
            "clause_size": clause.literal_count,
            "start": int(clause_idx in starts),
            "clause_ground": int(bool(clause.is_ground)),
            "role": _ROLE.get(str(clause.role), 2),
        }
        clause_node = builder.node("clause", quantities)
        tier.clause_node.append(clause_node)
        for lit_idx, literal in enumerate(clause.literals):
            literal_node = builder.node("literal", {"polarity": int(literal.polarity)})
            tier.literal_node[(clause_idx, lit_idx)] = literal_node
            builder.edge("contains", clause_node, literal_node)
            atom_node = builder.atom(literal.atom, clause_idx)
            builder.edge("atom", literal_node, atom_node)
            builder.edge(
                "lit_sym",
                literal_node,
                builder.symbol(literal.atom.symbol, _PREDICATE, len(literal.atom.args)),
            )
    if "complement" in spec.relations:
        for (clause_idx, lit_idx), literal_node in tier.literal_node.items():
            for other in matrix.complements(clause_idx, lit_idx):
                builder.edge("complement", literal_node, tier.literal_node[other])
    return tier


@dataclass(slots=True)
class _Builder:
    tier: MatrixTier
    spec: GraphSpec

    def node(self, node_type: str, quantities: dict[str, int]) -> int:
        tier = self.tier
        index = len(tier.types)
        tier.types.append(node_type)
        tier.labels.append(_label(node_type, quantities, self.spec))
        tier.quantities[index] = quantities
        return index

    def edge(
        self, relation: str, source: int, destination: int, position: int = -1
    ) -> None:
        edges = self.tier.edges.get(relation)
        if edges is not None:
            edges.append((source, destination, position))

    def atom(self, atom: Atom, clause_idx: int) -> int:
        return self._compound(
            ("atom", atom),
            atom.symbol,
            _PREDICATE,
            atom.args,
            atom.is_ground,
            clause_idx,
        )

    def term(self, term: Function, clause_idx: int) -> int:
        kind = _FUNCTION if term.args else _CONSTANT
        return self._compound(
            ("term", term), term.symbol, kind, term.args, term.is_ground, clause_idx
        )

    def _compound(
        self,
        key: tuple[Any, ...],
        symbol: str,
        kind: int,
        args: tuple[Term, ...],
        ground: bool,
        clause_idx: int,
    ) -> int:
        scoped = (-1 if ground else clause_idx, *key)
        found = self.tier._terms.get(scoped)
        if found is not None:
            return found
        node = self.node("term", {"term_ground": int(ground)})
        self.tier._terms[scoped] = node
        self.edge("head", node, self.symbol(symbol, kind, len(args)))
        for position, arg in enumerate(args):
            if isinstance(arg, Variable):
                child = self.var(arg, clause_idx)
            else:
                child = self.term(arg, clause_idx)
            self.edge("arg", node, child, _position(position, self.spec))
        return node

    def var(self, variable: Variable, clause_idx: int) -> int:
        key = (clause_idx, variable)
        found = self.tier._vars.get(key)
        if found is None:
            found = self.node("var", {})
            self.tier._vars[key] = found
        return found

    def symbol(self, name: str, kind: int, arity: int) -> int:
        key = (name, kind)
        found = self.tier._symbols.get(key)
        if found is None:
            found = self.node("symbol", {"symbol_kind": kind, "arity": arity})
            self.tier._symbols[key] = found
        return found


def _position(position: int, spec: GraphSpec) -> int:
    if spec.position_buckets is None:
        return position
    return min(position, spec.position_buckets - 1)


# Buckets of the current schema, applied whenever a shortcut is shown.
_BUCKETS = {
    "clause_size": lambda n: min(n - 1, 4),
    "arity": lambda n: min(n, 4),
    "depth": lambda n: min(max(n, 0), 7),
}


def _label(
    node_type: str, quantities: dict[str, int], spec: GraphSpec
) -> tuple[Any, ...]:
    shown = [node_type]
    for feature in sorted(spec.features):
        if FEATURES[feature] != node_type:
            continue
        value = quantities[feature]
        bucket = _BUCKETS.get(feature)
        shown.append((feature, value if bucket is None else bucket(value)))
    return tuple(shown)


@dataclass(slots=True)
class TableauTier:
    """One decision's goal nodes, their edges and the candidate rows.

    Goal nodes are numbered after the matrix tier's nodes. A candidate is
    (kind, source goal node, target node or -1).
    """

    types: list[str]
    labels: list[tuple[Any, ...]]
    edges: dict[str, list[tuple[int, int, int]]]
    candidates: list[tuple[str, int, int]]
    goal_node: dict[int, int]
    quantities: dict[int, dict[str, int]]


def tableau_tier(
    state: State, matrix: MatrixTier, spec: GraphSpec, actions: Sequence[Action]
) -> TableauTier:
    tableau = state.tableau
    offset = len(matrix)
    goal_node: dict[int, int] = {}
    labels: list[tuple[Any, ...]] = []
    quantities: dict[int, dict[str, int]] = {}
    for goal_id, goal in tableau.goals.items():
        node = offset + len(labels)
        goal_node[goal_id] = node
        values = {"open": int(not goal.closed), "depth": goal.depth}
        quantities[node] = values
        labels.append(_label("goal", values, spec))
    edges: dict[str, list[tuple[int, int, int]]] = {
        name: [] for name in TABLEAU_RELATIONS if name in spec.relations
    }
    parent_of: dict[int, int] = {}
    for goal_id, goal in tableau.goals.items():
        node = goal_node[goal_id]
        if (
            goal.clause_idx is not None
            and goal.literal_index is not None
            and "instance" in edges
        ):
            edges["instance"].append(
                (node, matrix.literal_node[(goal.clause_idx, goal.literal_index)], -1)
            )
        application_id = goal.parent_rule_application_id
        if application_id is not None:
            parent = tableau.rule_applications[application_id].parent_goal_id
            parent_of[goal_id] = parent
            if "parent" in edges:
                edges["parent"].append((goal_node[parent], node, -1))
    if "path" in edges:
        for goal_id, goal in tableau.goals.items():
            if goal.closed or goal.applied_rule_application_id is not None:
                continue
            ancestor = parent_of.get(goal_id)
            while ancestor is not None:
                edges["path"].append((goal_node[ancestor], goal_node[goal_id], -1))
                ancestor = parent_of.get(ancestor)
    candidates = [_candidate(action, state, matrix, goal_node) for action in actions]
    return TableauTier(
        types=["goal"] * len(labels),
        labels=labels,
        edges=edges,
        candidates=candidates,
        goal_node=goal_node,
        quantities=quantities,
    )


def _candidate(
    action: Action, state: State, matrix: MatrixTier, goal_node: dict[int, int]
) -> tuple[str, int, int]:
    if isinstance(action, UndoAction):
        application = state.tableau.rule_applications[action.step_id]
        return ("undo", goal_node[application.parent_goal_id], -1)
    if not isinstance(action, ApplyAction):
        raise TypeError(f"unsupported action: {action!r}")
    source = goal_node[action.goal_id]
    rule = action.rule
    if isinstance(rule, Start):
        target = -1 if rule.clause_idx is None else matrix.clause_node[rule.clause_idx]
        return ("start", source, target)
    if isinstance(rule, Extension):
        if rule.clause_idx is None:
            return ("extension", source, -1)
        return (
            "extension",
            source,
            matrix.literal_node[(rule.clause_idx, rule.lit_idx)],
        )
    if isinstance(rule, Reduction):
        return ("reduction", source, goal_node[rule.source_goal_id])
    if isinstance(rule, Factorization):
        return ("factorization", source, goal_node[rule.source_goal_id])
    raise TypeError(f"unsupported rule: {rule!r}")


__all__ = [
    "CURRENT",
    "FEATURES",
    "GraphSpec",
    "LABELS",
    "M0",
    "MATRIX_RELATIONS",
    "MATRIX_TYPES",
    "MatrixTier",
    "RELATIONS",
    "TABLEAU_RELATIONS",
    "TableauTier",
    "matrix_tier",
    "tableau_tier",
]
