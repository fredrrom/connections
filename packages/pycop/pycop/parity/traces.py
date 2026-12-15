"""Table 3.3: our search against leanCoP 2.1's, step for step.

With leanCoP's regularity check switched on, our DFS with iterative
deepening, under leanCoP's order of inferences (``policies.leancop``),
should take exactly leanCoP 2.1's steps. leanCoP, in trace mode, prints the
name of every event of its search (``prolog.EVENTS``). Our search is run
with ``prover.run``; its labels are then replayed and each step is named as
leanCoP names it, at the point where leanCoP's code prints it
(``leancop21_swi.pl``, lines 89-124):

- an inference is ``start``, ``extension``, ``reduction`` or ``lemma`` (our
  factorization), preceded by a ``pathlim_hit`` for each extension at the
  same goal that the bound withheld and that leanCoP reached before it;
- an undo is ``backtrack``, unless a cut took the choice away, when leanCoP
  has no choice point left to backtrack into and prints nothing; it is
  preceded by ``regularity`` when the goal that forced it fails leanCoP's
  regularity check, or else by the ``pathlim_hit`` of the withheld
  extensions left at that goal;
- with cut, solving a goal prints ``cut``, for the goal and each ancestor
  it solves, innermost first;
- raising the bound of iterative deepening prints ``pathlim`` (not the
  restart of comp(k)).

leanCoP goes on printing ``cut`` and ``pathlim`` while it unwinds after a
proof, which our search, stopped at the closed tableau, does not: that tail
is dropped when it is all there is (``strip_wind_down``). Statuses come
from ``connections.szs`` and from leanCoP's result. With a step budget,
leanCoP is given the number of inferences our search made, and the events
it prints before its next inference are dropped (``strip_truncation``).
"""

from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
import json
from pathlib import Path
import statistics
import sys
import tempfile
import time
from typing import Any

from connections.dynamics import (
    ROOT,
    DfsTableau,
    Extension,
    Factorization,
    Label,
    Path as Node,
    Reduction,
    Start,
    Undo,
    leancop_admits,
)
from connections.dynamics.labels import Inference
from connections import prover
from connections.szs import status
from pycop.config import Config
from pycop.parity import prolog
from pycop.parity.runner import parse_cpus, problem_key, problems, read_rows, run_corpus

SCHEMA = "pycop.trace_parity_row.v2"
CHOICES = frozenset({"start", "extension", "reduction", "lemma"})
WIND_DOWN = frozenset({"cut", "pathlim"})
PROVED = frozenset({"Theorem", "Unsatisfiable"})
_NAMES: dict[type, str] = {
    Start: "start",
    Extension: "extension",
    Reduction: "reduction",
    Factorization: "lemma",
}


@dataclass(frozen=True, slots=True)
class Case:
    """A curated problem with leanCoP's options."""

    name: str
    source: str
    settings: tuple[str, ...]


TAUTOLOGY = "fof(c,conjecture,(p=>p)).\n"
OPEN_ATOM = "fof(c,conjecture,p).\n"
CASES: tuple[Case, ...] = (
    Case("classical_tautology", TAUTOLOGY, ("cut", "comp(7)")),
    Case("classical_open_atom", OPEN_ATOM, ("cut", "comp(7)")),
    Case("classical_tautology_no_settings", TAUTOLOGY, ()),
    Case("classical_tautology_cut_only", TAUTOLOGY, ("cut",)),
    Case("classical_open_atom_no_settings", OPEN_ATOM, ()),
    Case("classical_open_atom_comp1", OPEN_ATOM, ("cut", "comp(1)")),
)


# Our side.


def native(
    problem: Path,
    settings: Sequence[str],
    *,
    timeout_seconds: float | None,
    budget: int,
    source_dirs: Sequence[str | Path] = (),
) -> dict[str, Any]:
    """Our status on a problem, the events of our search, its time and size."""

    config = Config.from_leancop(settings, regularity="leancop", budget=budget)
    matrix = config.clausal_form.matrix(problem, source_dirs)
    x = config.initial(matrix)
    started = time.perf_counter()
    search = prover.run(x, config.make_policy(), config.budget, timeout_seconds)
    seconds = time.perf_counter() - started
    replayed = config.initial(matrix)
    assert isinstance(replayed, DfsTableau)
    return {
        "status": status(search, x).value,
        "events": events(replayed, search.labels),
        "seconds": seconds,
        "steps": search.steps,
        "inferences": search.steps - search.undos,
    }


