"""The decision store, the graph variants and the mirrored refinement."""

from __future__ import annotations

from pathlib import Path

import pytest

from connections.environment.state import State
from connections.environment.tableau import Tableau
from connections.interaction.run import Problem
from connections.syntax.formula import Atom, Function, Variable
from connections.problem.matrix import Clause, Literal, Matrix
from imitation.profile import profile
from imitation.representation.matrix import matrix_graph

from scorer.audit import audit
from scorer.decisions import (
    Decision,
    ProofRecord,
    Store,
    checksum,
    find_proof,
    proof_steps,
    read_store,
    replay,
    replay_summary,
    write_store,
)
from scorer.graphs import CURRENT, M0, matrix_tier, tableau_tier
from scorer.symmetry import symmetric
from scorer.invariance import (
    TRANSFORMS,
    InvarianceResult,
    check,
    current_network,
    identity,
    swap_arguments,
    transform,
)
from scorer.refinement import CURRENT_NETWORK, M0_NETWORK, Mirror, Refiner
from scorer.surfaces import SURFACES

REPO_ROOT = Path(__file__).resolve().parents[3]
EXAMPLES = REPO_ROOT / "examples"
PROFILE = profile(["cut", "comp(7)"])


def _proof(name: str):
    closed, steps, _ = find_proof(
        Problem(EXAMPLES / name), PROFILE, step_limit=1000, timeout_seconds=None
    )
    assert closed is not None, f"{name} must be proved within the budget"
    return closed, steps


def _fresh(matrix: Matrix) -> State:
    return State(matrix=matrix, tableau=Tableau())


def test_replay_reproduces_the_proof_on_every_surface() -> None:
    closed, _ = _proof("transitivity.p")
    steps = proof_steps(closed)
    assert steps[0][1] == "start"
    for surface in SURFACES:
        seen: list[Decision] = []
        trace = replay(
            _fresh(closed.matrix), steps, surface, PROFILE.options, seen.append
        )
        assert len(trace) == len(seen)
        assert all(d.actions[d.chosen_index] is not None for d in seen)
        again = replay(_fresh(closed.matrix), steps, surface, PROFILE.options)
        assert checksum(trace) == checksum(again)


def test_all_actions_shows_at_least_as_many_candidates_as_id() -> None:
    closed, _ = _proof("transitivity.p")
    steps = proof_steps(closed)
    counts: dict[str, dict[int, int]] = {}
    for surface in ("id", "all"):
        shown: dict[int, int] = {}
        replay(
            _fresh(closed.matrix),
            steps,
            surface,
            PROFILE.options,
            lambda d, shown=shown: shown.__setitem__(d.step_index, len(d.actions)),
        )
        counts[surface] = shown
    for step, count in counts["id"].items():
        assert counts["all"][step] >= count


def test_store_round_trips(tmp_path: Path) -> None:
    closed, search_steps = _proof("transitivity.p")
    steps = proof_steps(closed)
    replays = replay_summary(lambda: _fresh(closed.matrix), steps, PROFILE.options)
    record = ProofRecord(
        problem="transitivity.p",
        split="train",
        search_steps=search_steps,
        elapsed_seconds=0.0,
        steps=steps,
        replays=replays,
    )
    write_store(
        tmp_path,
        {"corpus_root": str(EXAMPLES), "settings": list(PROFILE.settings)},
        [record],
    )
    store = read_store(tmp_path)
    assert store.records == (record,)
    assert [r.problem for r in store.proofs()] == ["transitivity.p"]


def test_current_variant_matches_imitations_graph() -> None:
    closed, _ = _proof("transitivity.p")
    matrix = closed.matrix
    ours = matrix_tier(matrix, CURRENT)
    theirs = matrix_graph(matrix, matrix.positive_clauses)
    for node_type, rows in theirs.nodes.items():
        assert ours.types.count(node_type) == len(rows)
    assert len(ours.edges["arg"]) == len(theirs.edges["arg_term"]) + len(
        theirs.edges["arg_var"]
    )
    assert len(ours.edges["head"]) == len(theirs.edges["sym"])
    for name in ("contains", "atom", "lit_sym", "complement"):
        assert len(ours.edges[name]) == len(theirs.edges[name])


def _matrix(*clauses: tuple[Literal, ...]) -> Matrix:
    return Matrix(tuple(Clause(literals) for literals in clauses))


def _colours_after(
    matrix: Matrix, mirror: Mirror, rounds: int
) -> tuple[list[int], list[str]]:
    tier = matrix_tier(matrix, M0)
    return Refiner(mirror).matrix_colours(tier, rounds)[-1], tier.types


def test_additive_positions_cannot_tell_argument_order() -> None:
    # q(a) tells a from b; without it a and b are interchangeable and the
    # two clauses are truly symmetric.
    a, b = Function("a"), Function("b")
    swapped = _matrix(
        (Literal(Atom("p", (Function("f", (a, b)),))),),
        (Literal(Atom("p", (Function("f", (b, a)),))),),
        (Literal(Atom("q", (a,))),),
    )
    for mirror, separated in ((CURRENT_NETWORK, False), (M0_NETWORK, True)):
        colours, types = _colours_after(swapped, mirror, 6)
        clauses = [colours[i] for i, t in enumerate(types) if t == "clause"]
        assert (clauses[0] != clauses[1]) is separated


