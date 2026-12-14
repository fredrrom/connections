from __future__ import annotations

from pathlib import Path

import pytest

from connections.problem.clausify import matrix_from_file
from connections.problem.deep import call_with_deep_stack


def _depth(n: int) -> int:
    return 0 if n == 0 else 1 + _depth(n - 1)


def test_deep_recursion_runs_on_the_deep_stack() -> None:
    with pytest.raises(RecursionError):
        _depth(20_000)

    assert call_with_deep_stack(_depth, 20_000) == 20_000

    with pytest.raises(RecursionError):
        _depth(20_000)


def test_exceptions_reach_the_caller() -> None:
    def fail() -> None:
        raise ValueError("raised in the thread")

    with pytest.raises(ValueError, match="raised in the thread"):
        call_with_deep_stack(fail)


def test_a_long_conjunction_of_axioms_clausifies(tmp_path: Path) -> None:
    axioms = " & ".join(f"p{i}" for i in range(3000))
    problem = tmp_path / "LONG000+1.p"
    problem.write_text(f"fof(a,axiom,({axioms})).\nfof(c,conjecture,p0).\n")

    matrix = matrix_from_file(problem)

    assert len(matrix.clauses) >= 3000
