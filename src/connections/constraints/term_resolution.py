from __future__ import annotations

from typing import Any, Protocol, TypeAlias, cast

from connections.syntax.formula import Atom, Function, Prefix, Term, Variable
from connections.problem.matrix import Literal
from connections.constraints.term_types import (
    LiteralCacheEntry,
    ResolveCacheEntry,
    TableauVariable,
    TermRef,
    TermReference,
    TermSubstitutionInputTerm,
    TermSubstitutionLiteral,
    TermSubstitutionTerm,
    TermSubstitutionVariable,
)
from connections.constraints.term_unification import (
    is_atom,
    is_function,
    is_ground,
    is_tableau_variable_key,
    is_variable,
    prefix_display_term,
    same_structure,
    unification_view,
)


class TermSubstitutionState(Protocol):
    bindings: dict[TermSubstitutionVariable, TermReference]
    revision: int
    _resolve_cache: dict[TermSubstitutionVariable, ResolveCacheEntry]
    _term_cache: dict[tuple[Any, int | None], ResolveCacheEntry]
    _literal_cache: dict[tuple[TermSubstitutionLiteral, int | None], LiteralCacheEntry]


def resolve(
    state: TermSubstitutionState,
    item: Any,
    pending_bindings: dict[TermSubstitutionVariable, TermReference] | None = None,
) -> Any:
    if pending_bindings is None and is_variable(item):
        variable = variable_key(item, None)
        cached = state._resolve_cache.get(variable)
        if cached is not None and cached.revision == state.revision:
            return cached.resolved
        resolved, _ = resolve_ref(state.bindings, item, None, {})
        state._resolve_cache[variable] = ResolveCacheEntry(state.revision, resolved)
        return resolved
    resolved, _ = resolve_ref(state.bindings, item, None, pending_bindings or {})
    return resolved


def resolve_ref(
    bindings: dict[TermSubstitutionVariable, TermReference],
    item: Any,
    instance_id: int | None,
    pending_bindings: dict[TermSubstitutionVariable, TermReference],
) -> TermRef:
    current = item
    current_instance = instance_id
    while is_variable(current):
        variable = variable_key(current, current_instance)
        target = pending_bindings.get(variable)
        if target is None:
            target = bindings.get(variable)
            if target is None:
                return current, current_instance
        current, current_instance = target
    return current, current_instance


# A structure still to be numbered: its memo key, its unification view, and
# the instance its arguments are read in.
_Node: TypeAlias = tuple[TermRef, Any, int | None]

# Node pairs an equality test compares directly before it numbers what is
# left. Most unequal terms differ near the top, and numbering costs a walk
# of the whole term.
_DIRECT_COMPARISONS = 8


