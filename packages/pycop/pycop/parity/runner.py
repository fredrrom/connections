"""Running a comparison over a corpus: one worker process per problem.

Each problem is run in its own process, pinned to a CPU on Linux, under a
wall-clock limit; the process prints one JSON row, which is appended to a
JSON Lines file. A stopped run resumes where it stopped: a problem whose row
is in the file, under the same settings, is not run again. The helpers for
the worker side (a memory limit, an alarm, peak memory) are here as well.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
from pathlib import Path
from queue import Queue
import signal
import subprocess
import sys
import threading
import time
from typing import Any

SELF = 0  # resource.RUSAGE_SELF
CHILDREN = -1  # resource.RUSAGE_CHILDREN


class Timeout(Exception):
    """Raised by ``alarm`` when the time is up."""


def problems(root: Path, pattern: str = "*.p", limit: int | None = None) -> list[Path]:
    """The problem files under ``root``, sorted."""

    paths = sorted({path.resolve() for path in root.rglob(pattern) if path.is_file()})
    return paths if limit is None else paths[:limit]


def problem_key(problem: Path, root: Path | None) -> str:
    """The problem's path relative to the corpus root, its name otherwise."""

    if root is not None:
        try:
            return problem.resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            pass
    return problem.name


def parse_cpus(text: str) -> list[int]:
    """``0-7,10-25`` as a list of CPUs."""

    cpus: list[int] = []
    for part in text.split(","):
        if "-" in part:
            low, high = part.split("-")
            cpus.extend(range(int(low), int(high) + 1))
        elif part:
            cpus.append(int(part))
    return cpus


def read_rows(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def done_keys(out: Path) -> set[tuple[str, tuple[str, ...]]]:
    """The (problem, settings) pairs already in a rows file."""

    if not out.exists():
        return set()
    return {(row["problem"], tuple(row["settings"])) for row in read_rows(out)}


def run_corpus(
    paths: Sequence[Path],
    *,
    root: Path,
    settings: Sequence[str],
    out: Path,
    cpus: Sequence[int | None],
    command: Callable[[Path], list[str]],
    wall_seconds: float,
    failed: Callable[[str, str, str], dict[str, Any]],
    after_row: Callable[[dict[str, Any]], None] | None = None,
) -> int:
    """A row for every problem not yet in ``out``, on ``len(cpus)`` workers.

    ``command`` is the worker's command line for a problem; ``failed`` the
    row of a problem whose worker died or ran past ``wall_seconds``
    (problem key, status, message).
    """

    done = done_keys(out)
    todo = [
        path for path in paths if (problem_key(path, root), tuple(settings)) not in done
    ]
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
            row = _worker(path, root, cpu, command, wall_seconds, failed)
        finally:
            free.put(cpu)
        with lock:
            with out.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(row, sort_keys=True) + "\n")
            if after_row is not None:
                after_row(row)
            written[0] += 1
            if written[0] % 100 == 0 or written[0] == len(todo):
                elapsed = time.monotonic() - started
                print(f"{written[0]}/{len(todo)} in {elapsed:.0f} s", flush=True)

    with ThreadPoolExecutor(max_workers=max(1, len(cpus))) as executor:
        list(executor.map(task, todo))
    return 0


def _worker(
    path: Path,
    root: Path,
    cpu: int | None,
    command: Callable[[Path], list[str]],
    wall_seconds: float,
    failed: Callable[[str, str, str], dict[str, Any]],
) -> dict[str, Any]:
    line = command(path)
    if cpu is not None and sys.platform.startswith("linux"):
        line = ["taskset", "-c", str(cpu), *line]
    key = problem_key(path, root)
    try:
        completed = subprocess.run(
            line, capture_output=True, text=True, timeout=wall_seconds, check=False
        )
    except subprocess.TimeoutExpired:
        return failed(key, "worker_timeout", "")
    for output in reversed(completed.stdout.splitlines()):
        if output.startswith("{"):
            return json.loads(output)
    detail = (completed.stderr.strip().splitlines() or [""])[-1][:300]
    return failed(key, f"worker_exit_{completed.returncode}", detail)


# The worker side.


def limit_memory(memory_mb: int | None) -> None:
    """Limit this process's address space (Linux only)."""

    if memory_mb is None or not sys.platform.startswith("linux"):
        return
    import resource

    _, hard = resource.getrlimit(resource.RLIMIT_AS)
    resource.setrlimit(resource.RLIMIT_AS, (memory_mb * 1024 * 1024, hard))


@contextmanager
def alarm(seconds: float | None) -> Iterator[None]:
    """Raise ``Timeout`` in the block after ``seconds`` of wall-clock time."""

    if seconds is None:
        yield
        return

    def ring(signum: int, frame: object) -> None:
        raise Timeout

    previous = signal.signal(signal.SIGALRM, ring)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def peak_mb(who: int) -> float:
    """Peak resident memory in MB: of this process, or of its largest child."""

    import resource

    peak = resource.getrusage(who).ru_maxrss
    return round(peak / (1024 * 1024 if sys.platform == "darwin" else 1024), 1)


__all__ = [
    "CHILDREN",
    "SELF",
    "Timeout",
    "alarm",
    "done_keys",
    "limit_memory",
    "parse_cpus",
    "peak_mb",
    "problem_key",
    "problems",
    "read_rows",
    "run_corpus",
]
