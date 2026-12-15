from __future__ import annotations

from pathlib import Path

from connections.problem.clausify import matrix_from_file
from connections.problem.cnf import write_cnf
from connections.problem.matrix import Matrix
from connections.syntax.formula import Function, Term, Variable


def _shape(term: Term, names: dict[Variable, int]) -> object:
    if isinstance(term, Variable):
        return ("var", names.setdefault(term, len(names)))
    assert isinstance(term, Function)
    return (term.symbol, tuple(_shape(arg, names) for arg in term.args))


def _canonical(matrix: Matrix) -> list[object]:
    """The clauses in order, each with its variables numbered apart."""

    clauses = []
    for clause in matrix.clauses:
        names: dict[Variable, int] = {}
        literals = tuple(
            (
                literal.polarity,
                literal.atom.symbol,
                tuple(_shape(arg, names) for arg in literal.atom.args),
            )
            for literal in clause.literals
        )
        clauses.append((clause.role, literals))
    return clauses


def _round_trip(
    tmp_path: Path, source: str, *, mark_conjecture: bool = False
) -> tuple[Matrix, Matrix]:
    problem = tmp_path / "SYN000+1.p"
    problem.write_text(source, encoding="utf-8")
    matrix = matrix_from_file(problem, mark_conjecture=mark_conjecture)
    stored = tmp_path / "stored" / "SYN000+1.p"
    write_cnf(matrix, stored, comment="test")
    return matrix, matrix_from_file(stored)


def test_a_matrix_reads_back_as_it_was_written(tmp_path: Path) -> None:
    source = (
        "fof(a1,axiom,![X,Y]:(p(X,f(Y)) => (q(Y) | X = Y))).\n"
        "fof(a2,axiom,?[Z]:r(Z,'odd name')).\n"
        "fof(c,conjecture,![U]:(q(U) => ?[V]:p(V,U))).\n"
    )

    matrix, stored = _round_trip(tmp_path, source)

    assert _canonical(stored) == _canonical(matrix)


def test_conjecture_clauses_keep_their_role(tmp_path: Path) -> None:
    source = "fof(a,axiom,p).\nfof(c,conjecture,(p & q)).\n"

    matrix, stored = _round_trip(tmp_path, source, mark_conjecture=True)

    assert any(clause.role == "conjecture" for clause in matrix.clauses)
    assert _canonical(stored) == _canonical(matrix)


def test_constants_of_every_kind_read_back_as_they_were(tmp_path: Path) -> None:
    # A distinct object stays a distinct object, a quoted numeral an atom, and
    # a real or rational a number, so the stored matrix is the parsed one.
    source = (
        "fof(a1,axiom,(p(\"Apple\") & p('0') & p(0) & p(37.5) & p(1/2)"
        " & p('AuntAgatha') & p('it\\'s') & '@<_x'(a))).\n"
        "fof(c,conjecture,q).\n"
    )

    matrix, stored = _round_trip(tmp_path, source)

    assert _canonical(stored) == _canonical(matrix)
    written = (tmp_path / "stored" / "SYN000+1.p").read_text("utf-8")
    for text in ('p("Apple")', "p('0')", "p(0)", "p(37.5)", "p(1/2)", "'@<_x'(a)"):
        assert text in written