class Resolution:
    """The committed bindings at one revision, and what they resolve to.

    A long derivation builds long binding chains and deep terms, and every
    equality test, occurs check and unification would walk them again. The
    bindings do not change within a revision, so here each chain is followed
    once, and a term an equality test has to look deep into is numbered once,
    so that equal terms share a number. A term an occurs check is asked about
    keeps its free variables, since unifying a goal with each of its
    candidates asks about the same terms. The owner makes a new resolution
    when the revision changes.

    Pending bindings are never remembered. They are disjoint from the
    committed ones, since a variable is bound pending only if it is unbound,
    so resolving looks them up at each variable and takes the committed
    stretches of a chain from memory.
    """

    __slots__ = ("bindings", "revision", "_ends", "_ids", "_shapes", "_free")

    def __init__(
        self,
        bindings: dict[TermSubstitutionVariable, TermReference],
        revision: int,
    ) -> None:
        self.bindings = bindings
        self.revision = revision
        self._ends: dict[TermSubstitutionVariable, TermRef] = {}
        self._ids: dict[TermRef, int] = {}
        self._shapes: dict[tuple[Any, ...], int] = {}
        self._free: dict[TermRef, frozenset[TermSubstitutionVariable]] = {}

    def resolve(
        self,
        item: Any,
        instance_id: int | None,
        pending_bindings: dict[TermSubstitutionVariable, TermReference]
        | None = None,
    ) -> TermRef:
        """``resolve_ref`` under the committed and the pending bindings."""
        current, current_instance = item, instance_id
        while is_variable(current):
            variable = variable_key(current, current_instance)
            if pending_bindings:
                target = pending_bindings.get(variable)
                if target is not None:
                    current, current_instance = target
                    continue
            if variable not in self.bindings:
                break
            end = self._ends.get(variable)
            if end is None:
                end = self._committed_end(variable)
            current, current_instance = end
        return current, current_instance

    def _committed_end(self, variable: TermSubstitutionVariable) -> TermRef:
        chain = [variable]
        current, current_instance = self.bindings[variable]
        while is_variable(current):
            key = variable_key(current, current_instance)
            target = self.bindings.get(key)
            if target is None:
                break
            known = self._ends.get(key)
            if known is not None:
                current, current_instance = known
                break
            chain.append(key)
            current, current_instance = target
        end = (current, current_instance)
        for key in chain:
            self._ends[key] = end
        return end

    def equal(
        self,
        left: Any,
        left_instance: int | None,
        right: Any,
        right_instance: int | None,
    ) -> bool:
        """Whether two terms or atoms are identical under the bindings."""
        stack: list[tuple[Any, int | None, Any, int | None]] = [
            (left, left_instance, right, right_instance)
        ]
        for _ in range(_DIRECT_COMPARISONS):
            if not stack:
                return True
            left_term, left_inst, right_term, right_inst = stack.pop()
            if same_term_ref(left_term, left_inst, right_term, right_inst):
                continue
            left_term, left_inst = self.resolve(left_term, left_inst)
            right_term, right_inst = self.resolve(right_term, right_inst)
            if same_term_ref(left_term, left_inst, right_term, right_inst):
                continue
            if is_variable(left_term) or is_variable(right_term):
                return False
            left_view = unification_view(left_term)
            right_view = unification_view(right_term)
            if not same_structure(left_view, right_view):
                return False
            stack.extend(
                (left_arg, left_inst, right_arg, right_inst)
                for left_arg, right_arg in zip(left_view.args, right_view.args)
            )
        return all(
            self.term_id(left_term, left_inst) == self.term_id(right_term, right_inst)
            for left_term, left_inst, right_term, right_inst in stack
        )

    def term_id(self, term: Any, instance_id: int | None) -> int:
        """A number two terms share exactly when they are identical under the
        bindings."""
        node = self._id_node(term, instance_id)
        if isinstance(node, int):
            return node
        ids = self._ids
        stack: list[_Node] = [node]
        while stack:
            key, view, instance = stack[-1]
            if key in ids:
                stack.pop()
                continue
            shape: list[Any] = [type(view) is Atom, view.symbol]
            ready = True
            for arg in view.args:
                child = self._id_node(arg, instance)
                if isinstance(child, int):
                    shape.append(child)
                    continue
                child_id = ids.get(child[0])
                if child_id is None:
                    stack.append(child)
                    ready = False
                else:
                    shape.append(child_id)
            if ready:
                stack.pop()
                ids[key] = self._shape_id(tuple(shape))
        return ids[node[0]]

    def _id_node(self, term: Any, instance_id: int | None) -> int | _Node:
        term, instance_id = self.resolve(term, instance_id)
        if is_variable(term):
            return self._shape_id(("var", variable_key(term, instance_id)))
        view = unification_view(term)
        if not (is_atom(view) or is_function(view)):
            return self._shape_id(
                ("other", term, None if is_ground(term) else instance_id)
            )
        key = (term, None) if is_ground(view) else (term, instance_id)
        known = self._ids.get(key)
        if known is not None:
            return known
        return key, view, instance_id

    def _shape_id(self, shape: tuple[Any, ...]) -> int:
        shape_id = self._shapes.get(shape)
        if shape_id is None:
            shape_id = self._shapes[shape] = len(self._shapes)
        return shape_id

    def occurs(
        self,
        variable: TermSubstitutionVariable,
        term: Any,
        instance_id: int | None,
        pending_bindings: dict[TermSubstitutionVariable, TermReference]
        | None = None,
    ) -> bool:
        """Whether a variable occurs in a term under the committed and the
        pending bindings."""
        free = self.free_variables(term, instance_id)
        if variable in free:
            return True
        if not pending_bindings:
            return False
        seen: set[TermSubstitutionVariable] = set()
        stack = [key for key in pending_bindings if key in free]
        while stack:
            key = stack.pop()
            if key in seen:
                continue
            seen.add(key)
            free = self.free_variables(*pending_bindings[key])
            if variable in free:
                return True
            stack.extend(
                other
                for other in pending_bindings
                if other in free and other not in seen
            )
        return False

    def free_variables(
        self, term: Any, instance_id: int | None
    ) -> frozenset[TermSubstitutionVariable]:
        """The unbound variables of a term under the committed bindings."""
        key = (term, instance_id)
        known = self._free.get(key)
        if known is not None:
            return known
        found: set[TermSubstitutionVariable] = set()
        seen: set[TermRef] = set()
        stack: list[TermRef] = [key]
        while stack:
            current, current_instance = stack.pop()
            current, current_instance = self.resolve(current, current_instance)
            if is_variable(current):
                found.add(variable_key(current, current_instance))
                continue
            current_view = unification_view(current)
            if (
                (is_atom(current_view) or is_function(current_view))
                and not is_ground(current_view)
            ):
                node = (current, current_instance)
                if node in seen:
                    continue
                seen.add(node)
                stack.extend((arg, current_instance) for arg in current_view.args)
        free = self._free[key] = frozenset(found)
        return free


