from __future__ import annotations

from collections.abc import Callable
from typing import TypeVar

from connections.problem.matrix import Clause, Literal
from connections.constraints import FreeVariableReference
from connections.environment.actions import Action, ApplyAction, ApplyActions, UndoAction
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
from connections.problem.matrix import Matrix
from connections.environment.tableau import TableauNode
from connections.trace_logging import trace, trace_logger

RuleT = TypeVar("RuleT", bound=Rule)

# Owns the bindings of a candidate while regularity checks try it out.
_TENTATIVE_OWNER = -1


def start_clause_ids(matrix: Matrix, start: str) -> tuple[int, ...]:
    """The clause ids a start mode selects from the matrix's role indexes."""
    if start == "conjecture":
        return matrix.conjecture_clauses or matrix.positive_clauses
    return matrix.positive_clauses


class Dynamics:
    @staticmethod
    def apply_actions(
        state: State,
        goal: TableauNode,
        *,
        factorization: FactorizationMode = "unify",
        start: str = "positive",
        depth_limit: int | None = None,
        regularity: RegularityMode = "leancop",
    ) -> ApplyActions:
        """The admissible actions at a goal; a query with options.

        ``depth_limit`` is leanCoP's path limit, an option like ``start`` and
        ``factorization``: at the limit, extension candidates whose clause is
        not ground are withheld, and the withheld ones whose terms unify are
        reported in ``path_limit_hits`` at their positions in the candidate
        order. ``regularity`` selects how regularity is enforced; the modes
        are described at ``RegularityMode``.
        """
        actions = Dynamics._leancop_actions(
            state,
            goal,
            factorization=factorization,
            start=start,
            depth_limit=depth_limit,
        )
        if regularity == "leancop":
            return actions
        return Dynamics._keep_regular(state, goal, actions, regularity)

    @staticmethod
    def _leancop_actions(
        state: State,
        goal: TableauNode,
        *,
        factorization: FactorizationMode,
        start: str,
        depth_limit: int | None,
    ) -> ApplyActions:
        if goal.closed:
            return ApplyActions()
        regularity_violation = Dynamics.regularity_violation(state, goal)
        if regularity_violation is not None:
            trace(trace_logger, "regularity")
            return ApplyActions()
        if goal.goal_id == state.tableau.root_goal_id:
            return ApplyActions(
                start=Dynamics._apply_actions(
                    goal.goal_id, Dynamics.start_rules_for(state, start)
                )
            )
        if depth_limit is not None and goal.depth + 1 >= depth_limit:
            extension, path_limit_hits = Dynamics._gated_extension_actions(
                state, goal.goal_id
            )
        else:
            extension = Dynamics._apply_actions(
                goal.goal_id, Dynamics.extension_rules_for(state, goal.goal_id)
            )
            path_limit_hits = ()
        return ApplyActions(
            factorization=Dynamics._apply_actions(
                goal.goal_id,
                Dynamics.factorization_rules_for(
                    state, goal.goal_id, mode=factorization
                ),
            ),
            reduction=Dynamics._apply_actions(
                goal.goal_id, Dynamics.reduction_rules_for(state, goal.goal_id)
            ),
            extension=extension,
            path_limit_hits=path_limit_hits,
        )

    @staticmethod
    def _keep_regular(
        state: State,
        goal: TableauNode,
        actions: ApplyActions,
        mode: RegularityMode,
    ) -> ApplyActions:
        """The actions whose application leaves no new repeated literal.

        The tableau is assumed regular in ``mode`` already, so a candidate is
        rejected only for a repetition it creates: a literal it adds that
        equals one above it on its branch, or an existing pair of literals
        on a branch that its bindings make equal.
        """
        pairs = Dynamics._branch_pairs(state, mode)

        def regular(action: ApplyAction) -> bool:
            return Dynamics._stays_regular(state, goal, action.rule, mode, pairs)

        kept = [regular(action) for action in actions.extension]
        # Path-limit hits sit at positions in the extension list.
        kept_before = [0]
        for flag in kept:
            kept_before.append(kept_before[-1] + flag)
        return ApplyActions(
            start=tuple(action for action in actions.start if regular(action)),
            factorization=tuple(
                action for action in actions.factorization if regular(action)
            ),
            reduction=tuple(action for action in actions.reduction if regular(action)),
            extension=tuple(
                action for action, flag in zip(actions.extension, kept) if flag
            ),
            path_limit_hits=tuple(
                kept_before[min(position, len(kept))]
                for position in actions.path_limit_hits
            ),
        )

    @staticmethod
    def _stays_regular(
        state: State,
        goal: TableauNode,
        rule: Rule,
        mode: RegularityMode,
        pairs: tuple[tuple[Literal, int | None, int], ...],
    ) -> bool:
        added = Dynamics._added_branch_literals(state, goal, rule, mode)
        delta = rule.constraint_delta
        binds = bool(delta.term_bindings or delta.prefix_equations)
        if not added and not binds:
            return True
        state.constraints.commit(delta, owner_app_id=_TENTATIVE_OWNER)
        try:
            for literal, instance, ancestor_ids in added:
                if any(
                    Dynamics._equal_to_goal(state, literal, instance, ancestor_id)
                    for ancestor_id in ancestor_ids
                ):
                    return False
            repeated = (
                [
                    pair
                    for pair in pairs
                    if Dynamics._equal_to_goal(state, pair[0], pair[1], pair[2])
                ]
                if binds
                else []
            )
        finally:
            state.constraints.rollback_owned_by((_TENTATIVE_OWNER,))
        # A pair that already repeated is not this rule's doing.
        return all(
            Dynamics._equal_to_goal(state, literal, instance, ancestor_id)
            for literal, instance, ancestor_id in repeated
        )

    @staticmethod
    def _added_branch_literals(
        state: State, goal: TableauNode, rule: Rule, mode: RegularityMode
    ) -> list[tuple[Literal, int | None, tuple[int, ...]]]:
        """The literals a rule adds below a goal, each with its ancestors of
        the same sign and predicate. Only an extension adds literals with
        ancestors: a start adds them below the root, a reduction or a
        factorization adds none. The connected literal counts in "branch"
        mode."""

        if not isinstance(rule, Extension):
            return []
        added = []
        for index in range(rule.clause.literal_count):
            if index == rule.lit_idx and mode != "branch":
                continue
            literal = rule.clause.literal(index)
            ancestor_ids = Dynamics._same_literal_ancestors(
                state, goal.goal_id, literal, include_goal=True
            )
            if ancestor_ids:
                added.append((literal, rule.instance_id, ancestor_ids))
        return added

    @staticmethod
    def _branch_pairs(
        state: State, mode: RegularityMode
    ) -> tuple[tuple[Literal, int | None, int], ...]:
        """Literal and ancestor-goal pairs on the branches of the tableau that
        a binding could make equal: same sign and predicate, not both ground.
        In "branch" mode the connected literals of extensions are included."""

        classical = state.matrix.logic == "classical"
        pairs: list[tuple[Literal, int | None, int]] = []

        def add(literal: Literal, instance: int | None, ancestor_ids) -> None:
            for ancestor_id in ancestor_ids:
                ancestor = state.literal_context_at(ancestor_id)
                if ancestor is None:
                    continue
                if classical and literal.is_ground and ancestor[0].is_ground:
                    continue
                pairs.append((literal, instance, ancestor_id))

        for goal_id in state.tableau.goals:
            context = state.literal_context_at(goal_id)
            if context is not None:
                literal, instance = context
                add(
                    literal,
                    instance,
                    state.path_goal_ids_for(goal_id, literal.signed_symbol),
                )
        if mode == "branch":
            for application in state.tableau.rule_applications.values():
                rule = application.rule
                if isinstance(rule, Extension):
                    literal = rule.clause.literal(rule.lit_idx)
                    add(
                        literal,
                        rule.instance_id,
                        Dynamics._same_literal_ancestors(
                            state,
                            application.parent_goal_id,
                            literal,
                            include_goal=True,
                        ),
                    )
        return tuple(pairs)

    @staticmethod
    def _same_literal_ancestors(
        state: State, goal_id: int, literal: Literal, *, include_goal: bool
    ) -> tuple[int, ...]:
        ancestor_ids = state.path_goal_ids_for(goal_id, literal.signed_symbol)
        own = state.source_literal_at(goal_id)
        if include_goal and own is not None and own.signed_symbol == literal.signed_symbol:
            return (goal_id, *ancestor_ids)
        return ancestor_ids

    @staticmethod
    def _equal_to_goal(
        state: State, literal: Literal, instance: int | None, goal_id: int
    ) -> bool:
        context = state.literal_context_at(goal_id)
        if context is None:
            return False
        other, other_instance = context
        if state.matrix.logic == "classical" and literal.is_ground and other.is_ground:
            return literal.atom == other.atom
        return state.constraints.satisfied_literals(
            literal,
            left_instance=instance,
            right=other,
            right_instance=other_instance,
            logic=state.matrix.logic,
            domain=state.matrix.domain,
        )

    @staticmethod
    def _gated_extension_actions(
        state: State, goal_id: int
    ) -> tuple[tuple[ApplyAction[Extension], ...], tuple[int, ...]]:
        """Extension actions at the depth limit: ground clauses only.

        Withheld candidates are not built at all -- leanCoP only checks
        whether their terms unify, which is what decides if the limit was
        actually hit.
        """
        goal = state.tableau.goals[goal_id]
        if goal.clause_idx is None or goal.literal_index is None:
            return (), ()
        kept: list[ApplyAction[Extension]] = []
        path_limit_hits: list[int] = []
        for clause_idx, lit_idx in state.matrix.complements(
            goal.clause_idx, goal.literal_index
        ):
            instance_id = state.fresh_instance_id()
            if not state.matrix.clauses[clause_idx].is_ground:
                if Dynamics.extension_terms_unify_for_position(
                    state, goal_id, clause_idx, lit_idx, instance_id=instance_id
                ):
                    path_limit_hits.append(len(kept))
                continue
            action = Dynamics.extension_action_for_position(
                state, goal_id, clause_idx, lit_idx, instance_id=instance_id
            )
            if action is not None:
                kept.append(action)
        return tuple(kept), tuple(path_limit_hits)

    @staticmethod
    def start_rules_for(state: State, start: str = "positive") -> tuple[Start, ...]:
        """Start rules for the requested subset, like factorization a query option.

        "conjecture" falls back to the positive clauses when the matrix has no
        conjecture-role clauses, matching leanCoP. Legality of each start is
        checked here regardless of the subset asked for.
        """
        rules: list[Start] = []
        for idx in start_clause_ids(state.matrix, start):
            clause = state.matrix.clauses[idx]
            instance_id = state.fresh_instance_id()
            delta = state.constraints.delta_for_free_variables(
                ()
                if not clause.free_variables
                else Dynamics._free_variable_refs(clause, instance_id),
                logic=state.matrix.logic,
                domain=state.matrix.domain,
            )
            if delta is None:
                continue
            rules.append(
                Start(
                    clause=clause,
                    constraint_delta=delta,
                    clause_idx=idx,
                    instance_id=instance_id,
                )
            )
        return tuple(rules)

    @staticmethod
    def factorization_rules_for(
        state: State, goal_id: int, *, mode: FactorizationMode = "unify"
    ) -> tuple[Factorization, ...]:
        target_context = state.literal_context_at(goal_id)
        if target_context is None:
            return ()
        literal, literal_instance = target_context
        sources = state.current_path_factorization_source_goal_ids_for(
            goal_id, literal.signed_symbol
        )
        if not sources:
            return ()

        def make_rule(
            source_id: int,
            source_literal: Literal,
            source_instance: int | None,
            target_literal: Literal,
            target_instance: int | None,
        ) -> Factorization | None:
            if (
                state.matrix.logic == "classical"
                and source_literal.is_ground
                and target_literal.is_ground
            ):
                if source_literal.atom != target_literal.atom:
                    return None
                if mode == "equal":
                    return Factorization(source_id, mode="equal")
                return Factorization(
                    source_goal_id=source_id,
                    mode="unify",
                )
            if mode == "equal":
                if state.constraints.satisfied_literals(
                    source_literal,
                    left_instance=source_instance,
                    right=target_literal,
                    right_instance=target_instance,
                    logic=state.matrix.logic,
                    domain=state.matrix.domain,
                ):
                    return Factorization(source_id, mode="equal")
                return None
            delta = state.constraints.delta_for_literals(
                older=source_literal,
                older_instance=source_instance,
                newer=target_literal,
                newer_instance=target_instance,
                logic=state.matrix.logic,
                domain=state.matrix.domain,
            )
            if delta is None:
                return None
            return Factorization(
                source_goal_id=source_id,
                mode="unify",
                constraint_delta=delta,
            )

        return Dynamics._source_rules_for(
            state,
            literal=literal,
            literal_instance=literal_instance,
            source_ids=sources,
            make_rule=make_rule,
        )

    @staticmethod
    def reduction_rules_for(state: State, goal_id: int) -> tuple[Reduction, ...]:
        target_context = state.literal_context_at(goal_id)
        if target_context is None:
            return ()
        literal, literal_instance = target_context
        sources = state.path_goal_ids_for(goal_id, literal.complement_symbol)
        if not sources:
            return ()

        def make_rule(
            source_id: int,
            source_literal: Literal,
            source_instance: int | None,
            target_literal: Literal,
            target_instance: int | None,
        ) -> Reduction | None:
            if (
                state.matrix.logic == "classical"
                and source_literal.is_ground
                and target_literal.is_ground
            ):
                if source_literal.atom == target_literal.atom:
                    return Reduction(source_id)
                return None
            delta = state.constraints.delta_for_literals(
                older=source_literal,
                older_instance=source_instance,
                newer=target_literal,
                newer_instance=target_instance,
                logic=state.matrix.logic,
                domain=state.matrix.domain,
            )
            if delta is None:
                return None
            return Reduction(source_id, delta)

        return Dynamics._source_rules_for(
            state,
            literal=literal,
            literal_instance=literal_instance,
            source_ids=sources,
            make_rule=make_rule,
        )

    @staticmethod
    def extension_rules_for(state: State, goal_id: int) -> tuple[Extension, ...]:
        target_context = state.literal_context_at(goal_id)
        if target_context is None:
            return ()
        goal = state.tableau.goals[goal_id]
        if goal.clause_idx is None or goal.literal_index is None:
            return ()
        cache = goal.extension_cache
        target_gate = (state.constraints.revision, target_context[0])
        cached_rules = cache.current_rules(target_gate)
        if cached_rules is not None:
            return cached_rules  # type: ignore[return-value]
        keys = state.matrix.complements(goal.clause_idx, goal.literal_index)
        rules: list[Extension] = []
        for clause_idx, lit_idx in keys:
            instance_id = state.fresh_instance_id()
            action = Dynamics.extension_action_for_position(
                state,
                goal_id,
                clause_idx,
                lit_idx,
                instance_id=instance_id,
            )
            if action is not None:
                rules.append(action.rule)
        result = tuple(rules)
        cache.replace(target_gate, result)
        return result

    @staticmethod
    def extension_action_for_position(
        state: State,
        goal_id: int,
        clause_idx: int,
        lit_idx: int,
        *,
        instance_id: int,
    ) -> ApplyAction[Extension] | None:
        target_context = state.literal_context_at(goal_id)
        if target_context is None:
            return None
        literal, literal_instance = target_context
        clause = state.matrix.clauses[clause_idx]
        selected_literal = clause.literal(lit_idx)
        free_variables = (
            ()
            if not clause.free_variables
            else Dynamics._free_variable_refs(clause, instance_id)
        )
        if (
            state.matrix.logic == "classical"
            and literal.is_ground
            and selected_literal.is_ground
        ):
            if literal.atom != selected_literal.atom:
                return None
            delta = state.constraints.delta_for_free_variables(
                free_variables,
                logic=state.matrix.logic,
                domain=state.matrix.domain,
            )
            if delta is None:
                return None
            return ApplyAction(
                goal_id,
                Extension(
                    lit_idx=lit_idx,
                    clause=clause,
                    constraint_delta=delta,
                    clause_idx=clause_idx,
                    instance_id=instance_id,
                ),
            )
        delta = state.constraints.delta_for_literals(
            older=literal,
            older_instance=literal_instance,
            newer=selected_literal,
            newer_instance=instance_id,
            logic=state.matrix.logic,
            domain=state.matrix.domain,
            free_variables=free_variables,
        )
        if delta is None:
            return None
        return ApplyAction(
            goal_id,
            Extension(
                lit_idx=lit_idx,
                clause=clause,
                constraint_delta=delta,
                clause_idx=clause_idx,
                instance_id=instance_id,
            ),
        )

    @staticmethod
    def extension_terms_unify_for_position(
        state: State,
        goal_id: int,
        clause_idx: int,
        lit_idx: int,
        *,
        instance_id: int,
    ) -> bool:
        target_context = state.literal_context_at(goal_id)
        if target_context is None:
            return False
        target_literal, target_instance = target_context
        selected_literal = state.matrix.clauses[clause_idx].literal(lit_idx)
        if (
            state.matrix.logic == "classical"
            and target_literal.is_ground
            and selected_literal.is_ground
        ):
            return target_literal.atom == selected_literal.atom
        unifies, _ = state.constraints.terms.unify_literals(
            older=target_literal,
            older_instance=target_instance,
            newer=selected_literal,
            newer_instance=instance_id,
        )
        return unifies

    @staticmethod
    def extension_candidate_positions_for(
        state: State,
        goal_id: int,
    ) -> tuple[tuple[int, int], ...]:
        if state.literal_context_at(goal_id) is None:
            return ()
        goal = state.tableau.goals[goal_id]
        if goal.clause_idx is None or goal.literal_index is None:
            return ()
        return state.matrix.complements(goal.clause_idx, goal.literal_index)

    @staticmethod
    def extension_term_candidate_positions_for(
        state: State,
        goal_id: int,
    ) -> tuple[tuple[int, int], ...]:
        target_context = state.literal_context_at(goal_id)
        if target_context is None:
            return ()
        target_literal, target_instance = target_context
        goal = state.tableau.goals[goal_id]
        if goal.clause_idx is None or goal.literal_index is None:
            return ()

        candidates: list[tuple[int, int]] = []
        for clause_idx, lit_idx in state.matrix.complements(
            goal.clause_idx,
            goal.literal_index,
        ):
            selected_literal = state.matrix.clauses[clause_idx].literal(lit_idx)
            unifies, _ = state.constraints.terms.unify_literals(
                older=target_literal,
                older_instance=target_instance,
                newer=selected_literal,
                newer_instance=_synthetic_extension_instance_id(clause_idx, lit_idx),
            )
            if unifies:
                candidates.append((clause_idx, lit_idx))
        return tuple(candidates)

    @staticmethod
    def is_regular(state: State, goal: TableauNode) -> bool:
        return Dynamics.regularity_violation(state, goal) is None

    @staticmethod
    def regularity_violation(
        state: State, goal: TableauNode
    ) -> tuple[Literal, Literal] | None:
        if goal.parent_rule_application_id is None:
            return None
        app = state.tableau.rule_applications[goal.parent_rule_application_id]
        if not isinstance(app.rule, Extension):
            return None
        for child_goal_id in app.child_goal_ids:
            child_goal = state.tableau.goals[child_goal_id]
            if child_goal.closed:
                continue
            clause_literal = state.source_literal_at(child_goal_id)
            if clause_literal is None:
                continue
            path_goal_ids = state.path_goal_ids_for(
                goal.goal_id, clause_literal.signed_symbol
            )
            if not path_goal_ids:
                continue
            for path_goal_id in path_goal_ids:
                path_literal = state.source_literal_at(path_goal_id)
                if path_literal is None:
                    continue
                if (
                    state.matrix.logic == "classical"
                    and clause_literal.is_ground
                    and path_literal.is_ground
                ):
                    if clause_literal.atom == path_literal.atom:
                        return clause_literal, path_literal
                    continue
                if state.constraints.satisfied_literals(
                    clause_literal,
                    left_instance=child_goal.instance_id,
                    right=path_literal,
                    right_instance=state.tableau.goals[path_goal_id].instance_id,
                    logic=state.matrix.logic,
                    domain=state.matrix.domain,
                ):
                    return clause_literal, path_literal
        return None

    @staticmethod
    def get_undo(_state: State, goal: TableauNode) -> UndoAction | None:
        return (
            None
            if goal.applied_rule_application_id is None
            else UndoAction(goal.applied_rule_application_id)
        )

    @staticmethod
    def transition(state: State, action: Action | None) -> State:
        """Apply a policy-selected action.

        This is intentionally garbage-in, garbage-out. Policies select actions
        from the current action space and must only undo active rule
        applications.
        """
        if action is None:
            return state
        if isinstance(action, ApplyAction):
            state.apply_rule(
                parent_goal_id=action.goal_id,
                rule=action.rule,
            )
            return state
        state.undo_rule_application(action.step_id)
        return state

    @staticmethod
    def _apply_actions(
        goal_id: int, rules: tuple[RuleT, ...]
    ) -> tuple[ApplyAction[RuleT], ...]:
        return tuple(ApplyAction(goal_id, rule) for rule in rules)

    @staticmethod
    def _source_rules_for(
        state: State,
        *,
        literal: Literal,
        literal_instance: int | None,
        source_ids: tuple[int, ...],
        make_rule: Callable[
            [int, Literal, int | None, Literal, int | None], RuleT | None
        ],
    ) -> tuple[RuleT, ...]:
        rules: list[RuleT] = []
        for source_id in source_ids:
            source_context = state.literal_context_at(source_id)
            if source_context is None:
                continue
            source_literal, source_instance = source_context
            rule = make_rule(
                source_id,
                source_literal,
                source_instance,
                literal,
                literal_instance,
            )
            if rule is not None:
                rules.append(rule)
        return tuple(rules)

    @staticmethod
    def _free_variable_refs(
        clause: Clause,
        instance_id: int | None,
    ) -> tuple[FreeVariableReference, ...]:
        return tuple((variable, instance_id) for variable in clause.free_variables)


def _synthetic_extension_instance_id(clause_idx: int, lit_idx: int) -> int:
    return -((clause_idx + 1) * 100_000 + lit_idx + 1)


__all__ = [
    "Dynamics",
]
