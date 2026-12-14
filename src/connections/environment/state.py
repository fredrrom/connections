from __future__ import annotations

from bisect import bisect_left
from typing import TYPE_CHECKING

from connections.problem.matrix import Literal, SignedPredicateSymbol
from connections.constraints import ConstraintDelta, ConstraintStore
from connections.environment.rules import (
    Extension,
    Factorization,
    Reduction,
    Rule,
    Start,
)
from connections.environment.tableau import RuleApplication, Tableau, TableauNode

if TYPE_CHECKING:
    from connections.problem.matrix import Matrix


class State:
    """[d, omega]: the derivation together with its static context."""

    def __init__(self, matrix: Matrix, tableau: Tableau) -> None:
        self.matrix = matrix
        self.tableau = tableau
        self.reset()

    def reset(self) -> None:
        self.constraints = ConstraintStore()
        self.fringe = [self.tableau.root]
        self._next_instance_id = 1

    def source_literal_at(self, goal: int | TableauNode) -> Literal | None:
        return self.tableau.source_literal_at(goal)

    def literal_context_at(
        self, goal: int | TableauNode
    ) -> tuple[Literal, int | None] | None:
        return self.tableau.literal_context_at(goal)

    def fresh_instance_id(self) -> int:
        instance_id = self._next_instance_id
        self._next_instance_id += 1
        return instance_id

    def path_goal_ids_for(
        self, goal_id: int, symbol: SignedPredicateSymbol
    ) -> tuple[int, ...]:
        return self.tableau.goals[goal_id].path_goal_ids_by_signed_symbol.get(
            symbol, ()
        )

    def current_path_factorization_source_goal_ids_for(
        self, goal_id: int, symbol: SignedPredicateSymbol
    ) -> tuple[int, ...]:
        sources: list[int] = []
        current_goal_id: int | None = goal_id
        while current_goal_id is not None:
            goal = self.tableau.goals[current_goal_id]
            sources.extend(
                goal.factorization_source_goal_ids_by_signed_symbol.get(symbol, ())
            )
            parent_app_id = goal.parent_rule_application_id
            current_goal_id = (
                None
                if parent_app_id is None
                else self.tableau.rule_applications[parent_app_id].parent_goal_id
            )
        return tuple(sources)

    def apply_rule(
        self,
        *,
        parent_goal_id: int,
        rule: Rule,
    ) -> RuleApplication:
        rule_application = self.tableau.add_rule_application(
            parent_goal_id=parent_goal_id,
            rule=rule,
            child_literal_indices=self._child_literal_indices(rule),
        )
        self.constraints.commit(
            rule.constraint_delta,
            owner_app_id=rule_application.rule_application_id,
        )
        self._install_child_path_indices(rule_application)
        index = self._fringe_index(parent_goal_id)
        self.fringe[index : index + 1] = [
            self.tableau.goals[goal_id] for goal_id in rule_application.child_goal_ids
        ]
        if not rule_application.child_goal_ids:
            self._refresh_after_closedness_change(parent_goal_id)
        return rule_application

    @staticmethod
    def _child_literal_indices(rule: Rule) -> tuple[int, ...]:
        if isinstance(rule, Start):
            return tuple(range(rule.clause.literal_count))
        if isinstance(rule, Extension):
            return tuple(
                idx for idx in range(rule.clause.literal_count) if idx != rule.lit_idx
            )
        return ()

    def undo_rule_application(self, rule_application_id: int) -> None:
        """Remove an application with its subtree, then restore what the
        remaining applications justify.

        Removal rolls back the bindings the removed applications own. A
        remaining application made after one of them may have relied on such
        a binding without recording it, so each re-solves its connection and
        takes ownership of what it needs; one whose connection no longer
        unifies is removed in turn. Every application after the earliest
        removed one is re-solved from the bindings of those made before it,
        so applications made before every removed one never rely on a later
        binding, and a chronological undo re-solves nothing.

        A factorization stays justified while its source exists and is
        closed and, in equality mode, while the two literals are still equal
        under the substitution; one that is not is removed. Removals repeat
        until every remaining application is justified. Since a
        factorization is applied only from a closed source and removed once
        that source reopens, factorization dependencies stay acyclic.
        """
        earliest = self._remove_rule_application(rule_application_id)
        while True:
            unjustified = self._resolve_connections_after(earliest)
            if unjustified is None:
                unjustified = self._unjustified_factorization()
            if unjustified is None:
                return
            earliest = min(earliest, self._remove_rule_application(unjustified))

    def _remove_rule_application(self, rule_application_id: int) -> int:
        """Remove an application with its subtree; return the smallest
        removed application id."""

        rule_application = self.tableau.rule_applications[rule_application_id]
        removed_goal_ids, removed_apps = self.tableau.remove_rule_application_subtree(
            rule_application_id
        )
        self.constraints.rollback_owned_by(
            tuple(app.rule_application_id for app in removed_apps)
        )
        removed_goal_id_set = set(removed_goal_ids)
        self.fringe = [
            goal for goal in self.fringe if goal.goal_id not in removed_goal_id_set
        ]
        self._insert_open_leaf(rule_application.parent_goal_id)
        self._refresh_after_closedness_change(rule_application.parent_goal_id)
        return min(app.rule_application_id for app in removed_apps)

    def _resolve_connections_after(self, earliest: int) -> int | None:
        """Re-solve the connections of applications made after ``earliest``,
        in the order they were made; return the first that no longer
        unifies.

        Their bindings are rolled back first, so each is solved against the
        bindings of the applications made before it alone, as when it was
        applied. Re-solving on top of the bindings they kept would let an
        application connect through a binding a later one owns; a later
        chronological undo of that one, which re-solves nothing, would then
        leave the connection broken and its goal closed.
        """

        later = sorted(
            app_id for app_id in self.tableau.rule_applications if app_id > earliest
        )
        self.constraints.rollback_owned_by(tuple(later))
        for app_id in later:
            app = self.tableau.rule_applications[app_id]
            delta = self._connection_delta(app)
            if delta is None:
                return app_id
            owned = ConstraintDelta(
                term_bindings=delta.term_bindings,
                prefix_equations=delta.prefix_equations,
                free_variables=app.rule.constraint_delta.free_variables,
            )
            if owned:
                self.constraints.commit(owned, owner_app_id=app_id)
        return None

    def _connection_delta(self, app: RuleApplication) -> ConstraintDelta | None:
        """What the application's connection still needs from the current
        substitution: empty if it holds, None if it cannot."""

        rule = app.rule
        if isinstance(rule, Extension):
            older = self.literal_context_at(app.parent_goal_id)
            newer = (rule.clause.literal(rule.lit_idx), rule.instance_id)
        elif isinstance(rule, Reduction) or (
            isinstance(rule, Factorization) and rule.mode == "unify"
        ):
            older = self.literal_context_at(rule.source_goal_id)
            newer = self.literal_context_at(app.parent_goal_id)
        else:
            return ConstraintDelta()
        if older is None or newer is None:
            return None
        older_literal, older_instance = older
        newer_literal, newer_instance = newer
        if (
            self.matrix.logic == "classical"
            and older_literal.is_ground
            and newer_literal.is_ground
        ):
            return ConstraintDelta()
        return self.constraints.delta_for_literals(
            older=older_literal,
            older_instance=older_instance,
            newer=newer_literal,
            newer_instance=newer_instance,
            logic=self.matrix.logic,
            domain=self.matrix.domain,
        )

    def _unjustified_factorization(self) -> int | None:
        for app_id in sorted(self.tableau.rule_applications):
            app = self.tableau.rule_applications[app_id]
            if isinstance(app.rule, Factorization) and not self._factorization_holds(
                app.parent_goal_id, app.rule
            ):
                return app_id
        return None

    def _factorization_holds(self, goal_id: int, rule: Factorization) -> bool:
        source = self.tableau.goals.get(rule.source_goal_id)
        if source is None or not source.closed:
            return False
        if rule.mode != "equal":
            return True
        target_context = self.literal_context_at(goal_id)
        source_context = self.literal_context_at(rule.source_goal_id)
        if target_context is None or source_context is None:
            return False
        target_literal, target_instance = target_context
        source_literal, source_instance = source_context
        if (
            self.matrix.logic == "classical"
            and source_literal.is_ground
            and target_literal.is_ground
        ):
            return source_literal.atom == target_literal.atom
        return self.constraints.satisfied_literals(
            source_literal,
            left_instance=source_instance,
            right=target_literal,
            right_instance=target_instance,
            logic=self.matrix.logic,
            domain=self.matrix.domain,
        )

    def _refresh_after_closedness_change(self, goal_id: int) -> tuple[int, ...]:
        reopened, refreshed_apps = self.tableau.propagate_closedness_from(goal_id)
        for app_id in refreshed_apps:
            self._refresh_factorization_sources(self.tableau.rule_applications[app_id])
        return reopened

    def _install_child_path_indices(self, app: RuleApplication) -> None:
        path_index = dict(
            self.tableau.goals[app.parent_goal_id].path_goal_ids_by_signed_symbol
        )
        parent_literal = self.source_literal_at(app.parent_goal_id)
        if parent_literal is not None:
            path_index[parent_literal.signed_symbol] = (
                app.parent_goal_id,
                *path_index.get(parent_literal.signed_symbol, ()),
            )
        for child_goal_id in app.child_goal_ids:
            self.tableau.goals[child_goal_id].path_goal_ids_by_signed_symbol = dict(
                path_index
            )

    def _refresh_factorization_sources(self, app: RuleApplication) -> None:
        local: dict[SignedPredicateSymbol, list[int]] = {}
        for source_id in app.closed_child_goal_ids:
            literal = self.source_literal_at(source_id)
            if literal is not None:
                local.setdefault(literal.signed_symbol, []).append(source_id)
        for child_id in app.child_goal_ids:
            sources = {
                symbol: tuple(id_ for id_ in ids if id_ != child_id)
                for symbol, ids in local.items()
            }
            self._set_factorization_sources(
                child_id, {k: v for k, v in sources.items() if v}
            )

    def _set_factorization_sources(
        self, goal_id: int, sources: dict[SignedPredicateSymbol, tuple[int, ...]]
    ) -> None:
        goal = self.tableau.goals[goal_id]
        if goal.factorization_source_goal_ids_by_signed_symbol == sources:
            return
        goal.factorization_source_goal_ids_by_signed_symbol = dict(sources)

    def _insert_open_leaf(self, goal_id: int) -> None:
        goal = self.tableau.goals[goal_id]
        addresses = [node.address for node in self.fringe]
        self.fringe.insert(bisect_left(addresses, goal.address), goal)

    def _fringe_index(self, goal_id: int) -> int:
        for index, goal in enumerate(self.fringe):
            if goal.goal_id == goal_id:
                return index
        raise ValueError(f"goal is not in fringe: {goal_id}")


__all__ = ["State"]
