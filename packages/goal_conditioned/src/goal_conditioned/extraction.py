"""Extracted tasks: a closed sub-tableau of any state, as a task of its own.

A state that is not a closed tableau can contain a closed sub-tableau. Its
root goal's literal, as a unit clause, together with clauses for its rule
applications to use, is a matrix the sub-tableau proves: start with the
unit, then make the same rule applications. That matrix is the extracted
task, in one of two contexts:

- ``"matrix"``: the unit and the whole source matrix. Every choice of the
  replayed proof is then made among the same alternatives the search had,
  which is what makes it a training signal.
- ``"used"``: the unit and only the clauses the sub-tableau uses, the
  smallest task it proves. Its choices are mostly forced, so it suits
  analysis better than training.

Two conditions keep the extraction exact.

- Self-containment. Every reduction and factorisation in the sub-tableau
  must use a source inside it. A reduction against a literal above the root
  depends on a path the extracted task does not have, and a factorisation
  against a goal solved outside it depends on a lemma the extracted task
  does not have. By default such sub-tableaux are skipped; with
  ``with_units`` they are extracted with unit clauses for those sources
  (below).
- A start the start mode allows. Under ``"positive"`` start clauses are
  positive, so when the root literal is negative its predicate symbol's
  polarity is flipped throughout the extracted matrix. Renaming an atom by
  its negation preserves validity, and the flip preserves every connection
  and every regularity relation. Under ``"conjecture"`` the unit is the
  extracted matrix's only conjecture clause, so it is the start whatever its
  sign and nothing is flipped. In both modes the source matrix's clauses are
  axioms of the extracted task.

Units for outside sources. An extension into a unit clause closes a goal K
without children, as a reduction or a factorisation does, but only when the
unit's literal is complementary to K's. So:

- a reduction of K against a path literal S above the root becomes an
  extension into the unit {S}: K's literal is complementary to S's, so the
  unit holds the path literal itself, the assumption the branch made;
- a factorisation of K against a goal F solved outside the sub-tableau
  becomes an extension into the unit {~F}: K's literal is F's, so the unit
  holds the complement of F's literal, the lemma F's sub-tableau proved.

The units are axioms placed after every other clause, one per distinct
literal, and they are flipped with the rest of the matrix, which keeps them
complementary to the goals they close. Their literals are the clauses' own,
with the clauses' own variables, so each unit is universally closed: every
extension into it is a fresh instance, and two reductions against the same
path literal no longer have to agree on its variables.

The extraction never trusts the source tableau: it rebuilds the proof on the
extracted matrix through ``Dynamics``, step for step, and returns nothing
unless the rebuilt tableau closes. The variables of the extracted clauses are
the clauses' own, so the extracted task is the most general one the
sub-tableau proves; the source state's bindings are not carried over.

Only classical matrices are extracted for now: prefixed literals would need
their prefixes reset along with the variables.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal as TypingLiteral

from connections.environment.actions import ApplyAction
from connections.environment.dynamics import Dynamics
from connections.environment.rules import RegularityMode, Extension, Factorization, Reduction, Rule, Start
from connections.environment.state import State
from connections.environment.tableau import RuleApplication, Tableau
from connections.problem.matrix import Clause, Literal, Matrix


@dataclass(frozen=True, slots=True)
class ExtractedTask:
    """A task reached by a search, with a closed tableau that proves it.

    ``source_goal_id`` is the root of the sub-tableau in the source state,
    and ``source_application_ids`` are the sub-tableau's rule applications
    there. ``key`` is content identity -- the extracted matrix's digest and
    the shape of its proof -- so the same reached task found twice, in one
    search or in two, is recognised. ``unit_clause_ids`` are the indices of
    the unit clauses added for outside sources, empty unless the sub-tableau
    was extracted with units.
    """

    matrix: Matrix
    closed_state: State
    source_goal_id: int
    key: str
    source_application_ids: frozenset[int] = frozenset()
    unit_clause_ids: frozenset[int] = frozenset()

    @property
    def size(self) -> int:
        """Rule applications of the proof, the start included."""

        return len(self.closed_state.tableau.rule_applications)


def closed_subtableau_roots(state: State) -> tuple[int, ...]:
    """Goals below the root whose closed sub-tableau begins with an extension.

    A goal closed by a reduction or a factorisation has a one-step
    sub-tableau whose source lies outside it, so it is never extracted.
    """

    tableau = state.tableau
    roots: list[int] = []
    for goal_id, goal in tableau.goals.items():
        if goal_id == tableau.root_goal_id or not goal.closed:
            continue
        application_id = goal.applied_rule_application_id
        if application_id is None:
            continue
        if isinstance(tableau.rule_applications[application_id].rule, Extension):
            roots.append(goal_id)
    return tuple(sorted(roots))


def is_self_contained(state: State, goal_id: int) -> bool:
    """Whether every reduction and factorisation under ``goal_id`` stays inside.

    That is, whether each uses a source goal of the sub-tableau rooted at
    ``goal_id``, which must be a goal of the state. Closedness and size are
    not considered.
    """

    goal_ids, application_ids = _subtree(state, goal_id)
    applications = [state.tableau.rule_applications[app_id] for app_id in application_ids]
    return not _outside(applications, goal_ids)


Context = TypingLiteral["matrix", "used"]
StartMode = TypingLiteral["positive", "conjecture"]


def extract_task(
    state: State,
    goal_id: int,
    *,
    context: Context = "matrix",
    min_applications: int = 1,
    start: StartMode = "positive",
    with_units: bool = False,
    regularity: RegularityMode = "leancop",
) -> ExtractedTask | None:
    """The task the closed sub-tableau at ``goal_id`` proves, if it extracts.

    ``min_applications`` counts the sub-tableau's own rule applications,
    excluding the start the extracted proof adds. ``start`` is the start
    mode of the agents that will replay the task: only ``"positive"`` flips
    a negative root literal. ``with_units`` extracts a sub-tableau that is
    not self-contained by adding unit clauses for the outside literals it
    uses. ``regularity`` is the mode the source was searched under; the
    rebuild admits only what that mode admits. ``None`` means the
    sub-tableau is open, too small, not self-contained (without
    ``with_units``), non-classical, or did not rebuild.
    """

    tableau = state.tableau
    goal = tableau.goals.get(goal_id)
    if goal is None or goal_id == tableau.root_goal_id or not goal.closed:
        return None
    if state.matrix.logic != "classical":
        return None
    root_literal = state.source_literal_at(goal_id)
    if root_literal is None:
        return None

    goal_ids, application_ids = _subtree(state, goal_id)
    if len(application_ids) < min_applications:
        return None
    applications = [tableau.rule_applications[app_id] for app_id in application_ids]
    outside = _outside(applications, goal_ids)
    if outside and not with_units:
        return None

    clause_index: dict[int, int] = {}
    source_clauses: list[Clause] = []
    if context == "matrix":
        source_clauses = list(state.matrix.clauses)
        clause_index = {index: index + 1 for index in range(len(source_clauses))}
    for application in applications:
        rule = application.rule
        if isinstance(rule, Extension):
            if rule.clause_idx is None:
                return None
            if rule.clause_idx not in clause_index:
                clause_index[rule.clause_idx] = len(source_clauses) + 1
                source_clauses.append(rule.clause)

    # Units follow every other clause, so the indices above stay as they are.
    unit_literals: list[Literal] = []
    unit_of: dict[int, int] = {}
    for application in outside:
        rule = application.rule
        if not isinstance(rule, (Reduction, Factorization)):
            return None
        source_literal = state.source_literal_at(rule.source_goal_id)
        if source_literal is None:
            return None
        literal = (
            source_literal if isinstance(rule, Reduction) else _complement(source_literal)
        )
        if literal not in unit_literals:
            unit_literals.append(literal)
        unit_of[application.rule_application_id] = (
            1 + len(source_clauses) + unit_literals.index(literal)
        )

    flip = None
    if start == "positive" and not root_literal.polarity:
        if root_literal.atom.symbol == "=":
            return None
        flip = (root_literal.atom.symbol, len(root_literal.atom.args))
    clauses = [Clause((_flipped(root_literal, flip),), role="conjecture")]
    clauses.extend(
        Clause(
            tuple(_flipped(literal, flip) for literal in clause.literals),
            role="axiom",
            free_variables=clause.free_variables,
        )
        for clause in source_clauses
    )
    clauses.extend(
        Clause((_flipped(literal, flip),), role="axiom") for literal in unit_literals
    )
    matrix = Matrix(
        tuple(clauses),
        logic=state.matrix.logic,
        domain=state.matrix.domain,
        source_has_conjecture=False,
    )

    closed = _rebuild(
        goal_id, applications, matrix, clause_index, unit_of, start, regularity
    )
    if closed is None:
        return None
    rebuilt, signature = closed
    return ExtractedTask(
        matrix=matrix,
        closed_state=rebuilt,
        source_goal_id=goal_id,
        key=f"{matrix.digest()}:{signature}",
        source_application_ids=frozenset(application_ids),
        unit_clause_ids=frozenset(
            range(1 + len(source_clauses), len(matrix.clauses))
        ),
    )


def _subtree(state: State, goal_id: int) -> tuple[frozenset[int], tuple[int, ...]]:
    """The goals and rule applications of the sub-tableau, in creation order."""

    tableau = state.tableau
    goal_ids: set[int] = set()
    application_ids: list[int] = []
    stack = [goal_id]
    while stack:
        current = stack.pop()
        goal_ids.add(current)
        application_id = tableau.goals[current].applied_rule_application_id
        if application_id is None:
            continue
        application_ids.append(application_id)
        stack.extend(tableau.rule_applications[application_id].child_goal_ids)
    # Creation order respects every dependency: a rule application's parent
    # goal, and a factorisation's solved source, existed before it did.
    return frozenset(goal_ids), tuple(sorted(application_ids))


def _outside(
    applications: list[RuleApplication], goal_ids: frozenset[int]
) -> list[RuleApplication]:
    """The reductions and factorisations whose source is not one of ``goal_ids``."""

    return [
        application
        for application in applications
        if isinstance(application.rule, (Reduction, Factorization))
        and application.rule.source_goal_id not in goal_ids
    ]


def _rebuild(
    goal_id: int,
    applications: list[RuleApplication],
    matrix: Matrix,
    clause_index: dict[int, int],
    unit_of: dict[int, int],
    start: StartMode,
    regularity: RegularityMode,
) -> tuple[State, str] | None:
    rebuilt = State(matrix=matrix, tableau=Tableau())
    root = rebuilt.tableau.root
    start_action = next(
        (
            action
            for action in Dynamics.apply_actions(rebuilt, root, start=start).start
            if action.rule.clause_idx == 0
        ),
        None,
    )
    if start_action is None:
        return None
    Dynamics.transition(rebuilt, start_action)
    start_id = rebuilt.tableau.root.applied_rule_application_id
    if start_id is None:
        return None
    start_application = rebuilt.tableau.rule_applications[start_id]
    goal_map = {goal_id: start_application.child_goal_ids[0]}
    signature: list[str] = []

    for application in applications:
        rule = application.rule
        target_id = goal_map.get(application.parent_goal_id)
        if target_id is None:
            return None
        target = rebuilt.tableau.goals[target_id]
        mode = rule.mode if isinstance(rule, Factorization) else "unify"
        candidates = Dynamics.apply_actions(
            rebuilt, target, factorization=mode, regularity=regularity
        )
        unit = unit_of.get(application.rule_application_id)
        action = next(
            (
                candidate
                for candidate in candidates.ordered()
                if _matches(candidate, rule, clause_index, goal_map, unit)
            ),
            None,
        )
        if action is None:
            return None
        signature.append(_describe(action, rebuilt))
        Dynamics.transition(rebuilt, action)
        installed_id = rebuilt.tableau.goals[target_id].applied_rule_application_id
        if installed_id is None:
            return None
        installed = rebuilt.tableau.rule_applications[installed_id]
        if len(installed.child_goal_ids) != len(application.child_goal_ids):
            return None
        goal_map.update(zip(application.child_goal_ids, installed.child_goal_ids))

    if not rebuilt.tableau.root.closed:
        return None
    return rebuilt, ";".join(signature)


def _matches(
    action: ApplyAction,
    rule: Rule,
    clause_index: dict[int, int],
    goal_map: dict[int, int],
    unit: int | None,
) -> bool:
    candidate = action.rule
    if unit is not None:
        # A reduction or factorisation with an outside source: the extension
        # into the unit clause added for that source.
        return (
            isinstance(candidate, Extension)
            and candidate.clause_idx == unit
            and candidate.lit_idx == 0
        )
    if isinstance(rule, Extension) and isinstance(candidate, Extension):
        return (
            rule.clause_idx is not None
            and candidate.clause_idx == clause_index.get(rule.clause_idx)
            and candidate.lit_idx == rule.lit_idx
        )
    if isinstance(rule, Reduction) and isinstance(candidate, Reduction):
        return candidate.source_goal_id == goal_map.get(rule.source_goal_id)
    if isinstance(rule, Factorization) and isinstance(candidate, Factorization):
        return candidate.mode == rule.mode and (
            candidate.source_goal_id == goal_map.get(rule.source_goal_id)
        )
    return False


def _describe(action: ApplyAction, state: State) -> str:
    rule = action.rule
    if isinstance(rule, Extension):
        return f"e{rule.clause_idx}.{rule.lit_idx}"
    if isinstance(rule, Start):
        return f"s{rule.clause_idx}"
    source = state.tableau.goals[rule.source_goal_id].address
    kind = "r" if isinstance(rule, Reduction) else "f"
    return f"{kind}{source}"


def _complement(literal: Literal) -> Literal:
    return Literal(atom=literal.atom, prefix=literal.prefix, polarity=not literal.polarity)


def _flipped(literal: Literal, flip: tuple[str, int] | None) -> Literal:
    if flip is None or (literal.atom.symbol, len(literal.atom.args)) != flip:
        return literal
    return _complement(literal)


__all__ = [
    "Context",
    "ExtractedTask",
    "StartMode",
    "closed_subtableau_roots",
    "extract_task",
    "is_self_contained",
]
