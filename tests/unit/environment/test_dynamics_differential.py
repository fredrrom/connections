"""The dynamics against a rebuild from scratch.

Random interactions apply enabled actions at any goal and undo live
applications, most of them out of order. After every transition each live
connection must still hold, and the state must equal a fresh state with the
live applications re-applied in the order they were made. The rebuild is a
valid oracle because the substitution depends only on the set of live
applications, removal keeps the bindings acyclic, and removal cannot make a
regular tableau irregular. Two things depend on order, and the rebuild
allows for both: a lemma can rest on a binding made after it, and leanCoP's
regularity check sees only the siblings open when a goal is acted on.
"""

from __future__ import annotations

import random
from dataclasses import dataclass

import pytest

from connections.constraints.term import TableauVariable
from connections.environment.actions import Action, ApplyAction
from connections.environment.dynamics import Dynamics
from connections.environment.rules import (
    Extension,
    Factorization,
    FactorizationMode,
    Reduction,
    RegularityMode,
    Rule,
    Start,
)
from connections.environment.state import State
from connections.environment.tableau import Tableau, TableauNode
from connections.syntax.formula import Atom, Function, Variable
from connections.problem.matrix import Clause, Literal, Matrix

FACTORIZATION_MODES: tuple[FactorizationMode, ...] = ("equal", "unify")
REGULARITY_MODES: tuple[RegularityMode, ...] = ("leancop", "path", "branch")

# Per mode combination: sequences per matrix and steps per sequence.
HAND_WRITTEN_SEQUENCES = 4
RANDOM_MATRICES = 10
RANDOM_SEQUENCES = 2
STEPS = 40
UNDO_RATE = 0.35
MAX_APPLICATIONS = 14


def lit(name: str, *args, neg: bool = False) -> Literal:
    return Literal(atom=Atom(name, args), polarity=not neg)


def f(term) -> Function:
    return Function("f", (term,))


U, V, W, X, Y, Z = (Variable(name) for name in "UVWXYZ")
a, b, c = Function("a"), Function("b"), Function("c")


HAND_WRITTEN = {
    # The witness of the old unsound undo: not valid, yet starting, extending
    # p(X) and q(X), then undoing the first extension let -p(a) close p(X).
    "old witness": Matrix(
        (
            Clause((lit("p", X), lit("q", X))),
            Clause((lit("p", b, neg=True), lit("r"))),
            Clause((lit("q", b, neg=True),)),
            Clause((lit("p", a, neg=True),)),
        )
    ),
    "factorization source reopens": Matrix(
        (
            Clause((lit("p", X), lit("q", X), lit("r", X))),
            Clause((lit("p", Y, neg=True), lit("q", Y))),
            Clause((lit("q", Z, neg=True), lit("p", Z))),
            Clause((lit("q", f(a), neg=True),)),
            Clause((lit("r", f(b), neg=True),)),
        )
    ),
    "equality factorization loses its binding": Matrix(
        (
            Clause((lit("p", a), lit("q", X), lit("p", X))),
            Clause((lit("p", a, neg=True),)),
            Clause((lit("q", a, neg=True),)),
        )
    ),
    "binding repeats a closed literal": Matrix(
        (
            Clause((lit("p", Z), lit("r", b))),
            Clause((lit("p", X, neg=True), lit("p", Y), lit("q", X))),
            Clause((lit("p", a, neg=True),)),
            Clause((lit("q", a, neg=True),)),
            Clause((lit("r", X, neg=True),)),
        )
    ),
    "connected literal repeats": Matrix(
        (
            Clause((lit("p"), lit("r"))),
            Clause((lit("p", neg=True), lit("q", X))),
            Clause((lit("p", neg=True), lit("q", c, neg=True))),
            Clause((lit("r", neg=True),)),
        )
    ),
    # Valid: chains of bindings through nested terms, with a choice of
    # which equation closes each branch.
    "chains": Matrix(
        (
            Clause((lit("p", X, Y), lit("q", Y))),
            Clause((lit("p", f(Z), Z, neg=True), lit("q", f(Z)))),
            Clause((lit("q", f(a), neg=True),)),
            Clause((lit("q", X, neg=True), lit("p", X, X))),
            Clause((lit("q", a, neg=True),)),
            Clause((lit("p", a, b, neg=True),)),
        )
    ),
    # Valid: transitivity, where reductions and factorizations compete
    # with extensions.
    "transitivity": Matrix(
        (
            Clause((lit("r", a, b),)),
            Clause((lit("r", b, c),)),
            Clause(
                (lit("r", X, Y, neg=True), lit("r", Y, Z, neg=True), lit("r", X, Z))
            ),
            Clause((lit("r", a, c, neg=True),)),
        )
    ),
    # Valid and ground: the four clauses over p and q.
    "ground": Matrix(
        (
            Clause((lit("p"), lit("q"))),
            Clause((lit("p", neg=True), lit("q"))),
            Clause((lit("p"), lit("q", neg=True))),
            Clause((lit("p", neg=True), lit("q", neg=True))),
        )
    ),
}


