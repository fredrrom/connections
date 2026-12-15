"""Table 3.2: our matrices against leanCoP 2.1's, over a corpus.

For each problem a worker process builds leanCoP's matrix (its translator in
SWI-Prolog, ``prolog.matrix``) and ours (``connections.problem``), each under
a time limit and ours under a memory limit, and compares the two after
renaming each clause's variables apart and normalising generated names. Our
matrix is printed as SWI-Prolog's write_canonical prints the terms leanCoP
reads (``prolog_symbol``), so equal clauses print equal:
``identical`` (the same clauses in the same order), ``reordered`` or
``different``. Each problem gives one JSON row (schema
``pycop.clausification_parity_row.v1``); with ``--store`` our matrix is also
written as TPTP cnf, the clausified corpus the experiments read, with a
manifest and the recipe that made it. ``summarize`` turns rows into the
table's counts and the list of problems our clausification does not pass.

Usage::

    pycop parity matrices run --root corpora/raw/m2k --out m2k-default.jsonl \\
        --cpus 0-7,10-25 --timeout 60 --memory-mb 4096
    pycop parity matrices summarize m2k-default.jsonl --excluded excluded.tsv
"""

from __future__ import annotations

import argparse
from collections import Counter
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re
import statistics
import subprocess
import sys
import time
from typing import Any, Sequence

from connections.problem.cnf import write_cnf
from connections.problem.matrix import Clause, Literal, Matrix
from connections.syntax.formula import Function, Term, Variable
from pycop.config import Config
from pycop.parity import prolog
from pycop.parity.runner import (
    CHILDREN,
    SELF,
    Timeout,
    alarm,
    limit_memory,
    parse_cpus,
    peak_mb,
    problem_key,
    problems,
    read_rows,
    run_corpus,
)

SCHEMA = "pycop.clausification_parity_row.v1"
_MEMORY_MARKERS = ("resource_error", "stack", "memory")
_EXAMPLES = 3
_VARIABLE = re.compile(r"'\$VAR'\((\d+)\)")
_GENERATED = re.compile(r"\b(p_defini|c_skolem|f_skolem)\((\d+)")


def one_row(
    problem: Path,
    *,
    root: Path | None = None,
    settings: Sequence[str] = (),
    timeout_seconds: float = 60.0,
    memory_mb: int | None = None,
    source_dirs: Sequence[str | Path] = (),
    swipl: str = "swipl",
    store: Path | None = None,
) -> dict[str, Any]:
    """Both matrices of one problem, their status, sizes and comparison.

    leanCoP's matrix is built first, in its own process, with SWI-Prolog's
    stack limit set to the memory limit. Ours is built in this process
    afterwards, under the same memory limit (Linux only) and an alarm, so
    that a failure of ours is recorded and not fatal. With ``store``, our
    matrix is also written there as TPTP cnf under the problem's key.
    """

    baseline_mb = peak_mb(SELF)
    reference, reference_side = _reference_side(
        problem, settings, swipl, timeout_seconds, memory_mb, source_dirs
    )
    reference_side["peak_mb"] = peak_mb(CHILDREN)
    matrix, native_side = _native_side(
        problem, settings, timeout_seconds, memory_mb, source_dirs
    )
    native_side["peak_mb"] = peak_mb(SELF)
    native_side["baseline_mb"] = baseline_mb
    native = None if matrix is None else _dump(_print_matrix(matrix))
    if native is not None:
        native_side["clauses"] = native["clause_count"]
        native_side["literals"] = native["literal_count"]
    key = problem_key(problem, root)
    row: dict[str, Any] = {
        "schema": SCHEMA,
        "problem": key,
        "settings": list(settings),
        "reference": reference_side,
        "native": native_side,
        "match": None,
        "native_only": [],
        "reference_only": [],
    }
    if native is not None and reference is not None:
        row["match"] = _match(native, reference)
        if row["match"] == "different":
            row["native_only"], row["reference_only"] = _diff_examples(
                native, reference
            )
    if matrix is not None and store is not None:
        row["stored"] = _store(matrix, problem, store / key, key)
    return row


