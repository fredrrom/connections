"""The separating-power audit: what a mirrored network can tell apart.

For each stored proof, each surface and each decision, the audit builds a
graph variant, refines it under a mirror for 0..R rounds in each tier, and
asks whether the chosen candidate shares its colour with a rival. It
reports, per surface and per pair of rounds (matrix λ_m, tableau λ_t):

- the separable share: decisions whose chosen candidate has a colour of
  its own;
- the tie ceiling: the mean of 1/|tie class of the chosen candidate|, the
  best expected top-1 of any scorer of colours that breaks ties at random;
- the across-state ceiling, on the diagonal λ_m = λ_t and along λ_m = R:
  decisions with the same multiset of candidate colours get the same
  scores, so at most the most frequent chosen colour of each such group can
  be right, shared among its ties;
- the separating radius: the fewest diagonal rounds after which the chosen
  candidate's colour is its own.

Each is given for all decisions (two or more candidates) and for the
contested ones (``Decision.contested``). The derivability check asks, for
each shortcut the variant leaves out, whether its value is constant on
every colour class of the nodes it labels; if not, no network of that kind
and depth can compute it.
"""

from __future__ import annotations

import json
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from connections.environment.state import State
from connections.environment.tableau import Tableau
from connections.interaction.run import build_state
from imitation.profile import profile

from scorer.decisions import Decision, Store, action_kind, replay
from scorer.graphs import (
    FEATURES,
    LABELS,
    GraphSpec,
    MatrixTier,
    matrix_tier,
    tableau_tier,
)
from scorer.refinement import Mirror, Refiner
from scorer.symmetry import symmetric


@dataclass(slots=True)
class _Cell:
    decisions: int = 0
    separable: int = 0
    tie_ceiling: float = 0.0

    def add(self, unique: bool, tie_size: int) -> None:
        self.decisions += 1
        self.separable += int(unique)
        self.tie_ceiling += 1.0 / tie_size

    def to_json(self) -> dict[str, Any]:
        n = self.decisions
        return {
            "decisions": n,
            "separable": self.separable,
            "separable_share": self.separable / n if n else None,
            "tie_ceiling": self.tie_ceiling / n if n else None,
        }


@dataclass(slots=True)
class _Derivability:
    """Per (quantity, round): colour classes and the values seen in each.

    A quantity can be computed from λ-round colours only if it is constant
    on every class. The check is vacuous where classes are single nodes, so
    the share of nodes in classes of two or more is reported beside it.
    Nodes are counted once: a goal seen in many states is one node.
    """

    values: dict[tuple[str, int], dict[int, int | None]] = field(
        default_factory=lambda: defaultdict(dict)
    )
    sizes: dict[tuple[str, int], Counter] = field(
        default_factory=lambda: defaultdict(Counter)
    )
    seen: set[tuple[str, int, Any]] = field(default_factory=set)

    def add(
        self, quantity: str, round_index: int, colour: int, value: int, node: Any
    ) -> None:
        identity = (quantity, round_index, node)
        if identity in self.seen:
            return
        self.seen.add(identity)
        table = self.values[(quantity, round_index)]
        self.sizes[(quantity, round_index)][colour] += 1
        previous = table.get(colour, value)
        table[colour] = previous if previous == value else None

    def to_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for (quantity, round_index), table in sorted(self.values.items()):
            sizes = self.sizes[(quantity, round_index)]
            nodes = sum(sizes.values())
            mixed = [c for c, value in table.items() if value is None]
            shared = sum(n for n in sizes.values() if n > 1)
            out.setdefault(quantity, {})[str(round_index)] = {
                "nodes": nodes,
                "classes": len(table),
                "mixed_classes": len(mixed),
                "nodes_in_mixed": sum(sizes[c] for c in mixed),
                "nodes_in_shared_classes": shared,
                "constant_on_classes": not mixed,
            }
        return out


