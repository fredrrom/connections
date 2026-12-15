"""A matrix written as TPTP ``cnf`` statements, to be read back as it was.

The stored matrices of a corpus are TPTP files, so that the experiments read
them through the CNF path and never clausify. Read as conjunctions the
clauses are the matrix, valid exactly when, read as disjunctions as TPTP
does, they are unsatisfiable: complementing every literal renames the
predicates. Each clause becomes one ``cnf`` statement in matrix order, its
literals in order, its variables renamed ``X0``, ``X1``, ... by first
occurrence; a conjecture clause gets the role ``negated_conjecture``, which
the CNF path reads back as a conjecture clause. Classical matrices only.
"""

from __future__ import annotations

from pathlib import Path
import re

from connections.problem.matrix import Clause, Literal, Matrix
from connections.syntax.formula import Function, Term, Variable

_LOWER_WORD = re.compile(r"[a-z][A-Za-z0-9_]*")
_DOLLAR_WORD = re.compile(r"\$\$?[a-z][A-Za-z0-9_]*")
_NUMBER = re.compile(
    r"[+-]?(?:[0-9]+\.[0-9]+(?:[eE][+-]?[0-9]+)?|[0-9]+[eE][+-]?[0-9]+"
    r"|[0-9]+/[1-9][0-9]*|[0-9]+)"
)


def matrix_to_cnf(matrix: Matrix, *, comment: str | None = None) -> str:
    """The TPTP text of a matrix, one ``cnf`` statement per clause."""

    if matrix.logic != "classical":
        raise ValueError(f"only classical matrices are written, not {matrix.logic}")
    lines = [] if comment is None else [f"% {line}" for line in comment.splitlines()]
    for index, clause in enumerate(matrix.clauses):
        lines.append(_statement(index, clause))
    return "\n".join(lines) + "\n"


def write_cnf(matrix: Matrix, path: str | Path, *, comment: str | None = None) -> None:
    """Write a matrix to ``path`` as TPTP ``cnf`` statements."""

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(matrix_to_cnf(matrix, comment=comment), encoding="utf-8")


def _statement(index: int, clause: Clause) -> str:
    if not clause.literals:
        raise ValueError(f"clause {index} is empty")
    names: dict[Variable, str] = {}
    literals = " | ".join(_literal(literal, names) for literal in clause.literals)
    role = "negated_conjecture" if clause.role == "conjecture" else "axiom"
    return f"cnf(c{index},{role},({literals}))."


def _literal(literal: Literal, names: dict[Variable, str]) -> str:
    if literal.prefix is not None:
        raise ValueError("prefixed literals are not classical")
    atom = literal.atom
    text = _symbol(atom.symbol)
    if atom.args:
        text += "(" + ",".join(_term(arg, names) for arg in atom.args) + ")"
    return text if literal.polarity else "~" + text


def _term(term: Term, names: dict[Variable, str]) -> str:
    if isinstance(term, Variable):
        return names.setdefault(term, f"X{len(names)}")
    if not isinstance(term, Function):
        raise TypeError(f"unexpected term {term!r}")
    if term.prefix is not None:
        raise ValueError("prefixed terms are not classical")
    text = _symbol(term.symbol)
    if term.args:
        text += "(" + ",".join(_term(arg, names) for arg in term.args) + ")"
    return text


def _symbol(symbol: str) -> str:
    """A symbol in TPTP syntax.

    The parser's symbols already are (``canonical_symbol``): quoted atoms and
    distinct objects keep their quotes, numbers are their text. Any other
    symbol, such as one a caller made, is quoted when it is not a word.
    """

    if (
        symbol[:1] in ("'", '"')
        or _LOWER_WORD.fullmatch(symbol)
        or _DOLLAR_WORD.fullmatch(symbol)
        or _NUMBER.fullmatch(symbol)
    ):
        return symbol
    return "'" + symbol.replace("\\", "\\\\").replace("'", "\\'") + "'"


__all__ = ["matrix_to_cnf", "write_cnf"]
