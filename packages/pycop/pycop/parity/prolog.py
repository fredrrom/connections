"""leanCoP 2.1 under SWI-Prolog: its matrix, its trace and its status.

leanCoP 2.1's sources are in ``packages/pycop/leancop21``, with two helpers
in ``helpers/``: ``swi_compat.pl`` (SWI-Prolog compatibility) and
``matrix_dump.pl`` (prints a translated matrix). ``leancop21_swi.pl`` is
instrumented: in trace mode it prints the name of every search event
(``EVENTS``) and counts inferences against a step limit. Each call runs one
SWI-Prolog process; the ``TPTP`` environment variable points it at the
directory includes are resolved against.
"""

from __future__ import annotations

from collections.abc import Sequence
import os
from pathlib import Path
import subprocess

LEANCOP = Path(__file__).resolve().parents[2] / "leancop21"
HELPERS = LEANCOP / "helpers"

EVENTS = frozenset(
    {
        "start",
        "extension",
        "reduction",
        "lemma",
        "factorization",
        "backtrack",
        "pathlim",
        "pathlim_hit",
        "regularity",
        "cut",
        "scut",
    }
)

# leanCoP's results as SZS statuses; ResourceOut is the step limit's.
STATUS_TO_SZS = {
    "Theorem": "Theorem",
    "Non-Theorem": "CounterSatisfiable",
    "Unsatisfiable": "Unsatisfiable",
    "Satisfiable": "Satisfiable",
    "ResourceOut": "ResourceOut",
}


def matrix(
    problem: Path,
    settings: Sequence[str],
    *,
    swipl: str = "swipl",
    timeout_seconds: float,
    source_dirs: Sequence[str | Path] = (),
    stack_limit_mb: int | None = None,
) -> list[str]:
    """leanCoP's matrix of a problem, one clause per string, as Prolog prints it.

    ``stack_limit_mb`` sets SWI-Prolog's stack limit (its default is 1 GB),
    so that leanCoP can be given the memory our side gets. Raises
    ``subprocess.TimeoutExpired`` or ``RuntimeError``.
    """

    goal = (
        "set_prolog_flag(encoding,iso_latin_1),"
        f"consult({atom(HELPERS / 'swi_compat.pl')}),"
        f"consult({atom(HELPERS / 'matrix_dump.pl')}),"
        f"consult({atom(LEANCOP / 'leancop_main_trans.pl')}),"
        "compat_tptp_axiom_path(AxiomPath),"
        f"leancop_tptp2({atom(problem)},AxiomPath,[_],Formula,Conjecture),"
        "(Conjecture\\=[]->Problem1=Formula;matrix_negated(Formula,Problem1)),"
        "leancop_equal(Problem1,Problem2a),"
        "rename_equal(Problem2a,Problem2),"
        f"make_matrix(Problem2,Matrix,{options(settings)}),"
        "dump_matrix(Matrix)"
    )
    limit = [] if stack_limit_mb is None else [f"--stack-limit={stack_limit_mb}m"]
    completed = subprocess.run(
        [swipl, *limit, "-q", "-g", goal, "-t", "halt"],
        check=False,
        capture_output=True,
        env=_environment(source_dirs),
        text=True,
        timeout=timeout_seconds,
    )
    if completed.returncode != 0:
        message = completed.stderr.strip() or completed.stdout.strip()
        raise RuntimeError(f"leanCoP's translation failed: {message}")
    clauses = [
        line.removeprefix("CLAUSE ").strip()
        for line in completed.stdout.splitlines()
        if line.startswith("CLAUSE ")
    ]
    if not any(line.startswith("MATRIX ") for line in completed.stdout.splitlines()):
        raise RuntimeError(f"no matrix in leanCoP's output: {completed.stdout!r}")
    return clauses


def trace(
    problem: Path,
    settings: Sequence[str],
    *,
    swipl: str = "swipl",
    timeout_seconds: float,
    step_limit: int | None = None,
    source_dirs: Sequence[str | Path] = (),
) -> tuple[str, list[str]]:
    """leanCoP's SZS status on a problem and the events of its search.

    With ``step_limit`` leanCoP stops before its next inference past the
    limit, with status ``ResourceOut``. A run past ``timeout_seconds`` gives
    ``Timeout`` and no events.
    """

    limit = "" if step_limit is None else f"set_step_limit({step_limit}),"
    goal = (
        "set_prolog_flag(encoding,iso_latin_1),"
        "set_trace_mode(on),"
        f"{limit}"
        f"catch(leancop_main({atom(problem)},{options(settings)},Result),"
        "step_limit_reached,Result='ResourceOut'),"
        "writeln(Result)"
    )
    try:
        completed = subprocess.run(
            [
                swipl,
                "-q",
                "-s",
                str(LEANCOP / "leancop_main.pl"),
                "-g",
                goal,
                "-t",
                "halt",
            ],
            check=False,
            capture_output=True,
            env=_environment(source_dirs),
            text=True,
            timeout=timeout_seconds,
        )
    except subprocess.TimeoutExpired:
        return "Timeout", []
    if completed.returncode != 0:
        message = completed.stderr.strip() or completed.stdout.strip()
        raise RuntimeError(f"leanCoP failed: {message}")
    events = [
        line.strip() for line in completed.stdout.splitlines() if line.strip() in EVENTS
    ]
    return _status(completed.stdout), events


def _status(output: str) -> str:
    for line in reversed(output.splitlines()):
        status = line.strip().strip("'")
        if status in STATUS_TO_SZS:
            return STATUS_TO_SZS[status]
        for result, szs in STATUS_TO_SZS.items():
            if line.rstrip().endswith(f" {result}"):
                return szs
    raise RuntimeError(f"no status in leanCoP's output: {output!r}")


def atom(value: str | Path) -> str:
    """A quoted Prolog atom."""

    text = str(value)
    return "'" + text.replace("\\", "\\\\").replace("'", "\\'") + "'"


def options(settings: Sequence[str]) -> str:
    """leanCoP's options as a Prolog list."""

    return "[" + ",".join(settings) + "]"


def _environment(source_dirs: Sequence[str | Path]) -> dict[str, str] | None:
    if not source_dirs:
        return None
    environment = os.environ.copy()
    environment["TPTP"] = str(Path(source_dirs[0]).resolve())
    return environment


__all__ = [
    "EVENTS",
    "HELPERS",
    "LEANCOP",
    "STATUS_TO_SZS",
    "atom",
    "matrix",
    "options",
    "trace",
]