def _reference_side(
    problem: Path,
    settings: Sequence[str],
    swipl: str,
    timeout_seconds: float,
    memory_mb: int | None,
    source_dirs: Sequence[str | Path],
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    start = time.monotonic()
    try:
        clauses = prolog.matrix(
            problem,
            settings,
            swipl=swipl,
            timeout_seconds=timeout_seconds,
            source_dirs=source_dirs,
            stack_limit_mb=memory_mb,
        )
    except subprocess.TimeoutExpired:
        return None, _side("timeout", start)
    except RuntimeError as error:
        message = str(error)
        status = "memory" if _mentions_memory(message) else "error"
        return None, _side(status, start, error_type="RuntimeError", message=message)
    dump = _dump(clauses)
    return dump, _side("ok", start, dump=dump)


def _native_side(
    problem: Path,
    settings: Sequence[str],
    timeout_seconds: float,
    memory_mb: int | None,
    source_dirs: Sequence[str | Path],
) -> tuple[Matrix | None, dict[str, Any]]:
    """Our matrix, timed from parsing to the last clause."""

    clausal_form = Config.from_leancop(settings).clausal_form
    limit_memory(memory_mb)
    start = time.monotonic()
    try:
        with alarm(timeout_seconds):
            matrix = clausal_form.matrix(problem, source_dirs)
    except Timeout:
        return None, _side("timeout", start)
    except MemoryError:
        return None, _side("memory", start, error_type="MemoryError")
    except Exception as error:  # every other failure is a result, not a crash
        return None, _side(
            "error", start, error_type=type(error).__name__, message=str(error)
        )
    return matrix, _side("ok", start)


def _side(
    status: str,
    start: float,
    *,
    dump: dict[str, Any] | None = None,
    error_type: str | None = None,
    message: str | None = None,
) -> dict[str, Any]:
    side: dict[str, Any] = {
        "status": status,
        "seconds": round(time.monotonic() - start, 4),
        "clauses": None if dump is None else dump["clause_count"],
        "literals": None if dump is None else dump["literal_count"],
    }
    if error_type is not None:
        side["error_type"] = error_type
    if message is not None:
        side["message"] = (
            message.strip().splitlines()[0][:300] if message.strip() else ""
        )
    return side


def _store(matrix: Matrix, problem: Path, target: Path, key: str) -> dict[str, Any]:
    start = time.monotonic()
    write_cnf(matrix, target, comment=f"{key}: matrix in TPTP cnf (connections)")
    return {
        "path": key,
        "source_sha256": hashlib.sha256(problem.read_bytes()).hexdigest(),
        "source_has_conjecture": matrix.source_has_conjecture,
        "seconds": round(time.monotonic() - start, 4),
    }


# The comparison.


def _dump(clauses: Sequence[str]) -> dict[str, Any]:
    normalized = _normalize_generated_names(clauses)
    return {
        "normalized_clauses": normalized,
        "clause_count": len(clauses),
        "literal_count": sum(_literal_count(clause) for clause in clauses),
    }


def _match(native: dict[str, Any], reference: dict[str, Any]) -> str:
    ours = _renamed_clauses(native)
    theirs = _renamed_clauses(reference)
    if ours == theirs:
        return "identical"
    if Counter(ours) == Counter(theirs):
        return "reordered"
    return "different"


def _diff_examples(
    native: dict[str, Any], reference: dict[str, Any]
) -> tuple[list[str], list[str]]:
    ours = Counter(_renamed_clauses(native))
    theirs = Counter(_renamed_clauses(reference))
    native_only = [clause[:300] for clause in (ours - theirs).elements()][:_EXAMPLES]
    reference_only = [clause[:300] for clause in (theirs - ours).elements()][:_EXAMPLES]
    return native_only, reference_only


def _renamed_clauses(dump: dict[str, Any]) -> list[str]:
    """The clauses with each clause's variables numbered from zero.

    The dumps number variables across the whole matrix, so one extra
    variable early on shifts every later number. A clause's variables are
    its own (the prover copies a clause before using it), so equality up to
    renaming is equality after numbering each clause's variables from zero
    in order of first occurrence.
    """

    return [_rename_clause(clause) for clause in dump["normalized_clauses"]]


def _rename_clause(clause: str) -> str:
    numbers: dict[str, int] = {}

    def renumber(found: re.Match[str]) -> str:
        number = numbers.setdefault(found.group(1), len(numbers))
        return f"'$VAR'({number})"

    return _VARIABLE.sub(renumber, clause)


def _normalize_generated_names(clauses: Sequence[str]) -> list[str]:
    """Conjecture markers dropped; definitional and Skolem names numbered in order."""

    marked = [clause for clause in map(_without_markers, clauses) if clause is not None]
    generated = sorted(
        {found.group(2) for clause in marked for found in _GENERATED.finditer(clause)},
        key=int,
    )
    numbers = {name: index for index, name in enumerate(generated)}

    def replace(found: re.Match[str]) -> str:
        return f"{found.group(1)}('$GEN'({numbers[found.group(2)]})"

    return [_GENERATED.sub(replace, clause) for clause in marked]


def _without_markers(clause: str) -> str | None:
    """The clause without leanCoP's conjecture marker ``#``; None if nothing is left."""

    text = clause.strip()
    if not (text.startswith("[") and text.endswith("]")) or text == "[]":
        return text
    literals = [
        literal
        for literal in _top_level_items(text[1:-1])
        if literal not in {"#", "-(#)"}
    ]
    if not literals:
        return None
    return "[" + ",".join(literals) + "]"


def _top_level_items(text: str) -> list[str]:
    items: list[str] = []
    depth = 0
    start = 0
    for index, char in enumerate(text):
        if char in "([":
            depth += 1
        elif char in ")]":
            depth -= 1
        elif char == "," and depth == 0:
            items.append(text[start:index].strip())
            start = index + 1
    items.append(text[start:].strip())
    return items


def _literal_count(clause: str) -> int:
    text = clause.strip()
    if text == "[]":
        return 0
    return len(_top_level_items(text[1:-1]))


def _mentions_memory(message: str) -> bool:
    lowered = message.lower()
    return any(marker in lowered for marker in _MEMORY_MARKERS)


# Our matrix printed as leanCoP's dump prints its matrices.


class _Printer:
    def __init__(self) -> None:
        self._variables: dict[Variable, int] = {}

    def clause(self, clause: Clause) -> str:
        return "[" + ",".join(self.literal(literal) for literal in clause) + "]"

    def literal(self, literal: Literal) -> str:
        atom = literal.atom
        name = prolog_symbol(atom.symbol)
        text = (
            name
            if not atom.args
            else f"{name}({','.join(self.term(arg) for arg in atom.args)})"
        )
        return text if literal.polarity else f"-({text})"

    def term(self, term: Term) -> str:
        if type(term) is Variable:
            number = self._variables.setdefault(term, len(self._variables))
            return f"'$VAR'({number})"
        if type(term) is Function:
            name = prolog_symbol(term.symbol)
            if not term.args:
                return name
            return f"{name}({','.join(self.term(arg) for arg in term.args)})"
        raise TypeError(f"unsupported term: {term!r}")


# A symbol as SWI-Prolog's write_canonical prints the term leanCoP reads.
#
# leanCoP reads a TPTP problem with Prolog's reader and its dump prints the
# matrix with write_canonical. Our symbols are TPTP text (the parser's
# canonical_symbol), so each is printed as that Prolog term prints: an atom
# quoted exactly when Prolog would quote it, a distinct object as a string,
# and a number as the number (or compound) Prolog's reader makes of the same
# text. Checked against SWI-Prolog 9 and 10.

_SYMBOL_CHARS = frozenset("#$&*+-./:<=>?@^~\\")
_SOLO = frozenset({"!", ";", "{}"})
_NUMBER = re.compile(
    r"[+-]?(?:[0-9]+\.[0-9]+(?:[eE][+-]?[0-9]+)?|[0-9]+[eE][+-]?[0-9]+"
    r"|[0-9]+/[1-9][0-9]*|[0-9]+)"
)
_ESCAPE = re.compile(r"\\(.)", re.DOTALL)


def prolog_symbol(symbol: str) -> str:
    """How write_canonical prints the Prolog term of a TPTP symbol."""

    if symbol.startswith('"') and symbol.endswith('"') and len(symbol) > 1:
        return _quoted(_ESCAPE.sub(r"\1", symbol[1:-1]), '"')
    if symbol.startswith("'") and symbol.endswith("'") and len(symbol) > 1:
        return prolog_atom(_ESCAPE.sub(r"\1", symbol[1:-1]))
    if _NUMBER.fullmatch(symbol):
        return prolog_number(symbol)
    return prolog_atom(symbol)


def prolog_atom(name: str) -> str:
    """An atom as write_canonical prints it: quoted unless it reads back bare."""

    if name in _SOLO:
        return name
    if name and name[0].islower() and all(c.isalnum() or c == "_" for c in name):
        return name
    if (
        name
        and all(c in _SYMBOL_CHARS for c in name)
        and name != "."
        and not name.startswith("/*")
    ):
        return name
    return _quoted(name, "'")


def prolog_number(text: str) -> str:
    """The term Prolog reads from TPTP number text, as write_canonical prints it.

    ``-5`` is a negative integer but ``+5`` is the compound ``+(5)``; a
    rational ``n/d`` is the compound ``/(n,d)``; a real is a float.
    """

    if "/" in text:
        numerator, denominator = text.split("/")
        return f"/({prolog_number(numerator)},{denominator})"
    if text.startswith("+"):
        return f"+({prolog_number(text[1:])})"
    if re.fullmatch(r"-?[0-9]+", text):
        return str(int(text))
    return prolog_float(float(text))


def prolog_float(value: float) -> str:
    """A float as SWI-Prolog prints it: the shortest digits that read back,
    fixed notation from 1e-4 up to (not including) 1e15, otherwise one digit,
    a point and a signed exponent."""

    sign = "-" if str(value).startswith("-") else ""
    if value == 0:
        return f"{sign}0.0"
    _, digit_tuple, exponent = Decimal(repr(abs(value))).normalize().as_tuple()
    digits = "".join(map(str, digit_tuple))
    assert isinstance(exponent, int)
    scientific = len(digits) - 1 + exponent
    if scientific >= 15 or scientific < -4:
        mantissa = digits[0] + "." + (digits[1:] or "0")
        return f"{sign}{mantissa}e{'+' if scientific >= 0 else '-'}{abs(scientific)}"
    point = scientific + 1
    if point <= 0:
        return f"{sign}0.{'0' * -point}{digits}"
    if point >= len(digits):
        return f"{sign}{digits}{'0' * (point - len(digits))}.0"
    return f"{sign}{digits[:point]}.{digits[point:]}"


def _quoted(text: str, quote: str) -> str:
    escaped = (
        text.replace("\\", "\\\\")
        .replace(quote, "\\" + quote)
        .replace("\n", "\\n")
        .replace("\t", "\\t")
    )
    return quote + escaped + quote


def _print_matrix(matrix: Matrix) -> list[str]:
    printer = _Printer()
    return [printer.clause(clause) for clause in matrix.clauses]


# Rows over a corpus.


def run(args: argparse.Namespace) -> int:
    """Rows for every problem under the root not yet in the output file."""

    root = Path(args.root)
    store = None if args.store is None else Path(args.store)
    if store is not None:
        _write_recipe(store, args)
    cpus: list[int | None] = list(parse_cpus(args.cpus)) if args.cpus else []
    if not cpus:
        cpus = [None] * args.workers

    def command(path: Path) -> list[str]:
        line = [
            sys.executable,
            "-m",
            "pycop.parity.matrices",
            "one",
            str(path),
            "--root",
            str(root),
            "--timeout",
            str(args.timeout),
            "--swipl",
            args.swipl,
        ]
        if args.memory_mb is not None:
            line += ["--memory-mb", str(args.memory_mb)]
        if args.store is not None:
            line += ["--store", args.store]
        for setting in args.settings:
            line += ["--setting", setting]
        for source_dir in args.source_dir:
            line += ["--source-dir", source_dir]
        return line

    def failed(key: str, status: str, message: str) -> dict[str, Any]:
        side = {"status": status, "seconds": None, "clauses": None, "literals": None}
        return {
            "schema": SCHEMA,
            "problem": key,
            "settings": list(args.settings),
            "reference": dict(side),
            "native": {**side, "message": message},
            "match": None,
            "native_only": [],
            "reference_only": [],
        }

    def after_row(row: dict[str, Any]) -> None:
        if "stored" in row and store is not None:
            _append_manifest(store, row)

    return run_corpus(
        problems(root, args.pattern, args.limit),
        root=root,
        settings=args.settings,
        out=Path(args.out),
        cpus=cpus,
        command=command,
        wall_seconds=2 * args.timeout + 60,
        failed=failed,
        after_row=after_row,
    )


def _write_recipe(store: Path, args: argparse.Namespace) -> None:
    """What made the stored matrices: corpus, clausal form, limits, code."""

    import datetime
    import platform

    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=False
    ).stdout.strip()
    recipe = {
        "root": str(Path(args.root).resolve()),
        "pattern": args.pattern,
        "settings": args.settings,
        "source_dirs": [str(Path(d).resolve()) for d in args.source_dir],
        "timeout_s": args.timeout,
        "memory_mb": args.memory_mb,
        "commit": commit,
        "host": platform.node(),
        "started": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    }
    store.mkdir(parents=True, exist_ok=True)
    (store / "corpus.json").write_text(
        json.dumps(recipe, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def _append_manifest(store: Path, row: dict[str, Any]) -> None:
    """One line per stored matrix: where it is and what it came from."""

    stored = row["stored"]
    entry = {
        "problem": row["problem"],
        "path": stored["path"],
        "settings": row["settings"],
        "source_sha256": stored["source_sha256"],
        "source_has_conjecture": stored["source_has_conjecture"],
        "clauses": row["native"]["clauses"],
        "literals": row["native"]["literals"],
        "seconds": row["native"]["seconds"],
        "peak_mb": row["native"].get("peak_mb"),
    }
    store.mkdir(parents=True, exist_ok=True)
    with (store / "manifest.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, sort_keys=True) + "\n")


# The table.


def summary(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Counts for the clausification table, per settings."""

    by_settings: dict[tuple[str, ...], list[dict[str, Any]]] = {}
    for row in rows:
        by_settings.setdefault(tuple(row["settings"]), []).append(row)
    result: dict[str, Any] = {}
    for settings, group in sorted(by_settings.items()):
        result[",".join(settings) or "default"] = {
            "problems": len(group),
            "reference": dict(Counter(row["reference"]["status"] for row in group)),
            "native": dict(Counter(row["native"]["status"] for row in group)),
            "match": dict(
                Counter(row["match"] for row in group if row["match"] is not None)
            ),
            "native_errors": dict(
                Counter(
                    row["native"].get("error_type", "")
                    for row in group
                    if row["native"]["status"] == "error"
                )
            ),
            "seconds": {
                side: _spread(
                    row[side]["seconds"] for row in group if row[side]["status"] == "ok"
                )
                for side in ("reference", "native")
            },
            "clauses": _spread(
                row["native"]["clauses"]
                for row in group
                if row["native"]["status"] == "ok"
            ),
        }
    return result


def _spread(values: Any) -> dict[str, float] | None:
    numbers = [value for value in values if value is not None]
    if not numbers:
        return None
    return {"median": statistics.median(numbers), "max": max(numbers)}


def excluded(rows: Sequence[dict[str, Any]]) -> list[tuple[str, str, str, str]]:
    """The problems our clausification does not pass, with the reason."""

    return sorted(
        (
            row["problem"],
            ",".join(row["settings"]) or "default",
            row["native"]["status"],
            row["native"].get("error_type", ""),
        )
        for row in rows
        if row["native"]["status"] != "ok"
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pycop parity matrices",
        description="Table 3.2: our clausification against leanCoP 2.1's.",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    def limits(command: argparse.ArgumentParser) -> None:
        command.add_argument("--timeout", type=float, default=60.0)
        command.add_argument("--memory-mb", type=int, default=None)
        command.add_argument("--swipl", default="swipl")
        command.add_argument("--setting", action="append", dest="settings", default=[])
        command.add_argument("--source-dir", action="append", default=[])
        command.add_argument(
            "--store",
            default=None,
            help="directory to store our matrices in, as TPTP cnf, with a manifest",
        )

    run_command = commands.add_parser("run", help="rows for a corpus")
    run_command.add_argument("--root", required=True)
    run_command.add_argument("--pattern", default="*.p")
    run_command.add_argument("--limit", type=int, default=None)
    run_command.add_argument("--out", required=True)
    run_command.add_argument("--workers", type=int, default=1)
    run_command.add_argument(
        "--cpus", default=None, help="CPUs to pin workers to, e.g. 0-7,10-25"
    )
    limits(run_command)

    one_command = commands.add_parser("one", help="the row of one problem")
    one_command.add_argument("problem")
    one_command.add_argument("--root", default=None)
    limits(one_command)

    summarize_command = commands.add_parser("summarize", help="counts and exclusions")
    summarize_command.add_argument("rows")
    summarize_command.add_argument("--excluded", default=None)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "run":
        return run(args)
    if args.command == "one":
        row = one_row(
            Path(args.problem),
            root=None if args.root is None else Path(args.root),
            settings=args.settings,
            timeout_seconds=args.timeout,
            memory_mb=args.memory_mb,
            source_dirs=args.source_dir,
            swipl=args.swipl,
            store=None if args.store is None else Path(args.store),
        )
        print(json.dumps(row, sort_keys=True), flush=True)
        return 0
    rows = read_rows(Path(args.rows))
    print(json.dumps(summary(rows), indent=2, sort_keys=True))
    if args.excluded is not None:
        lines = ["\t".join(entry) for entry in excluded(rows)]
        Path(args.excluded).write_text(
            "".join(line + "\n" for line in lines), encoding="utf-8"
        )
    return 0


__all__ = ["SCHEMA", "build_parser", "excluded", "main", "one_row", "summary"]


if __name__ == "__main__":
    raise SystemExit(main())