def events(x: DfsTableau, labels: Sequence[Label]) -> list[str]:
    """leanCoP's names for the steps of a search, made from ``x`` in place."""

    names: list[str] = []
    for label in labels:
        names.extend(_before(x, label))
        bound, complete = x.bound, x.complete
        x.apply(label)
        names.extend(_after(x, label, bound, complete))
    return names


def _before(x: DfsTableau, label: Label) -> list[str]:
    if not isinstance(label, Undo):
        return ["pathlim_hit"] * len(_withheld(x, label.goal, label)) + [
            _NAMES[type(label)]
        ]
    names: list[str] = []
    goal = x.forced_by()
    if goal is not None and not x.exhausted(goal):
        if (
            goal != ROOT
            and x.settings.regularity == "leancop"
            and not leancop_admits(x, goal)
        ):
            names.append("regularity")
        else:
            names.extend(["pathlim_hit"] * len(_withheld(x, goal, None)))
    if not x.cut_covers(label.inference.goal):
        names.append("backtrack")
    return names


def _withheld(x: DfsTableau, goal: Node, until: Inference | None) -> list[Inference]:
    """The extensions at ``goal`` the bound withheld, after the last one tried
    and before ``until`` (to the end, without it), in leanCoP's order."""

    candidates = x.inferences_at(goal, x.regularity_index())
    tried = x.tried(goal)
    last = max(
        (index for index, inference in enumerate(candidates) if inference in tried),
        default=-1,
    )
    stop = len(candidates) if until is None else candidates.index(until)
    return [
        inference
        for inference in candidates[last + 1 : stop]
        if x.beyond_bound(inference)
    ]


def _after(x: DfsTableau, label: Label, bound: int | None, complete: bool) -> list[str]:
    names: list[str] = []
    if not isinstance(label, Undo) and x.dfs.cut and not complete:
        for node in [label.goal, *x.ancestors(label.goal)]:
            if node == ROOT or not x.solved(node):
                break
            names.append("cut")
    if (
        bound is not None
        and x.bound is not None
        and x.bound > bound
        and x.complete == complete
    ):
        names.append("pathlim")
    return names


# The comparison.


def row(
    problem: Path,
    settings: Sequence[str],
    *,
    root: Path | None = None,
    swipl: str = "swipl",
    timeout_seconds: float = 10.0,
    budget: int = 1_000_000,
    source_dirs: Sequence[str | Path] = (),
    keep_traces: bool = False,
) -> dict[str, Any]:
    """Both searches on one problem, compared."""

    ours = native(
        problem,
        settings,
        timeout_seconds=timeout_seconds,
        budget=budget,
        source_dirs=source_dirs,
    )
    truncated = ours["status"] == "ResourceOut"
    started = time.perf_counter()
    reference_status, reference = prolog.trace(
        problem,
        settings,
        swipl=swipl,
        timeout_seconds=timeout_seconds,
        step_limit=ours["inferences"] if truncated else None,
        source_dirs=source_dirs,
    )
    reference_seconds = time.perf_counter() - started
    native_trace: list[str] = ours["events"]
    compared = reference
    if ours["status"] == reference_status and reference_status in PROVED:
        compared = strip_wind_down(native_trace, reference)
    elif truncated and reference_status == "ResourceOut":
        compared = strip_truncation(native_trace, reference)
    # A search stopped by the clock has no trace to compare: leanCoP's is lost.
    timed_out = "Timeout" in (ours["status"], reference_status)
    result: dict[str, Any] = {
        "schema": SCHEMA,
        "problem": problem_key(problem, root),
        "settings": list(settings),
        "native_status": ours["status"],
        "reference_status": reference_status,
        "status_match": ours["status"] == reference_status,
        "trace_match": None if timed_out else native_trace == compared,
        "native_trace_length": len(native_trace),
        "reference_trace_length": len(reference),
        "tail_events_stripped": len(reference) - len(compared),
        "first_difference": None
        if timed_out
        else first_difference(native_trace, compared),
        "native_seconds": round(ours["seconds"], 6),
        "reference_seconds": round(reference_seconds, 6),
        "native_steps": ours["steps"],
        "native_inferences": ours["inferences"],
        "reference_inferences": sum(event in CHOICES for event in reference),
    }
    if keep_traces:
        result["native_trace"] = native_trace
        result["reference_trace"] = reference
    return result


