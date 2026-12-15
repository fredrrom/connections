from __future__ import annotations

from connections.dynamics import DfsSettings, DfsTableau, Tableau
from connections.policies import leancop
from connections.problem.matrix import Clause, Literal, Matrix
from connections.prover import run
from connections.syntax.formula import Atom
from connections.szs import SZSStatus, status

P = Literal(Atom("p"))
NOT_P = Literal(Atom("p"), polarity=False)


def _status(x: Tableau, budget: int = 100) -> SZSStatus:
    return status(run(x, leancop, budget), x)


def test_a_closed_tableau_proves_the_problem():
    unsatisfiable = Matrix((Clause((P,)), Clause((NOT_P,))))
    assert _status(Tableau(unsatisfiable)) is SZSStatus.UNSATISFIABLE

    theorem = Matrix((Clause((P,)), Clause((NOT_P,), role="conjecture")))
    assert _status(Tableau(theorem)) is SZSStatus.THEOREM


def test_running_out_of_steps_is_resource_out():
    matrix = Matrix((Clause((P,)), Clause((NOT_P,))))
    assert _status(Tableau(matrix), budget=0) is SZSStatus.RESOURCE_OUT


def test_no_step_left_says_no_proof_only_with_a_warrant():
    no_start = Matrix((Clause((NOT_P,), role="conjecture"),))
    complete = DfsTableau(no_start, dfs=DfsSettings(iterative_deepening=True))
    assert _status(complete) is SZSStatus.COUNTER_SATISFIABLE

    with_cut = DfsTableau(
        no_start, dfs=DfsSettings(iterative_deepening=True, cut=True)
    )
    assert _status(with_cut) is SZSStatus.GAVE_UP

    restarted = DfsTableau(
        no_start,
        dfs=DfsSettings(iterative_deepening=True, cut=True, completeness_bound=1),
    )
    assert _status(restarted) is SZSStatus.COUNTER_SATISFIABLE
