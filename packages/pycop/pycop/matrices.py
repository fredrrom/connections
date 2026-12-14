"""Clausification parity over a corpus: leanCoP 2.1's matrix against ours.

For each problem a worker process builds leanCoP's matrix (SWI-Prolog,
through the reference translator) and ours, each under a time limit and ours
under a memory limit, and compares the two after normalising variable and
generated names. Each problem gives one JSON row in a JSON Lines file, so a
stopped run resumes where it stopped. ``summarize`` turns the rows into the
counts of Chapter 3's clausification table and the list of problems our
clausification does not pass, which are left out of every run.

Usage::

    python -m pycop.matrices run \\
        --root corpora/TPTP-v9.2.1/Problems --source-dir corpora/TPTP-v9.2.1 \\
        --pattern '*+*.p' --out rows.jsonl --cpus 0-7,10-25
    python -m pycop.matrices summarize rows.jsonl \\
        --excluded excluded.tsv
"""

from __future__ import annotations

import argparse
import hashlib
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from queue import Queue
import re
import signal
import statistics
import subprocess
import sys
import threading
import time
from typing import Any, Sequence

from pycop.parity.run_matrix_parity import (
    MatrixParityCase,
    native_dump,
    native_matrix,
    reference_matrix_dump,
)
from connections.problem.cnf import write_cnf
from connections.problem.matrix import Matrix
from pycop.runs import select_problem_paths

SCHEMA = "pycop.clausification_parity_row.v1"
_MEMORY_MARKERS = ("resource_error", "stack", "memory")
_EXAMPLES = 3
_SELF = 0  # resource.RUSAGE_SELF
_CHILDREN = -1  # resource.RUSAGE_CHILDREN
_VARIABLE = re.compile(r"'\$VAR'\((\d+)\)")


class _NativeTimeout(Exception):
    """Raised by the alarm when our clausification runs out of time."""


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

    With ``store``, our matrix, when we have one, is also written there
    as TPTP cnf (``connections.problem.cnf``) under the problem's key, and
    the row says where (``stored``).

    leanCoP's matrix is built first, in its own process, with SWI-Prolog's
    stack limit set to the memory limit. Ours is built in this process
    afterwards, under the same memory limit (Linux only) and an alarm, so
    that a failure of ours is recorded and not fatal.
    """

    case = MatrixParityCase(
        name=problem.name,
        source="",
        reference="leancop21",
        logic="classical",
        settings=tuple(settings),
    )
    baseline_mb = _peak_mb(_SELF)
    reference, reference_side = _reference_side(
        case, problem, swipl, timeout_seconds, memory_mb, source_dirs
    )
    reference_side["peak_mb"] = _peak_mb(_CHILDREN)
    matrix, native_side = _native_side(
        case, problem, timeout_seconds, memory_mb, source_dirs
    )
    native_side["peak_mb"] = _peak_mb(_SELF)
    native_side["baseline_mb"] = baseline_mb
    native = None if matrix is None else native_dump(matrix, case)
    if native is not None:
        native_side["clauses"] = native["clause_count"]
        native_side["literals"] = native["literal_count"]
    key = _problem_key(problem, root)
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
            native_only, reference_only = _diff_examples(native, reference)
            row["native_only"] = native_only
            row["reference_only"] = reference_only
    if matrix is not None and store is not None:
        row["stored"] = _store(matrix, problem, store / key, key)
    return row


def _store(matrix: Matrix, problem: Path, target: Path, key: str) -> dict[str, Any]:
    start = time.monotonic()
    write_cnf(matrix, target, comment=f"{key}: matrix in TPTP cnf (connections)")
    return {
        "path": key,
        "source_sha256": hashlib.sha256(problem.read_bytes()).hexdigest(),
        "source_has_conjecture": matrix.source_has_conjecture,
        "seconds": round(time.monotonic() - start, 4),
    }


def _reference_side(
    case: MatrixParityCase,
    problem: Path,
    swipl: str,
    timeout_seconds: float,
    memory_mb: int | None,
    source_dirs: Sequence[str | Path],
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    start = time.monotonic()
    try:
        dump = reference_matrix_dump(
            case,
            problem_path=problem,
            swipl=swipl,
            timeout_seconds=timeout_seconds,
            source_file_dirs=source_dirs,
            stack_limit_mb=memory_mb,
        )
    except subprocess.TimeoutExpired:
        return None, _side("timeout", start)
    except RuntimeError as error:
        message = str(error)
        status = "memory" if _mentions_memory(message) else "error"
        return None, _side(status, start, error_type="RuntimeError", message=message)
    return dump, _side("ok", start, dump=dump)


def _native_side(
    case: MatrixParityCase,
    problem: Path,
    timeout_seconds: float,
    memory_mb: int | None,
    source_dirs: Sequence[str | Path],
) -> tuple[Matrix | None, dict[str, Any]]:
    """Our matrix, timed from parsing to the last clause."""

    _limit_memory(memory_mb)
    previous = signal.signal(signal.SIGALRM, _raise_timeout)
    signal.setitimer(signal.ITIMER_REAL, timeout_seconds)
    start = time.monotonic()
    try:
        matrix = native_matrix(case, problem_path=problem, source_file_dirs=source_dirs)
    except _NativeTimeout:
        return None, _side("timeout", start)
    except MemoryError:
        return None, _side("memory", start, error_type="MemoryError")
    except Exception as error:  # every other failure is a result, not a crash
        return None, _side(
            "error", start, error_type=type(error).__name__, message=str(error)
        )
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)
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
    """The clauses with their variables renamed apart, clause by clause.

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