def strip_wind_down(native_trace: list[str], reference: list[str]) -> list[str]:
    """leanCoP's trace without its post-proof tail, when that is all the tail is.

    Only a suffix is removed, only when our trace is a prefix of leanCoP's,
    and only when every event removed is a wind-down event (``cut``,
    ``pathlim``), so any real divergence still shows.
    """

    if len(reference) <= len(native_trace):
        return reference
    if reference[: len(native_trace)] != native_trace:
        return reference
    if not all(event in WIND_DOWN for event in reference[len(native_trace) :]):
        return reference
    return list(native_trace)


def strip_truncation(native_trace: list[str], reference: list[str]) -> list[str]:
    """leanCoP's trace cut where ours ran out of budget, when only bookkeeping follows.

    leanCoP stops before its next inference past the limit, after printing
    the backtracks and checks that lead to it; our search may stop between
    two of them. The tail is removed only when our trace is a prefix of
    leanCoP's and the tail holds no inference.
    """

    if len(reference) <= len(native_trace):
        return reference
    if reference[: len(native_trace)] != native_trace:
        return reference
    if any(event in CHOICES for event in reference[len(native_trace) :]):
        return reference
    return list(native_trace)


def first_difference(
    native_trace: list[str], reference: list[str]
) -> dict[str, object] | None:
    for index, (ours, theirs) in enumerate(zip(native_trace, reference)):
        if ours != theirs:
            return {"index": index, "native": ours, "reference": theirs}
    if len(native_trace) != len(reference):
        index = min(len(native_trace), len(reference))
        return {
            "index": index,
            "native": native_trace[index] if index < len(native_trace) else None,
            "reference": reference[index] if index < len(reference) else None,
        }
    return None


def run_cases(
    names: Sequence[str] = (),
    *,
    swipl: str = "swipl",
    timeout_seconds: float = 10.0,
    keep_traces: bool = False,
) -> list[dict[str, Any]]:
    """The curated cases, each written to a problem file and compared."""

    selected = [case for case in CASES if not names or case.name in names]
    missing = set(names) - {case.name for case in selected}
    if missing:
        raise ValueError(f"unknown cases: {sorted(missing)}")
    rows = []
    with tempfile.TemporaryDirectory() as directory:
        for case in selected:
            problem = Path(directory) / f"{case.name}.p"
            problem.write_text(case.source, encoding="utf-8")
            rows.append(
                row(
                    problem,
                    case.settings,
                    swipl=swipl,
                    timeout_seconds=timeout_seconds,
                    keep_traces=keep_traces,
                )
            )
    return rows


