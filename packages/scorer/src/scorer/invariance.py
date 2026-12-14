"""Invariance: renamed and reordered problems must look the same.

A transformation maps a matrix to an isomorphic one: symbols renamed,
variables renamed, clauses reordered, literals reordered within their
clauses, or all four. The stored proof is mapped with it, and both proofs
are replayed in the same order on the all-actions surface, so each pair of
states is the same tableau up to the transformation and the candidate sets
correspond one to one. The all-actions candidates include those of the id
and dfs surfaces at the same state.

The check compares, per decision, the colours of the candidates under a
mirror (they must be equal, since colours are canonical) and, for a
network, each candidate's score with the score of its image. Renaming
leaves the graph unchanged, so its scores must be equal exactly; reordering
permutes nodes, so floating-point sums may differ in the last bits, and
the largest difference over renamings is the noise floor against which the
reorderings are read. An argmax flip between two candidates with equal
scores shows how ties are broken. The argument swap is the control: it
reverses the arguments of one binary function symbol, which a network that
sees argument order must notice.
"""

from __future__ import annotations

import random
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from connections.environment.actions import Action, ApplyAction, UndoAction
from connections.environment.rules import Extension, Factorization, Reduction, Start
from connections.environment.state import State
from connections.environment.tableau import Tableau
from connections.problem.clausify.conversion import free_variables_for_literals
from connections.syntax.formula import Atom, Function, Term, Variable
from connections.problem.matrix import Clause, Literal, Matrix

from scorer.decisions import Decision, Step, replay
from scorer.graphs import GraphSpec, matrix_tier, tableau_tier
from scorer.refinement import Refiner

TRANSFORMS: tuple[str, ...] = ("symbols", "variables", "clauses", "literals", "all")


@dataclass(frozen=True, slots=True)
class Transform:
    """An isomorphic matrix with its index maps, old to new."""

    name: str
    matrix: Matrix
    clause_map: tuple[int, ...]
    literal_maps: tuple[tuple[int, ...], ...]


def transform(matrix: Matrix, name: str, seed: int) -> Transform:
    rng = random.Random(seed)
    if matrix.logic != "classical":
        raise ValueError("invariance is checked on classical matrices")
    clauses = list(matrix.clauses)
    count = len(clauses)
    clause_map = tuple(range(count))
    literal_maps = tuple(tuple(range(c.literal_count)) for c in clauses)
    if name in ("symbols", "all"):
        clauses = _rename(clauses, _symbol_names(clauses, rng), symbols=True)
    if name in ("variables", "all"):
        clauses = _rename(clauses, _variable_names(clauses, rng), symbols=False)
    if name in ("literals", "all"):
        maps = []
        reordered = []
        for clause in clauses:
            order = list(range(clause.literal_count))
            rng.shuffle(order)  # order[new] = old
            new_of = [0] * len(order)
            for new, old in enumerate(order):
                new_of[old] = new
            maps.append(tuple(new_of))
            reordered.append(
                _clause(clause, tuple(clause.literals[old] for old in order))
            )
        clauses, literal_maps = reordered, tuple(maps)
    if name in ("clauses", "all"):
        order = list(range(count))
        rng.shuffle(order)
        new_of = [0] * count
        for new, old in enumerate(order):
            new_of[old] = new
        clauses = [clauses[old] for old in order]
        clause_map = tuple(new_of)
    if name not in TRANSFORMS:
        raise ValueError(f"unknown transformation {name!r}")
    return Transform(
        name=name,
        matrix=Matrix(
            tuple(clauses),
            logic=matrix.logic,
            domain=matrix.domain,
            source_has_conjecture=matrix.source_has_conjecture,
        ),
        clause_map=clause_map,
        literal_maps=literal_maps,
    )


def swap_arguments(matrix: Matrix, symbol: str) -> Matrix:
    """The control: reverse the arguments of ``symbol`` everywhere."""

    def term(t: Term) -> Term:
        if isinstance(t, Variable):
            return t
        args = tuple(term(arg) for arg in t.args)
        if t.symbol == symbol:
            args = args[::-1]
        return Function(t.symbol, args, t.prefix)

    clauses = [
        _clause(
            clause,
            tuple(
                Literal(
                    Atom(lit.atom.symbol, tuple(term(a) for a in lit.atom.args)),
                    lit.prefix,
                    lit.polarity,
                )
                for lit in clause.literals
            ),
        )
        for clause in matrix.clauses
    ]
    return Matrix(
        tuple(clauses),
        logic=matrix.logic,
        domain=matrix.domain,
        source_has_conjecture=matrix.source_has_conjecture,
    )


def binary_symbols(matrix: Matrix) -> list[str]:
    """Function symbols applied to two different arguments somewhere."""

    found: set[str] = set()

    def visit(t: Term) -> None:
        if isinstance(t, Variable):
            return
        if len(t.args) == 2 and t.args[0] != t.args[1]:
            found.add(t.symbol)
        for arg in t.args:
            visit(arg)

    for clause in matrix.clauses:
        for literal in clause.literals:
            for arg in literal.atom.args:
                visit(arg)
    return sorted(found)