# -- random matrices ------------------------------------------------------------


def random_ground_matrix(rng: random.Random) -> Matrix:
    atoms = ("p", "q", "r", "s")
    clauses = [Clause(tuple(lit(rng.choice(atoms)) for _ in range(rng.randint(1, 3))))]
    for _ in range(rng.randint(3, 6)):
        clauses.append(
            Clause(
                tuple(
                    lit(rng.choice(atoms), neg=rng.random() < 0.6)
                    for _ in range(rng.randint(1, 3))
                )
            )
        )
    return Matrix(tuple(clauses))


def random_first_order_matrix(rng: random.Random) -> Matrix:
    predicates = (("p", 1), ("q", 1), ("r", 2))

    def term(depth: int):
        roll = rng.random()
        if roll < 0.45:
            return rng.choice((X, Y, Z))
        if roll < 0.8 or depth >= 2:
            return rng.choice((a, b))
        return f(term(depth + 1))

    def literal(neg: bool) -> Literal:
        name, arity = rng.choice(predicates)
        return lit(name, *(term(0) for _ in range(arity)), neg=neg)

    clauses = [Clause(tuple(literal(False) for _ in range(rng.randint(1, 2))))]
    for _ in range(rng.randint(3, 6)):
        clauses.append(
            Clause(tuple(literal(rng.random() < 0.6) for _ in range(rng.randint(1, 3))))
        )
    return Matrix(tuple(clauses))


# -- the oracle -----------------------------------------------------------------


def address_of(state: State, goal_id: int) -> tuple[int, ...]:
    return state.tableau.goals[goal_id].address


def goal_at(state: State, address: tuple[int, ...]) -> TableauNode | None:
    return next(
        (goal for goal in state.tableau.goals.values() if goal.address == address),
        None,
    )


def rule_signature(state: State, rule: Rule) -> tuple[object, ...]:
    if isinstance(rule, Start):
        return ("start", rule.clause_idx)
    if isinstance(rule, Extension):
        return ("extension", rule.clause_idx, rule.lit_idx)
    if isinstance(rule, Reduction):
        return ("reduction", address_of(state, rule.source_goal_id))
    return ("factorization", rule.mode, address_of(state, rule.source_goal_id))


def enabled(
    state: State,
    goal: TableauNode,
    factorization: FactorizationMode,
    regularity: RegularityMode,
) -> tuple[ApplyAction, ...]:
    return Dynamics.apply_actions(
        state, goal, factorization=factorization, regularity=regularity
    ).ordered()


def replayable(
    state: State,
    goal: TableauNode,
    factorization: FactorizationMode,
    regularity: RegularityMode,
) -> tuple[ApplyAction, ...]:
    """The actions the rebuild may re-apply at a goal.

    leanCoP's check is made when a goal is acted on, against the siblings
    open at that time. An out-of-order undo can reopen a sibling that was
    closed then, so the rebuild leaves that check out. The other modes keep
    every branch regular, which removal cannot break.
    """
    if regularity != "leancop":
        return enabled(state, goal, factorization, regularity)
    if goal.goal_id == state.tableau.root_goal_id:
        rules: tuple[Rule, ...] = Dynamics.start_rules_for(state)
    else:
        rules = (
            *Dynamics.factorization_rules_for(state, goal.goal_id, mode=factorization),
            *Dynamics.reduction_rules_for(state, goal.goal_id),
            *Dynamics.extension_rules_for(state, goal.goal_id),
        )
    return tuple(ApplyAction(goal.goal_id, rule) for rule in rules)


class ReplayError(AssertionError):
    pass