def summary(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Counts for the parity table, per settings."""

    by_settings: dict[tuple[str, ...], list[dict[str, Any]]] = {}
    for one in rows:
        by_settings.setdefault(tuple(one["settings"]), []).append(one)
    result: dict[str, Any] = {}
    for settings, group in sorted(by_settings.items()):
        compared = [one for one in group if "native_status" in one]
        ours = {one["problem"] for one in compared if one["native_status"] in PROVED}
        theirs = {
            one["problem"] for one in compared if one["reference_status"] in PROVED
        }
        result[",".join(settings) or "default"] = {
            "problems": len(group),
            "failed": len(group) - len(compared),
            "status_match": sum(one["status_match"] for one in compared),
            "trace_match": sum(one["trace_match"] is True for one in compared),
            "trace_not_compared": sum(one["trace_match"] is None for one in compared),
            "native_status": dict(Counter(one["native_status"] for one in compared)),
            "reference_status": dict(
                Counter(one["reference_status"] for one in compared)
            ),
            "proved": {
                "both": len(ours & theirs),
                "leancop_only": len(theirs - ours),
                "ours_only": len(ours - theirs),
            },
            "microseconds_per_inference": {
                side: _median_rate(compared, side) for side in ("native", "reference")
            },
        }
    return result


def _median_rate(rows: Sequence[dict[str, Any]], side: str) -> float | None:
    rates = [
        1e6 * one[f"{side}_seconds"] / one[f"{side}_inferences"]
        for one in rows
        if one[f"{side}_inferences"]
    ]
    return round(statistics.median(rates), 3) if rates else None


# Rows over a corpus.


def run(args: argparse.Namespace) -> int:
    root = Path(args.root)
    cpus: list[int | None] = list(parse_cpus(args.cpus)) if args.cpus else []
    if not cpus:
        cpus = [None] * args.workers

    def command(path: Path) -> list[str]:
        line = [
            sys.executable,
            "-m",
            "pycop.parity.traces",
            "one",
            str(path),
            "--root",
            str(root),
            "--timeout",
            str(args.timeout),
            "--budget",
            str(args.budget),
            "--swipl",
            args.swipl,
        ]
        for setting in args.settings:
            line += ["--setting", setting]
        for source_dir in args.source_dir:
            line += ["--source-dir", source_dir]
        return line

    def failed(key: str, status_: str, message: str) -> dict[str, Any]:
        return {
            "schema": SCHEMA,
            "problem": key,
            "settings": list(args.settings),
            "error": status_,
            "message": message,
        }

    return run_corpus(
        problems(root, args.pattern, args.limit),
        root=root,
        settings=args.settings,
        out=Path(args.out),
        cpus=cpus,
        command=command,
        wall_seconds=3 * args.timeout + 60,
        failed=failed,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pycop parity traces",
        description="Table 3.3: our search against leanCoP 2.1's, step for step.",
    )
    commands = parser.add_subparsers(dest="command")

    def common(command: argparse.ArgumentParser) -> None:
        command.add_argument("--timeout", type=float, default=10.0)
        command.add_argument("--swipl", default="swipl")

    cases = commands.add_parser("cases", help="the curated cases (the default)")
    cases.add_argument("--case", action="append", dest="cases", default=[])
    cases.add_argument("--keep-traces", action="store_true")
    common(cases)

    def problem_options(command: argparse.ArgumentParser) -> None:
        command.add_argument("--budget", type=int, default=1_000_000)
        command.add_argument("--setting", action="append", dest="settings", default=[])
        command.add_argument("--source-dir", action="append", default=[])
        common(command)

    one = commands.add_parser("one", help="the row of one problem")
    one.add_argument("problem")
    one.add_argument("--root", default=None)
    one.add_argument("--keep-traces", action="store_true")
    problem_options(one)

    corpus = commands.add_parser("run", help="rows for a corpus")
    corpus.add_argument("--root", required=True)
    corpus.add_argument("--pattern", default="*.p")
    corpus.add_argument("--limit", type=int, default=None)
    corpus.add_argument("--out", required=True)
    corpus.add_argument("--workers", type=int, default=1)
    corpus.add_argument("--cpus", default=None)
    problem_options(corpus)

    summarize = commands.add_parser("summarize", help="counts for the table")
    summarize.add_argument("rows")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command in (None, "cases"):
        rows = run_cases(
            getattr(args, "cases", []),
            swipl=getattr(args, "swipl", "swipl"),
            timeout_seconds=getattr(args, "timeout", 10.0),
            keep_traces=getattr(args, "keep_traces", False),
        )
        for one in rows:
            verdict = "ok" if one["status_match"] and one["trace_match"] else "DIFFERS"
            if one["trace_match"] is None:
                verdict = "TIMEOUT"
            print(
                f"{verdict:8} {Path(one['problem']).stem}: "
                f"status {one['native_status']}/{one['reference_status']}, "
                f"trace {one['native_trace_length']}/{one['reference_trace_length']}"
                f" (stripped {one['tail_events_stripped']}), "
                f"first difference {one['first_difference']}"
            )
        return (
            0 if all(one["status_match"] and one["trace_match"] for one in rows) else 1
        )
    if args.command == "one":
        result = row(
            Path(args.problem),
            args.settings,
            root=None if args.root is None else Path(args.root),
            swipl=args.swipl,
            timeout_seconds=args.timeout,
            budget=args.budget,
            source_dirs=args.source_dir,
            keep_traces=args.keep_traces,
        )
        print(json.dumps(result, sort_keys=True), flush=True)
        return 0
    if args.command == "run":
        return run(args)
    print(json.dumps(summary(read_rows(Path(args.rows))), indent=2, sort_keys=True))
    return 0


__all__ = [
    "CASES",
    "Case",
    "build_parser",
    "events",
    "first_difference",
    "main",
    "native",
    "row",
    "run_cases",
    "strip_truncation",
    "strip_wind_down",
    "summary",
]


if __name__ == "__main__":
    raise SystemExit(main())
