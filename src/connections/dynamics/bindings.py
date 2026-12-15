"""Unification over clause copies, for a tableau that can undo any inference.

A tableau uses copies of matrix clauses. A term of a copy is the matrix
term paired with the copy it belongs to, so a variable is identified by its
copy and the matrix variable, never by a fresh name: the same copy has the
same variables in every state, and a copy needs no renaming. The copy is any
hashable identity; the tableau names it by the inference that made it.

The substitution of a tableau is the most general unifier of the equations
its marks contribute. ``Bindings`` holds it as triangular bindings: a
variable is bound to a term of some copy, possibly another variable, and
``walk`` follows the chain. ``unify`` adds the bindings of one equation and
reports them, so the caller can take them back; ``from_equations`` builds
the unifier of a set of equations from nothing, which is how the undo of any
inference is done: the unifier of the equations that remain. The occurs
check is made, as in leanCoP. Classical terms only.
"""

from __future__ import annotations

from collections.abc import Hashable, Iterable
from typing import TypeAlias

from connections.syntax.formula import Function, Term, Variable

Copy: TypeAlias = Hashable
Bound: TypeAlias = tuple[Term, Copy]
Key: TypeAlias = tuple[Copy, Variable]
Equation: TypeAlias = tuple[Bound, Bound]


class Bindings:
    """A substitution over clause copies, as triangular bindings."""

    __slots__ = ("_map",)

    def __init__(self) -> None:
        self._map: dict[Key, Bound] = {}

    def __len__(self) -> int:
        return len(self._map)

    def copy(self) -> Bindings:
        other = Bindings()
        other._map = dict(self._map)
        return other

    def walk(self, term: Term, copy: Copy) -> Bound:
        """The term a variable stands for, following bindings to the end."""

        while isinstance(term, Variable):
            bound = self._map.get((copy, term))
            if bound is None:
                return term, copy
            term, copy = bound
        return term, copy

    def unify(self, left: Bound, right: Bound) -> list[Key] | None:
        """Bind so that the two terms become equal; ``None`` if they cannot.

        Returns the variables bound by this call, in order, so that the
        caller can remove them; on failure nothing is left bound.
        """

        added: list[Key] = []
        stack: list[tuple[Bound, Bound]] = [(left, right)]
        while stack:
            (a_term, a_copy), (b_term, b_copy) = stack.pop()
            a_term, a_copy = self.walk(a_term, a_copy)
            b_term, b_copy = self.walk(b_term, b_copy)
            if isinstance(a_term, Variable):
                if isinstance(b_term, Variable) and (a_copy, a_term) == (
                    b_copy,
                    b_term,
                ):
                    continue
                if not self._bind((a_copy, a_term), (b_term, b_copy), added):
                    self.forget(added)
                    return None
                continue
            if isinstance(b_term, Variable):
                if not self._bind((b_copy, b_term), (a_term, a_copy), added):
                    self.forget(added)
                    return None
                continue
            if not _same_head(a_term, b_term):
                self.forget(added)
                return None
            for a_arg, b_arg in zip(a_term.args, b_term.args):
                stack.append(((a_arg, a_copy), (b_arg, b_copy)))
        return added

    def unify_all(self, equations: Iterable[Equation]) -> list[Key] | None:
        """Unify every equation; ``None``, with nothing bound, if one fails."""

        added: list[Key] = []
        for left, right in equations:
            step = self.unify(left, right)
            if step is None:
                self.forget(added)
                return None
            added.extend(step)
        return added

    def forget(self, keys: Iterable[Key]) -> None:
        """Remove the bindings of these variables (the trail of a ``unify``)."""

        for key in keys:
            self._map.pop(key, None)

    def identical(self, left: Bound, right: Bound) -> bool:
        """Whether the two terms are the same term under the bindings."""

        stack: list[tuple[Bound, Bound]] = [(left, right)]
        while stack:
            (a_term, a_copy), (b_term, b_copy) = stack.pop()
            a_term, a_copy = self.walk(a_term, a_copy)
            b_term, b_copy = self.walk(b_term, b_copy)
            if isinstance(a_term, Variable) or isinstance(b_term, Variable):
                if (a_copy, a_term) != (b_copy, b_term):
                    return False
                continue
            if not _same_head(a_term, b_term):
                return False
            for a_arg, b_arg in zip(a_term.args, b_term.args):
                stack.append(((a_arg, a_copy), (b_arg, b_copy)))
        return True

    def resolve(self, term: Term, copy: Copy) -> object:
        """The term with every bound variable replaced, as nested tuples.

        A free variable comes out as ``("?", copy, variable)``; two resolved
        terms are equal exactly when the terms are ``identical``.
        """

        term, copy = self.walk(term, copy)
        if isinstance(term, Variable):
            return ("?", copy, term)
        return (term.symbol, tuple(self.resolve(arg, copy) for arg in term.args))

    def free_keys(self, term: Term, copy: Copy) -> set[Key]:
        """The unbound variables the term stands on under the bindings."""

        found: set[Key] = set()
        stack: list[Bound] = [(term, copy)]
        while stack:
            next_term, next_copy = stack.pop()
            current, current_copy = self.walk(next_term, next_copy)
            if isinstance(current, Variable):
                found.add((current_copy, current))
                continue
            stack.extend((arg, current_copy) for arg in current.args)
        return found

    @classmethod
    def from_equations(cls, equations: Iterable[Equation]) -> Bindings | None:
        """The most general unifier of the equations, built from nothing."""

        bindings = cls()
        if bindings.unify_all(equations) is None:
            return None
        return bindings

    def _bind(self, key: Key, value: Bound, added: list[Key]) -> bool:
        if self._occurs(key, value):
            return False
        self._map[key] = value
        added.append(key)
        return True

    def _occurs(self, key: Key, value: Bound) -> bool:
        stack: list[Bound] = [value]
        while stack:
            next_term, next_copy = stack.pop()
            term, copy = self.walk(next_term, next_copy)
            if isinstance(term, Variable):
                if (copy, term) == key:
                    return True
                continue
            stack.extend((arg, copy) for arg in term.args)
        return False


def _same_head(left: Term, right: Term) -> bool:
    if not isinstance(left, Function) or not isinstance(right, Function):
        raise TypeError("unification is defined for classical terms only")
    if left.prefix is not None or right.prefix is not None:
        raise TypeError("prefixed terms are not classical")
    return left.symbol == right.symbol and len(left.args) == len(right.args)


__all__ = ["Bindings", "Bound", "Copy", "Equation", "Key"]