def rebuild(
    state: State, factorization: FactorizationMode, regularity: RegularityMode
) -> State:
    """A fresh state with the live applications re-applied in the order they
    were made, each matched by its goal's address and its rule.

    A factorization may wait for later applications: after an out-of-order
    undo, a lemma can rest on a binding that a later application took over,
    and a source can wait for such a lemma to close. Nothing else waits.
    """
    rebuilt = State(state.matrix, Tableau())
    applications = state.tableau.rule_applications
    pending = sorted(applications)
    while pending:
        for app_id in pending:
            app = applications[app_id]
            address = address_of(state, app.parent_goal_id)
            wanted = rule_signature(state, app.rule)
            goal = goal_at(rebuilt, address)
            assert goal is not None
            matches = [
                action
                for action in replayable(rebuilt, goal, factorization, regularity)
                if rule_signature(rebuilt, action.rule) == wanted
            ]
            if matches:
                break
            if not isinstance(app.rule, Factorization):
                raise ReplayError(
                    f"application {app_id} {wanted} at {address} is not "
                    f"enabled in the rebuild:\n{state.tableau}"
                )
        else:
            raise ReplayError(f"factorizations never enabled: {pending}")
        (action,) = matches
        Dynamics.transition(rebuilt, action)
        pending.remove(app_id)
    return rebuilt


def assert_connections_hold(state: State) -> None:
    """Each live connection is complementary, and each factorization equal,
    under the current substitution."""

    terms = state.constraints.terms
    for app in state.tableau.rule_applications.values():
        rule = app.rule
        goal = state.literal_context_at(app.parent_goal_id)
        if isinstance(rule, Extension):
            other = (rule.clause.literal(rule.lit_idx), rule.instance_id)
            holds = terms.complementary_literals
        elif isinstance(rule, Reduction):
            other = state.literal_context_at(rule.source_goal_id)
            holds = terms.complementary_literals
        elif isinstance(rule, Factorization):
            other = state.literal_context_at(rule.source_goal_id)
            holds = terms.equal_literals
        else:
            continue
        assert goal is not None and other is not None
        assert holds(
            goal[0], left_instance=goal[1], right=other[0], right_instance=other[1]
        ), (
            f"the connection at {address_of(state, app.parent_goal_id)} no "
            f"longer holds:\n{state.tableau}"
        )


def canonical(term: object, names: dict[object, str]) -> object:
    """A term with its variables named in order of first occurrence."""
    if isinstance(term, (TableauVariable, Variable)):
        return names.setdefault(term, f"V{len(names)}")
    if isinstance(term, Function):
        return (term.symbol, *(canonical(arg, names) for arg in term.args))
    raise TypeError(f"unexpected term: {term!r}")


def snapshot(
    state: State, factorization: FactorizationMode, regularity: RegularityMode
) -> dict[str, object]:
    """What the state means, independent of ids and of instance numbering."""

    tableau = state.tableau
    names: dict[object, str] = {}

    def instantiated(literal: Literal, instance: int | None) -> object:
        resolved = state.constraints.terms(literal, instance_id=instance)
        return (
            resolved.polarity,
            resolved.atom.symbol,
            *(canonical(arg, names) for arg in resolved.atom.args),
        )

    literals: dict[tuple[int, ...], object] = {}
    applications: dict[tuple[int, ...], object] = {}
    sources: dict[tuple[int, ...], object] = {}
    for goal in sorted(tableau.goals.values(), key=lambda goal: goal.address):
        context = tableau.literal_context_at(goal)
        if context is not None:
            literal, instance = context
            literals[goal.address] = instantiated(literal, instance)
        sources[goal.address] = sorted(
            (str(symbol), sorted(address_of(state, id_) for id_ in ids))
            for symbol, ids in goal.factorization_source_goal_ids_by_signed_symbol.items()
        )
        app_id = goal.applied_rule_application_id
        if app_id is None:
            continue
        rule = tableau.rule_applications[app_id].rule
        connected = (
            instantiated(rule.clause.literal(rule.lit_idx), rule.instance_id)
            if isinstance(rule, Extension)
            else None
        )
        applications[goal.address] = (rule_signature(state, rule), connected)
    return {
        "root closed": tableau.root.closed,
        "closed goals": sorted(
            goal.address for goal in tableau.goals.values() if goal.closed
        ),
        "fringe": [goal.address for goal in state.fringe],
        "applications": applications,
        "literals": literals,
        "factorization sources": sources,
        "enabled actions": {
            goal.address: [
                rule_signature(state, action.rule)
                for action in enabled(state, goal, factorization, regularity)
            ]
            for goal in state.fringe
        },
    }