@dataclass(slots=True)
class AuditResult:
    spec: GraphSpec
    mirror: Mirror
    rounds: int
    grid: dict[tuple[str, str, int, int], _Cell] = field(
        default_factory=lambda: defaultdict(_Cell)
    )
    groups: dict[tuple[str, str, int, int], dict[tuple[int, ...], Counter]] = field(
        default_factory=lambda: defaultdict(lambda: defaultdict(Counter))
    )
    radius: dict[tuple[str, str], Counter] = field(
        default_factory=lambda: defaultdict(Counter)
    )
    derivability: _Derivability = field(default_factory=_Derivability)
    symmetry: dict[tuple[str, str], Counter] = field(
        default_factory=lambda: defaultdict(Counter)
    )
    rows: list[dict[str, Any]] = field(default_factory=list)
    problems: int = 0
    seconds: float = 0.0

    def summary(self) -> dict[str, Any]:
        grid: dict[str, Any] = {}
        for (surface, subset, lm, lt), cell in sorted(self.grid.items()):
            grid.setdefault(surface, {}).setdefault(subset, {})[f"{lm},{lt}"] = (
                cell.to_json()
            )
        ceiling: dict[str, Any] = {}
        for (surface, subset, lm, lt), groups in sorted(self.groups.items()):
            total = sum(sum(counts.values()) for counts in groups.values())
            # Decisions with one multiset of candidate colours get one ranking:
            # at best the commonest chosen colour, shared by its ties.
            best = sum(
                max(n / key.count(colour) for colour, n in counts.items())
                for key, counts in groups.items()
            )
            ceiling.setdefault(surface, {}).setdefault(subset, {})[f"{lm},{lt}"] = {
                "decisions": total,
                "groups": len(groups),
                "majority_ceiling": best / total if total else None,
            }
        radius = {
            f"{surface}/{subset}": {
                str(k): v
                for k, v in sorted(
                    counts.items(), key=lambda kv: (kv[0] is None, kv[0] or 0)
                )
            }
            for (surface, subset), counts in sorted(self.radius.items())
        }
        return {
            "graph": {
                "name": self.spec.name,
                "features": sorted(self.spec.features),
                "relations": sorted(self.spec.relations),
                "position_buckets": self.spec.position_buckets,
            },
            "mirror": {
                "name": self.mirror.name,
                "aggregation": self.mirror.aggregation,
                "position": self.mirror.position,
                "slots": [list(slot) for slot in self.mirror.slots],
            },
            "rounds": self.rounds,
            "problems": self.problems,
            "seconds": self.seconds,
            "grid": grid,
            "across_state": ceiling,
            "radius": radius,
            "derivability": self.derivability.to_json(),
            # Of the decisions never separated: ties every rival of which is
            # an automorphic image (True) or not (False).
            "never_separated": {
                f"{surface}/{subset}": {str(k): v for k, v in counts.items()}
                for (surface, subset), counts in sorted(self.symmetry.items())
            },
        }


def audit(
    store: Store,
    spec: GraphSpec,
    mirror: Mirror,
    *,
    surfaces: Sequence[str],
    rounds: int = 8,
    splits: Sequence[str] = ("train", "validation"),
    limit: int | None = None,
    progress: Callable[[int, str], None] | None = None,
) -> AuditResult:
    chosen = profile(store.meta["settings"])
    start = chosen.options.start
    refiner = Refiner(mirror)
    result = AuditResult(spec=spec, mirror=mirror, rounds=rounds)
    hidden = [
        name for name in FEATURES if name not in spec.features and name not in LABELS
    ]
    started = time.monotonic()
    for count, record in enumerate(store.proofs(splits)):
        if limit is not None and count >= limit:
            break
        assert record.steps is not None
        matrix = build_state(store.problem(record), matrix_options=chosen.matrix).matrix
        tier = matrix_tier(matrix, spec, start)
        matrix_colours = refiner.matrix_colours(tier, rounds)
        _matrix_derivability(result, tier, matrix_colours, hidden, record.problem)
        for surface in surfaces:

            def visit(decision: Decision, surface: str = surface) -> None:
                _decision(
                    result,
                    refiner,
                    spec,
                    tier,
                    matrix_colours,
                    decision,
                    surface,
                    record.problem,
                    hidden,
                )

            replay(
                State(matrix=matrix, tableau=Tableau()),
                record.steps,
                surface,
                chosen.options,
                visit,
            )
        result.problems += 1
        if progress is not None:
            progress(result.problems, record.problem)
    result.seconds = time.monotonic() - started
    return result