def test_mean_cannot_count_what_sum_can() -> None:
    def literals(*names: str) -> tuple[Literal, ...]:
        return tuple(
            Literal(Atom(symbol, (Variable(name),)))
            for name in names
            for symbol in ("p", "q")
        )

    small_and_large = _matrix(literals("X"), literals("Y", "Z"))
    for aggregation, separated in (("mean", False), ("sum", True)):
        mirror = Mirror(name=aggregation, aggregation=aggregation, position="exact")
        colours, types = _colours_after(small_and_large, mirror, 4)
        clauses = [colours[i] for i, t in enumerate(types) if t == "clause"]
        assert (clauses[0] != clauses[1]) is separated


def test_audit_runs_on_a_small_store(tmp_path: Path) -> None:
    closed, search_steps = _proof("transitivity.p")
    steps = proof_steps(closed)
    record = ProofRecord(
        problem="transitivity.p",
        split="train",
        search_steps=search_steps,
        elapsed_seconds=0.0,
        steps=steps,
        replays=replay_summary(lambda: _fresh(closed.matrix), steps, PROFILE.options),
    )
    store = Store(
        meta={"corpus_root": str(EXAMPLES), "settings": list(PROFILE.settings)},
        records=(record,),
    )
    result = audit(store, M0, M0_NETWORK, surfaces=SURFACES, rounds=3)
    summary = result.summary()
    assert result.problems == 1
    assert set(summary["grid"]) <= set(SURFACES)
    assert "clause_size" in summary["derivability"]
    for row in result.rows:
        assert len(row["ties"]) == 4


@pytest.mark.parametrize("name", ["socrates.p", "transitivity.p"])
def test_examples_replay_without_error(name: str) -> None:
    closed, _ = _proof(name)
    summary = replay_summary(
        lambda: _fresh(closed.matrix), proof_steps(closed), PROFILE.options
    )
    assert all("error" not in entry for entry in summary.values()), summary


@pytest.mark.parametrize("name", TRANSFORMS)
def test_renaming_and_reordering_change_no_colour_and_no_score(name: str) -> None:
    closed, _ = _proof("transitivity.p")
    steps = proof_steps(closed)
    result = InvarianceResult()
    check(
        closed.matrix,
        steps,
        transform(closed.matrix, name, seed=3),
        PROFILE.options,
        spec=CURRENT,
        refiner=Refiner(CURRENT_NETWORK),
        rounds=3,
        start=PROFILE.options.start,
        score=current_network(0, PROFILE.options.start),
        result=result,
    )
    assert result.decisions > 0
    assert result.colour_mismatches == 0
    assert result.max_score_difference < 1e-5


SWAPPABLE = (
    "fof(a1, axiom, ![X,Y] : (p(f(X,Y)) => q(X))).\n"
    "fof(a2, axiom, ![X,Y] : (p(f(Y,X)) => r(X))).\n"
    "fof(a3, axiom, p(f(a,b))).\n"
    "fof(a4, axiom, q(b) => q(a)).\n"
    "fof(goal, conjecture, q(a)).\n"
)


def test_argument_swap_is_seen_with_exact_positions(tmp_path: Path) -> None:
    # Added positions still reach a term by the round trip through an
    # argument that has one parent, so they may see the swap too, but never
    # where exact positions do not: exact refinement is the finer one.
    path = tmp_path / "swap.p"
    path.write_text(SWAPPABLE, encoding="utf-8")
    closed, _, _ = find_proof(
        Problem(path), PROFILE, step_limit=1000, timeout_seconds=None
    )
    assert closed is not None
    steps = proof_steps(closed)
    swapped = identity(swap_arguments(closed.matrix, "f"), "swap")
    changed = {}
    for mirror in (CURRENT_NETWORK, M0_NETWORK):
        result = InvarianceResult()
        check(
            closed.matrix,
            steps,
            swapped,
            PROFILE.options,
            spec=M0,
            refiner=Refiner(mirror),
            rounds=4,
            start=PROFILE.options.start,
            score=None,
            result=result,
        )
        changed[mirror.name] = result.colour_mismatches
    assert changed[M0_NETWORK.name] > 0
    assert changed[CURRENT_NETWORK.name] <= changed[M0_NETWORK.name]


def _first_decision(tmp_path: Path, text: str):
    path = tmp_path / "sym.p"
    path.write_text(text, encoding="utf-8")
    closed, _, _ = find_proof(
        Problem(path), PROFILE, step_limit=1000, timeout_seconds=None
    )
    assert closed is not None
    tier = matrix_tier(closed.matrix, M0)
    found = []

    def visit(decision: Decision) -> None:
        if decision.index == 0:
            found.append(tableau_tier(decision.state, tier, M0, decision.actions))

    replay(_fresh(closed.matrix), proof_steps(closed), "id", PROFILE.options, visit)
    return tier, found[0]


def test_symmetric_extensions_are_recognised(tmp_path: Path) -> None:
    # The matrix is leanCoP's: the conjecture p(X) is the start clause and
    # the axioms are negated, so the first decision is the extension into
    # -p(a) or -p(b), which are interchangeable until q(a) tells a from b.
    text = "fof(a1, axiom, p(a)).\nfof(a2, axiom, p(b)).\nfof(c, conjecture, ?[X] : p(X)).\n"
    tier, tableau = _first_decision(tmp_path, text)
    assert [c[0] for c in tableau.candidates] == ["extension", "extension"]
    assert symmetric(tier, tableau, *tableau.candidates)
    tier, tableau = _first_decision(tmp_path, text + "fof(a3, axiom, q(a)).\n")
    assert [c[0] for c in tableau.candidates] == ["extension", "extension"]
    assert not symmetric(tier, tableau, *tableau.candidates)