def check(
    state: State, factorization: FactorizationMode, regularity: RegularityMode
) -> None:
    assert_connections_hold(state)
    rebuilt = rebuild(state, factorization, regularity)
    actual = snapshot(state, factorization, regularity)
    expected = snapshot(rebuilt, factorization, regularity)
    for key in expected:
        assert actual[key] == expected[key], (
            f"{key} differ from the rebuild:\n{state.tableau}"
        )


# -- random interactions ----------------------------------------------------------


@dataclass
class Stats:
    sequences: int = 0
    steps: int = 0
    undos: int = 0
    out_of_order_undos: int = 0
    closed_roots: int = 0


def random_action(
    state: State,
    rng: random.Random,
    factorization: FactorizationMode,
    regularity: RegularityMode,
) -> Action | None:
    applied = [
        goal
        for goal in state.tableau.goals.values()
        if goal.applied_rule_application_id is not None
    ]
    if applied and (
        rng.random() < UNDO_RATE
        or len(state.tableau.rule_applications) >= MAX_APPLICATIONS
    ):
        return Dynamics.get_undo(state, rng.choice(applied))
    actions = [
        action
        for goal in state.fringe
        for action in enabled(state, goal, factorization, regularity)
    ]
    if actions:
        return rng.choice(actions)
    if applied:
        return Dynamics.get_undo(state, rng.choice(applied))
    return None


def interact(
    matrix: Matrix,
    rng: random.Random,
    factorization: FactorizationMode,
    regularity: RegularityMode,
    stats: Stats,
) -> None:
    state = State(matrix, Tableau())
    stats.sequences += 1
    for _ in range(STEPS):
        action = random_action(state, rng, factorization, regularity)
        if action is None:
            return
        if not isinstance(action, ApplyAction):
            stats.undos += 1
            if action.step_id != max(state.tableau.rule_applications):
                stats.out_of_order_undos += 1
        Dynamics.transition(state, action)
        stats.steps += 1
        stats.closed_roots += state.tableau.root.closed
        check(state, factorization, regularity)


@pytest.mark.parametrize("regularity", REGULARITY_MODES)
@pytest.mark.parametrize("factorization", FACTORIZATION_MODES)
def test_random_interactions_match_the_rebuild(factorization, regularity):
    rng = random.Random(f"{factorization}/{regularity}")
    stats = Stats()
    for matrix in HAND_WRITTEN.values():
        for _ in range(HAND_WRITTEN_SEQUENCES):
            interact(matrix, rng, factorization, regularity, stats)
    for index in range(RANDOM_MATRICES):
        make = random_ground_matrix if index % 2 else random_first_order_matrix
        matrix = make(rng)
        for _ in range(RANDOM_SEQUENCES):
            interact(matrix, rng, factorization, regularity, stats)

    # The sequences exercise what the test is about.
    assert stats.out_of_order_undos > stats.undos // 3
    assert stats.closed_roots > 0


# -- scripted interactions --------------------------------------------------------

Step = tuple[tuple[int, ...], tuple[object, ...] | None]


def start(clause_idx: int) -> Step:
    return (), ("start", clause_idx)


def extend(address: tuple[int, ...], clause_idx: int, lit_idx: int = 0) -> Step:
    return address, ("extension", clause_idx, lit_idx)


def lemma(address: tuple[int, ...], source: tuple[int, ...]) -> Step:
    return address, ("factorization", "equal", source)


def undo(address: tuple[int, ...]) -> Step:
    return address, None


def play(
    matrix: Matrix,
    script: list[Step],
    factorization: FactorizationMode,
    regularity: RegularityMode,
) -> State:
    """Plays a script, checking after every step; stops at the first step
    that is not enabled."""

    state = State(matrix, Tableau())
    for address, signature in script:
        goal = goal_at(state, address)
        if goal is None:
            break
        if signature is None:
            action = Dynamics.get_undo(state, goal)
        elif goal.applied_rule_application_id is not None:
            break
        else:
            action = next(
                (
                    action
                    for action in enabled(state, goal, factorization, regularity)
                    if rule_signature(state, action.rule) == signature
                ),
                None,
            )
        if action is None:
            break
        Dynamics.transition(state, action)
        check(state, factorization, regularity)
    return state


modes = pytest.mark.parametrize(
    ("factorization", "regularity"),
    [(fact, reg) for fact in FACTORIZATION_MODES for reg in REGULARITY_MODES],
)


@modes
def test_the_old_witness_cannot_close(factorization, regularity):
    # Undoing p's extension leaves X = b with q's connection, so -p(a) can
    # no longer close p(X).
    script = [
        start(0),
        extend((0,), 1),
        extend((1,), 2),
        undo((0,)),
        extend((0,), 3),
    ]
    state = play(HAND_WRITTEN["old witness"], script, factorization, regularity)

    assert not state.tableau.root.closed