def same_term_ref(
    left: Any,
    left_instance: int | None,
    right: Any,
    right_instance: int | None,
) -> bool:
    if is_variable(left) and is_variable(right):
        return variable_key(left, left_instance) == variable_key(
            right,
            right_instance,
        )
    if left_instance != right_instance and not (is_ground(left) and is_ground(right)):
        return False
    return left == right


def variable_key(
    variable: TermSubstitutionVariable,
    instance_id: int | None,
) -> TermSubstitutionVariable:
    if type(variable) is tuple:
        return variable
    source = cast(Variable, variable)
    if instance_id is None:
        return source
    return instance_id, source


def substitute_literal(
    state: TermSubstitutionState,
    literal: TermSubstitutionLiteral,
    *,
    instance_id: int | None,
) -> Literal:
    return Literal(
        atom=Atom(
            literal.atom.symbol,
            cast(
                tuple[Term, ...],
                tuple(
                    substitute_term(state, arg, instance_id=instance_id)
                    for arg in literal.atom.args
                ),
            ),
        ),
        prefix=literal.prefix,
        polarity=literal.polarity,
    )


def substitute_term(
    state: TermSubstitutionState,
    term: TermSubstitutionInputTerm,
    *,
    instance_id: int | None,
) -> TermSubstitutionTerm:
    if is_function(term) and term.is_ground:
        return term
    cache_key = (term, instance_id)
    cached = state._term_cache.get(cache_key)
    if cached is not None and cached.revision == state.revision:
        return cached.resolved
    resolved, resolved_instance = resolve_ref(state.bindings, term, instance_id, {})
    if is_variable(resolved):
        substituted = display_variable(variable_key(resolved, resolved_instance))
    elif type(resolved) is Variable:
        substituted = Variable(
            resolved.symbol,
            prefix=_substitute_prefix(
                state,
                resolved.prefix,
                instance_id=resolved_instance,
            ),
            vid=resolved.vid,
        )
    else:
        substituted = Function(
            cast(Function, resolved).symbol,
            cast(
                tuple[Term, ...],
                tuple(
                    substitute_term(state, arg, instance_id=resolved_instance)
                    for arg in cast(Function, resolved).args
                ),
            ),
            cast(Function, resolved).prefix,
        )
    state._term_cache[cache_key] = ResolveCacheEntry(state.revision, substituted)
    return substituted


def substitute_term_with_pending(
    state: TermSubstitutionState,
    term: TermSubstitutionInputTerm,
    *,
    instance_id: int | None,
    pending_bindings: dict[TermSubstitutionVariable, TermReference],
) -> TermSubstitutionTerm:
    resolved, resolved_instance = resolve_ref(
        state.bindings,
        term,
        instance_id,
        pending_bindings,
    )
    if is_variable(resolved):
        return display_variable(variable_key(resolved, resolved_instance))
    if type(resolved) is Variable:
        return Variable(
            resolved.symbol,
            prefix=_substitute_prefix_with_pending(
                state,
                resolved.prefix,
                instance_id=resolved_instance,
                pending_bindings=pending_bindings,
            ),
            vid=resolved.vid,
        )
    return Function(
        cast(Function, resolved).symbol,
        cast(
            tuple[Term, ...],
            tuple(
                substitute_term_with_pending(
                    state,
                    arg,
                    instance_id=resolved_instance,
                    pending_bindings=pending_bindings,
                )
                for arg in cast(Function, resolved).args
            ),
        ),
        cast(Function, resolved).prefix,
    )


def bindings_to_dict(
    state: TermSubstitutionState,
) -> dict[TermSubstitutionVariable, TermSubstitutionTerm]:
    return {
        variable: substitute_term(state, variable, instance_id=None)
        for variable in state.bindings
    }


def display_variable(variable: TermSubstitutionVariable) -> TermSubstitutionTerm:
    if is_tableau_variable_key(variable):
        instance_id, source = variable
        return TableauVariable(instance_id=instance_id, source=source)
    return cast(Variable, variable)


def _substitute_prefix(
    state: TermSubstitutionState,
    prefix: Prefix | None,
    *,
    instance_id: int | None,
):
    if prefix is None:
        return None
    return type(prefix)(
        tuple(
            prefix_display_term(substitute_term(state, part, instance_id=instance_id))
            for part in prefix.parts
        )
    )


def _substitute_prefix_with_pending(
    state: TermSubstitutionState,
    prefix: Prefix | None,
    *,
    instance_id: int | None,
    pending_bindings: dict[TermSubstitutionVariable, TermReference],
):
    if prefix is None:
        return None
    return type(prefix)(
        tuple(
            prefix_display_term(
                substitute_term_with_pending(
                    state,
                    part,
                    instance_id=instance_id,
                    pending_bindings=pending_bindings,
                )
            )
            for part in prefix.parts
        )
    )


__all__ = [
    "Resolution",
    "bindings_to_dict",
    "display_variable",
    "resolve",
    "resolve_ref",
    "same_term_ref",
    "substitute_literal",
    "substitute_term",
    "substitute_term_with_pending",
    "variable_key",
]
