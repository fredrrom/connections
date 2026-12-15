from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from connections.problem.clausify.translate import (
    ClausificationTranslationMode,
    clausify,
)
from connections.syntax.logic import Domain, Logic
from connections.problem.deep import call_with_deep_stack
from connections.problem.matrix import Matrix
from connections.problem.clausify.tracing import TRACE_LEVEL, clausification_trace_logger, trace


def matrix_from_file(
    path: str | Path,
    *,
    translation: ClausificationTranslationMode = "default",
    reorder: int = 0,
    mark_conjecture: bool = False,
    logic: Logic = "classical",
    domain: Domain = "constant",
    source_file_dirs: Iterable[str | Path] = (),
) -> Matrix:
    """Load a matrix from a source file using the native parser and translator.

    Parsing and clausification run on a deep stack
    (``connections.problem.deep``), so that a problem with thousands of
    axioms is limited by time and memory only, not by Python's recursion
    limit.

    The returned matrix carries its logic/domain stamp: they are part of omega's
    identity, since they parameterize admissibility and the accepting set.
    """

    resolved_source_file_dirs = tuple(
        Path(directory).resolve() for directory in source_file_dirs
    )

    from connections.problem.tptp.parser import parse_tptp_file

    if clausification_trace_logger.isEnabledFor(TRACE_LEVEL):
        trace(clausification_trace_logger, "%s", "matrix.from_file.start")

    def build() -> Matrix:
        parsed = parse_tptp_file(path, source_roots=resolved_source_file_dirs)
        return clausify(
            parsed,
            translation=translation,
            reorder=reorder,
            mark_conjecture=mark_conjecture,
            logic=logic,
        )

    matrix = call_with_deep_stack(build)
    matrix.logic = logic
    matrix.domain = domain
    if clausification_trace_logger.isEnabledFor(TRACE_LEVEL):
        trace(clausification_trace_logger, "%s", "matrix.from_file.done")
    return matrix


__all__ = ["matrix_from_file"]