@modes
def test_a_lemma_may_rest_on_a_later_binding(factorization, regularity):
    # Undoing the extension that bound X to a leaves the lemma p(X) from
    # p(a) standing: the later extension of s(X) takes over the binding. The
    # rebuild has to apply the lemma after that extension.
    matrix = Matrix(
        (
            Clause((lit("q", X), lit("p", a), lit("p", X), lit("s", X))),
            Clause((lit("q", a, neg=True),)),
            Clause((lit("p", a, neg=True),)),
            Clause((lit("s", a, neg=True),)),
        )
    )
    script = [
        start(0),
        extend((0,), 1),
        extend((1,), 2),
        lemma((2,), (1,)),
        extend((3,), 3),
        undo((0,)),
    ]
    state = play(matrix, script, factorization, regularity)

    if factorization == "equal":
        lemma_goal = goal_at(state, (2,))
        assert lemma_goal is not None
        assert lemma_goal.applied_rule_application_id is not None


@modes
def test_an_undo_may_reopen_a_sibling_leancop_skipped(factorization, regularity):
    # p(Y) is closed when s(Y) binds Y to a, so leanCoP's check passes over
    # it when q(Y) is acted on. Undoing its closure reopens p(a) below
    # p(a): no order of applying the live applications reaches this state,
    # since one of the two extensions would see the open repetition.
    matrix = Matrix(
        (
            Clause((lit("p", a),)),
            Clause((lit("p", a, neg=True), lit("p", Y), lit("q", Y), lit("s", Y))),
            Clause((lit("p", Z, neg=True),)),
            Clause((lit("s", a, neg=True),)),
            Clause((lit("q", a, neg=True),)),
        )
    )
    script = [
        start(0),
        extend((0,), 1),
        extend((0, 0), 2),
        extend((0, 2), 3),
        extend((0, 1), 4),
        undo((0, 0)),
    ]
    state = play(matrix, script, factorization, regularity)

    if regularity == "leancop":
        q_goal = goal_at(state, (0, 1))
        assert q_goal is not None
        assert Dynamics.regularity_violation(state, q_goal) is not None


@modes
def test_an_undo_leaves_only_the_bindings_live_connections_need(
    factorization, regularity
):
    # -r(X,X) binds Z to Y, so closing p(Z) with -p(a) records Y = a. Once
    # -r(X,X) is undone, p(Z) needs only Z = a, but Y stays bound: r(Y,Z)
    # reads r(a,a) and can no longer be closed with -r(b,a).
    matrix = Matrix(
        (
            Clause((lit("r", Y, Z), lit("p", Z))),
            Clause((lit("r", X, X, neg=True),)),
            Clause((lit("p", a, neg=True),)),
            Clause((lit("r", b, a, neg=True),)),
        )
    )
    script = [start(0), extend((0,), 1), extend((1,), 2), undo((0,))]
    play(matrix, script, factorization, regularity)


@modes
def test_a_chronological_undo_after_an_out_of_order_one_stays_sound(
    factorization, regularity
):
    # Not valid: r = {(a,b)}, t = {(a,b)}, p = {b} and q = {a} satisfy every
    # clause. -r(W,W) binds Z to V, -t(U,U) records only U = V, and -p(a)
    # records V = a through Z. Undoing -r(W,W) re-solves -t(U,U) to Z = a
    # through V; undoing -p(a), the newest, then frees V and leaves
    # t(a,V) connected to -t(V,V). Closing r(V,a) with -r(b,a) binds V to
    # b, and the tableau closes.
    matrix = Matrix(
        (
            Clause((lit("r", V, Z), lit("t", Z, V), lit("p", Z), lit("q", V))),
            Clause((lit("r", W, W, neg=True),)),
            Clause((lit("t", U, U, neg=True),)),
            Clause((lit("p", a, neg=True),)),
            Clause((lit("q", b, neg=True),)),
            Clause((lit("r", b, a, neg=True),)),
        )
    )
    script = [
        start(0),
        extend((0,), 1),
        extend((1,), 2),
        extend((2,), 3),
        undo((0,)),
        undo((2,)),
        extend((0,), 5),
        extend((2,), 3),
        extend((3,), 4),
    ]
    state = play(matrix, script, factorization, regularity)

    assert not state.tableau.root.closed