def _peak_mb(who: int) -> float:
    """Peak resident memory in MB: of this process, or of its largest child.

    For our side it is the peak of the worker, the Python interpreter and
    its imports included (``baseline_mb`` in the row is that part, measured
    before anything is clausified); for leanCoP's it is SWI-Prolog's peak.
    """

    import resource

    peak = resource.getrusage(who).ru_maxrss
    return round(peak / (1024 * 1024 if sys.platform == "darwin" else 1024), 1)


def _mentions_memory(message: str) -> bool:
    lowered = message.lower()
    return any(marker in lowered for marker in _MEMORY_MARKERS)


def _limit_memory(memory_mb: int | None) -> None:
    if memory_mb is None or not sys.platform.startswith("linux"):
        return
    import resource

    _, hard = resource.getrlimit(resource.RLIMIT_AS)
    resource.setrlimit(resource.RLIMIT_AS, (memory_mb * 1024 * 1024, hard))


def _raise_timeout(signum: int, frame: object) -> None:
    raise _NativeTimeout


def _problem_key(problem: Path, root: Path | None) -> str:
    if root is not None:
        try:
            return problem.resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            pass
    return problem.name


def run(args: argparse.Namespace) -> int:
    """Rows for every problem under the root not yet in the output file."""

    root = Path(args.root)
    out = Path(args.out)
    paths = select_problem_paths(
        [str(root)], pattern=args.pattern, recursive=True, limit=args.limit
    )
    done = _done_keys(out)
    if args.store is not None:
        _write_recipe(Path(args.store), args)
    todo = [
        path
        for path in paths
        if (_problem_key(path, root), tuple(args.settings)) not in done
    ]
    cpus: list[int | None] = list(_parse_cpus(args.cpus)) if args.cpus else []
    if not cpus:
        cpus = [None] * args.workers
    free: Queue[int | None] = Queue()
    for cpu in cpus:
        free.put(cpu)
    lock = threading.Lock()
    written = [0]
    started = time.monotonic()
    print(
        f"{len(paths)} problems, {len(paths) - len(todo)} done, "
        f"{len(todo)} to run on {len(cpus)} workers",
        flush=True,
    )

    def task(path: Path) -> None:
        cpu = free.get()
        try:
            row = _run_worker(path, root, cpu, args)
        finally:
            free.put(cpu)
        with lock:
            with out.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(row, sort_keys=True) + "\n")
            if "stored" in row and args.store is not None:
                _append_manifest(Path(args.store), row)
            written[0] += 1
            if written[0] % 100 == 0 or written[0] == len(todo):
                elapsed = time.monotonic() - started
                print(f"{written[0]}/{len(todo)} in {elapsed:.0f} s", flush=True)

    with ThreadPoolExecutor(max_workers=len(cpus)) as executor:
        list(executor.map(task, todo))
    return 0


def _run_worker(
    path: Path, root: Path, cpu: int | None, args: argparse.Namespace
) -> dict[str, Any]:
    command = [
        sys.executable,
        "-m",
        "pycop.matrices",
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
        command += ["--memory-mb", str(args.memory_mb)]
    if args.store is not None:
        command += ["--store", args.store]
    for setting in args.settings:
        command += ["--setting", setting]
    for source_dir in args.source_dir:
        command += ["--source-dir", source_dir]
    if cpu is not None and sys.platform.startswith("linux"):
        command = ["taskset", "-c", str(cpu), *command]
    key = _problem_key(path, root)
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=2 * args.timeout + 60,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return _failed_row(key, args.settings, "worker_timeout", "")
    for line in reversed(completed.stdout.splitlines()):
        if line.startswith("{"):
            return json.loads(line)
    detail = (completed.stderr.strip().splitlines() or [""])[-1][:300]
    return _failed_row(
        key, args.settings, f"worker_exit_{completed.returncode}", detail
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


def _failed_row(
    key: str, settings: Sequence[str], status: str, message: str
) -> dict[str, Any]:
    side = {"status": status, "seconds": None, "clauses": None, "literals": None}
    return {
        "schema": SCHEMA,
        "problem": key,
        "settings": list(settings),
        "reference": dict(side),
        "native": {**side, "message": message},
        "match": None,
        "native_only": [],
        "reference_only": [],
    }


def _done_keys(out: Path) -> set[tuple[str, tuple[str, ...]]]:
    if not out.exists():
        return set()
    keys = set()
    for line in out.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            keys.add((row["problem"], tuple(row["settings"])))
    return keys


def _parse_cpus(text: str) -> list[int]:
    cpus: list[int] = []
    for part in text.split(","):
        if "-" in part:
            low, high = part.split("-")
            cpus.extend(range(int(low), int(high) + 1))
        elif part:
            cpus.append(int(part))
    return cpus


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
    return {
        "median": statistics.median(numbers),
        "max": max(numbers),
    }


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


def _read_rows(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Clausification parity over a corpus: leanCoP 2.1 against ours."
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
    rows = _read_rows(Path(args.rows))
    print(json.dumps(summary(rows), indent=2, sort_keys=True))
    if args.excluded is not None:
        lines = ["\t".join(entry) for entry in excluded(rows)]
        Path(args.excluded).write_text(
            "".join(line + "\n" for line in lines), encoding="utf-8"
        )
    return 0


__all__ = ["build_parser", "excluded", "main", "one_row", "summary"]


if __name__ == "__main__":
    raise SystemExit(main())