def _clause(clause: Clause, literals: tuple[Literal, ...]) -> Clause:
    return Clause(
        literals,
        role=clause.role,
        free_variables=free_variables_for_literals(literals),
        is_ground=clause.is_ground,
    )


def _variables_of_atom(atom: Atom) -> list[Variable]:
    out: list[Variable] = []

    def visit(t: Term) -> None:
        if isinstance(t, Variable):
            out.append(t)
        else:
            for arg in t.args:
                visit(arg)

    for arg in atom.args:
        visit(arg)
    return out


def _symbol_names(clauses: Sequence[Clause], rng: random.Random) -> dict[str, str]:
    names: set[str] = set()

    def visit(t: Term) -> None:
        if isinstance(t, Function):
            names.add(t.symbol)
            for arg in t.args:
                visit(arg)

    for clause in clauses:
        for literal in clause.literals:
            names.add(literal.atom.symbol)
            for arg in literal.atom.args:
                visit(arg)
    old = sorted(names)
    fresh = [f"s{index}" for index in range(len(old))]
    rng.shuffle(fresh)
    return dict(zip(old, fresh))


def _variable_names(clauses: Sequence[Clause], rng: random.Random) -> dict[str, str]:
    names = sorted(
        {
            v.symbol
            for clause in clauses
            for lit in clause.literals
            for v in _variables_of_atom(lit.atom)
        }
    )
    fresh = [f"V{index}" for index in range(len(names))]
    rng.shuffle(fresh)
    return dict(zip(names, fresh))


def _rename(
    clauses: Sequence[Clause], names: dict[str, str], *, symbols: bool
) -> list[Clause]:
    def term(t: Term) -> Term:
        if isinstance(t, Variable):
            if symbols:
                return t
            return Variable(names[t.symbol], t.prefix, t.vid)
        symbol = names[t.symbol] if symbols else t.symbol
        return Function(symbol, tuple(term(arg) for arg in t.args), t.prefix)

    out = []
    for clause in clauses:
        literals = tuple(
            Literal(
                Atom(
                    names[lit.atom.symbol] if symbols else lit.atom.symbol,
                    tuple(term(arg) for arg in lit.atom.args),
                ),
                lit.prefix,
                lit.polarity,
            )
            for lit in clause.literals
        )
        out.append(_clause(clause, literals))
    return out


# -- mapping a proof ----------------------------------------------------------


def _children(step: Step, matrix: Matrix) -> list[int]:
    """The literal indices of a step's children, in child order."""

    kind = step[1]
    if kind == "start":
        return list(range(matrix.clauses[step[2]].literal_count))
    if kind == "extension":
        return [i for i in range(matrix.clauses[step[2]].literal_count) if i != step[3]]
    return []


@dataclass(slots=True)
class ProofMap:
    """Maps the proof's addresses and rule identities through a transform."""

    original: Matrix
    transform: Transform
    by_address: dict[tuple[int, ...], Step] = field(default_factory=dict)

    def address(self, address: tuple[int, ...]) -> tuple[int, ...]:
        mapped: list[int] = []
        for depth, child in enumerate(address):
            parent = self.by_address[address[:depth]]
            clause = parent[2]
            old_children = _children(parent, self.original)
            literal_map = self.transform.literal_maps[clause]
            new_children = sorted(literal_map[i] for i in old_children)
            mapped.append(new_children.index(literal_map[old_children[child]]))
        return tuple(mapped)

    def step(self, step: Step) -> Step:
        address, kind = step[0], step[1]
        new_address = self.address(address)
        if kind == "start":
            return (new_address, kind, self.transform.clause_map[step[2]])
        if kind == "extension":
            clause = step[2]
            return (
                new_address,
                kind,
                self.transform.clause_map[clause],
                self.transform.literal_maps[clause][step[3]],
            )
        if kind == "reduction":
            return (new_address, kind, self.address(step[2]))
        return (new_address, kind, step[2], self.address(step[3]))


def map_proof(
    steps: Sequence[Step], original: Matrix, t: Transform
) -> tuple[ProofMap, tuple[Step, ...]]:
    proof_map = ProofMap(
        original=original, transform=t, by_address={step[0]: step for step in steps}
    )
    return proof_map, tuple(proof_map.step(step) for step in steps)


def action_key(state: State, action: Action) -> Step:
    """An action in the proof's coordinates: address and rule identity."""

    goals = state.tableau.goals
    if isinstance(action, UndoAction):
        application = state.tableau.rule_applications[action.step_id]
        return (tuple(goals[application.parent_goal_id].address), "undo")
    assert isinstance(action, ApplyAction)
    address = tuple(goals[action.goal_id].address)
    rule = action.rule
    if isinstance(rule, Start):
        return (address, "start", rule.clause_idx)
    if isinstance(rule, Extension):
        return (address, "extension", rule.clause_idx, rule.lit_idx)
    if isinstance(rule, Reduction):
        return (address, "reduction", tuple(goals[rule.source_goal_id].address))
    if isinstance(rule, Factorization):
        return (
            address,
            "factorization",
            rule.mode,
            tuple(goals[rule.source_goal_id].address),
        )
    raise TypeError(f"unsupported rule: {rule!r}")