def _matrix_derivability(
    result: AuditResult,
    tier: MatrixTier,
    colours: list[list[int]],
    hidden: Sequence[str],
    problem: str,
) -> None:
    for quantity in hidden:
        node_type = FEATURES[quantity]
        if node_type == "goal":
            continue
        for node, node_kind in enumerate(tier.types):
            if node_kind != node_type:
                continue
            value = tier.quantities[node][quantity]
            for round_index, round_colours in enumerate(colours):
                result.derivability.add(
                    quantity, round_index, round_colours[node], value, (problem, node)
                )


def _decision(
    result: AuditResult,
    refiner: Refiner,
    spec: GraphSpec,
    tier: MatrixTier,
    matrix_colours: list[list[int]],
    decision: Decision,
    surface: str,
    problem: str,
    hidden: Sequence[str],
) -> None:
    rounds = result.rounds
    tableau = tableau_tier(decision.state, tier, spec, decision.actions)
    incoming = refiner.tableau_incoming(tableau, len(tier))
    chosen = decision.chosen_index
    subsets = ("all", "contested") if decision.contested else ("all",)
    unique_on_diagonal: list[bool] = []
    final_colours: list[int] = []
    tie_on_diagonal: list[int] = []
    for lm in range(rounds + 1):
        goal_colours = refiner.tableau_colours(
            tableau, matrix_colours[lm], rounds, incoming
        )
        for lt in range(rounds + 1):
            colours = refiner.candidate_colours(
                tableau, matrix_colours[lm], goal_colours[lt]
            )
            tie_size = sum(1 for colour in colours if colour == colours[chosen])
            for subset in subsets:
                result.grid[(surface, subset, lm, lt)].add(tie_size == 1, tie_size)
            if lm == lt == rounds:
                final_colours = colours
            if lm == lt:
                unique_on_diagonal.append(tie_size == 1)
                tie_on_diagonal.append(tie_size)
            if lm == lt or lm == rounds:
                key = tuple(sorted(colours))
                for subset in subsets:
                    result.groups[(surface, subset, lm, lt)][key][colours[chosen]] += 1
        if lm == rounds and "depth" in hidden:
            # A goal seen in several states counts once per colour it has.
            goal_ids = list(decision.state.tableau.goals)
            for round_index, round_colours in enumerate(goal_colours):
                for goal_index, colour in enumerate(round_colours):
                    node = len(tier) + goal_index
                    result.derivability.add(
                        "depth",
                        round_index,
                        colour,
                        tableau.quantities[node]["depth"],
                        (
                            problem,
                            decision.state.tableau.goals[goal_ids[goal_index]].address,
                            colour,
                        ),
                    )
    radius = next(
        (index for index, unique in enumerate(unique_on_diagonal) if unique), None
    )
    for subset in subsets:
        result.radius[(surface, subset)][radius] += 1
    symmetry = None
    if radius is None:
        # Never separated: is every tied rival the image of the chosen
        # candidate under an automorphism of the observation?
        candidates = tableau.candidates
        rivals = [
            index
            for index, colour in enumerate(final_colours)
            if colour == final_colours[chosen] and index != chosen
        ]
        symmetry = all(
            symmetric(tier, tableau, candidates[chosen], candidates[index])
            for index in rivals
        )
        for subset in subsets:
            result.symmetry[(surface, subset)][symmetry] += 1
    kinds = [action_kind(action) for action in decision.actions]
    result.rows.append(
        {
            "problem": problem,
            "surface": surface,
            "index": decision.index,
            "candidates": len(decision.actions),
            "kind": kinds[chosen],
            "same_kind": sum(1 for kind in kinds if kind == kinds[chosen]),
            "contested": decision.contested,
            "goals": len(tableau.labels),
            "radius": radius,
            "ties": tie_on_diagonal,
            "symmetric": symmetry,
        }
    )


def write_audit(result: AuditResult, directory: str | Path) -> None:
    out = Path(directory)
    out.mkdir(parents=True, exist_ok=True)
    (out / "summary.json").write_text(
        json.dumps(result.summary(), indent=1, sort_keys=True) + "\n", encoding="utf-8"
    )
    with (out / "decisions.jsonl").open("w", encoding="utf-8") as file:
        for row in result.rows:
            file.write(json.dumps(row, separators=(",", ":")) + "\n")


__all__ = ["AuditResult", "audit", "write_audit"]
