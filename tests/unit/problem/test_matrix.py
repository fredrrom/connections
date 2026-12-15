from __future__ import annotations

from connections.syntax.formula import Atom, Function, Prefix, Variable
from connections.problem.matrix import Clause, Literal, Matrix, SignedPredicateSymbol


def _assert_matrix_indices_consistent(matrix: Matrix) -> None:
    expected_graph: dict[SignedPredicateSymbol, list[tuple[int, int]]] = {}
    expected_positive: list[int] = []
    expected_conjecture: list[int] = []

    for clause_idx, clause in enumerate(matrix.clauses):
        if all(lit.polarity for lit in clause.literals):
            expected_positive.append(clause_idx)
        if clause.role == "conjecture":
            expected_conjecture.append(clause_idx)
        for lit_idx, lit in enumerate(clause.literals):
            expected_graph.setdefault(lit.signed_symbol, []).append(
                (clause_idx, lit_idx)
            )

    expected_graph_frozen = {key: tuple(value) for key, value in expected_graph.items()}
    assert matrix.connection_graph == expected_graph_frozen
    assert matrix.positive_clauses == tuple(expected_positive)
    assert matrix.conjecture_clauses == tuple(expected_conjecture)


def test_matrix_basic_indexing_and_iteration():
    lit = Literal(atom=Atom("p"), polarity=True)
    clause = Clause((lit,))
    matrix = Matrix((clause,))
    assert len(matrix) == 1
    assert matrix[0] == clause
    assert matrix[0, 0] == lit
    assert list(iter(matrix)) == [clause]
    _assert_matrix_indices_consistent(matrix)


def test_clause_tracks_groundedness():
    ground_clause = Clause((Literal(atom=Atom("p", (Function("a"),))),))
    nonground_clause = Clause((Literal(atom=Atom("p", (Variable("X"),))),))

    assert ground_clause.is_ground is True
    assert nonground_clause.is_ground is False


def test_clause_carries_free_variables():
    prefix = Prefix((Function("a"),))
    variable = Variable("X", prefix=prefix)
    clause = Clause(
        (Literal(atom=Atom("p", (Variable("X"),))),), free_variables=(variable,)
    )

    assert clause.free_variables == (variable,)


def test_matrix_role_indexes_expose_positive_and_conjecture_clauses():
    pos = Clause((Literal(atom=Atom("p"), polarity=True),))
    neg = Clause((Literal(atom=Atom("q"), polarity=False),))
    conj = Clause((Literal(atom=Atom("r"), polarity=True),), role="conjecture")
    matrix = Matrix((pos, neg, conj))
    _assert_matrix_indices_consistent(matrix)
    assert matrix.positive_clauses == (0, 2)
    assert matrix.conjecture_clauses == (2,)

def test_matrix_tracks_positive_and_conjecture_clauses_on_direct_init():
    pos = Clause((Literal(atom=Atom("p"), polarity=True),), role="axiom")
    neg = Clause((Literal(atom=Atom("n"), polarity=False),), role="axiom")
    conj = Clause((Literal(atom=Atom("c"), polarity=True),), role="conjecture")
    matrix = Matrix((pos, neg, conj))
    _assert_matrix_indices_consistent(matrix)
    assert matrix.positive_clauses == (0, 2)
    assert matrix.conjecture_clauses == (2,)


def test_digest_distinguishes_prefix_annotations():
    """str(literal) omits the prefix, so the digest must hash it separately:
    two prefix-annotated matrices with equal atoms are different omegas."""
    from connections.syntax.formula import Function, Prefix

    plain = Matrix((Clause((Literal(atom=Atom("p")),)),))
    prefixed = Matrix(
        (Clause((Literal(atom=Atom("p"), prefix=Prefix((Function("w"),))),)),)
    )

    assert plain != prefixed
    assert plain.digest() != prefixed.digest()


def test_digest_distinguishes_free_variable_lists():
    from connections.syntax.formula import Variable

    bare = Matrix((Clause((Literal(atom=Atom("p", (Variable("X"),))),)),))
    constrained = Matrix(
        (
            Clause(
                (Literal(atom=Atom("p", (Variable("X"),))),),
                free_variables=(Variable("X"),),
            ),
        )
    )

    assert bare != constrained
    assert bare.digest() != constrained.digest()