def map_key(proof_map: ProofMap, key: Step) -> Step:
    if key[1] == "undo":
        return (proof_map.address(key[0]), "undo")
    return proof_map.step(key)


# -- the check ----------------------------------------------------------------

Scorer = Callable[[State, Sequence[Action]], Sequence[float]]


@dataclass(slots=True)
class InvarianceResult:
    decisions: int = 0
    colour_mismatches: int = 0
    max_score_difference: float = 0.0
    argmax_flips: int = 0
    tied_argmax: int = 0

    def to_json(self) -> dict[str, Any]:
        return {
            "decisions": self.decisions,
            "colour_mismatches": self.colour_mismatches,
            "max_score_difference": self.max_score_difference,
            "argmax_flips": self.argmax_flips,
            "tied_argmax": self.tied_argmax,
        }


def check(
    matrix: Matrix,
    steps: Sequence[Step],
    t: Transform,
    options: Any,
    *,
    spec: GraphSpec,
    refiner: Refiner,
    rounds: int,
    start: str,
    score: Scorer | None,
    result: InvarianceResult,
) -> None:
    """Compare one proof's decisions with those of its transformed image."""

    proof_map, mapped = map_proof(steps, matrix, t)
    Seen = tuple[dict[Step, int], dict[Step, float] | None]

    def observer(
        target: Matrix, keyed: Callable[[Step], Step], out: list[Seen]
    ) -> Callable[[Decision], None]:
        tier = matrix_tier(target, spec, start)
        colours = refiner.matrix_colours(tier, rounds)[-1]

        def observe(decision: Decision) -> None:
            tableau = tableau_tier(decision.state, tier, spec, decision.actions)
            goals = refiner.tableau_colours(tableau, colours, rounds)[-1]
            candidate = refiner.candidate_colours(tableau, colours, goals)
            keys = [keyed(action_key(decision.state, a)) for a in decision.actions]
            scores = None
            if score is not None:
                scores = dict(zip(keys, score(decision.state, decision.actions)))
            out.append((dict(zip(keys, candidate)), scores))

        return observe

    seen: list[Seen] = []
    images: list[Seen] = []
    replay(
        State(matrix=matrix, tableau=Tableau()),
        steps,
        "all",
        options,
        observer(matrix, lambda k: map_key(proof_map, k), seen),
    )
    replay(
        State(matrix=t.matrix, tableau=Tableau()),
        mapped,
        "all",
        options,
        observer(t.matrix, lambda k: k, images),
    )
    if len(seen) != len(images):
        raise AssertionError(
            f"{len(seen)} decisions against {len(images)} after {t.name}"
        )
    for (colours, scores), (image_colours, image_scores) in zip(seen, images):
        result.decisions += 1
        if colours != image_colours:
            result.colour_mismatches += 1
        if scores is None or image_scores is None:
            continue
        difference = max(abs(scores[k] - image_scores[k]) for k in scores)
        result.max_score_difference = max(result.max_score_difference, difference)
        best = max(scores, key=scores.__getitem__)
        image_best = max(image_scores, key=image_scores.__getitem__)
        if best != image_best:
            result.argmax_flips += 1
            if scores[best] == scores[image_best]:
                result.tied_argmax += 1


__all__ = [
    "InvarianceResult",
    "TRANSFORMS",
    "Transform",
    "action_key",
    "binary_symbols",
    "check",
    "current_network",
    "identity",
    "map_proof",
    "swap_arguments",
    "transform",
]


def identity(matrix: Matrix, name: str) -> Transform:
    """A matrix with the same clauses and literals in the same places."""

    return Transform(
        name=name,
        matrix=matrix,
        clause_map=tuple(range(len(matrix.clauses))),
        literal_maps=tuple(tuple(range(c.literal_count)) for c in matrix.clauses),
    )


def current_network(seed: int, start: str) -> Scorer:
    """Scores from ``imitation``'s network with weights drawn from ``seed``.

    Invariance is a property of the architecture, so untrained weights do.
    """

    import torch
    from imitation.model import GraphModelConfig, GraphNetwork
    from imitation.representation.preprocess import GraphPreprocessor

    torch.set_num_threads(1)
    torch.manual_seed(seed)
    network = GraphNetwork(GraphModelConfig()).eval()
    preprocess = GraphPreprocessor(start=start)  # type: ignore[arg-type]

    def score(state: State, actions: Sequence[Action]) -> list[float]:
        with torch.no_grad():
            return network(preprocess(state, actions)).tolist()

    return score
