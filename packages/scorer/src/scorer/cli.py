"""Command line: collect the decision store, check it, audit it.

``scorer collect`` runs π_leanCoP over a corpus and stores each proof as
its action sequence, with the replay checksums on every surface and the
problem's split. ``scorer verify`` replays every proof again and compares
the checksums, which catches code that changed the candidates. ``scorer
audit`` runs the separating-power audit for one graph variant and one
network mirror.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from collections.abc import Sequence
from pathlib import Path

from connections.environment.state import State
from connections.environment.tableau import Tableau
from connections.interaction.run import build_state
from imitation.cli import select_problems
from imitation.profile import add_profile_arguments, profile, profile_from_args
from imitation.provenance import provenance
from imitation.tasks import holdout_split

from scorer.audit import audit, write_audit
from scorer.decisions import (
    ProofRecord,
    ReplayError,
    checksum,
    find_proof,
    proof_steps,
    read_store,
    replay,
    replay_summary,
    write_store,
)
from scorer.surfaces import SURFACES
from scorer.variants import GRAPHS, MIRRORS

logger = logging.getLogger("scorer")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="scorer", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    collect = commands.add_parser(
        "collect", help="Collect π_leanCoP's proofs as a decision store."
    )
    collect.add_argument("corpus", type=Path, help="Problem directory.")
    collect.add_argument("--out", type=Path, required=True, help="Store directory.")
    collect.add_argument("--pattern", default="*.p")
    collect.add_argument(
        "--steps", type=int, default=1000, help="Step budget per problem."
    )
    collect.add_argument(
        "--timeout", type=float, default=120.0, help="Seconds per problem."
    )
    collect.add_argument(
        "--seed", type=int, default=0, help="Split seed, as imitation's."
    )
    collect.add_argument(
        "--holdout", type=float, default=0.2, help="Test share of the corpus."
    )
    collect.add_argument(
        "--validation",
        type=float,
        default=0.2,
        help="Validation share of the training problems.",
    )
    collect.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Only the first N problems in split order.",
    )
    add_profile_arguments(collect)

    verify = commands.add_parser(
        "verify", help="Replay every stored proof and compare checksums."
    )
    verify.add_argument("store", type=Path)

    run = commands.add_parser(
        "audit", help="Separating-power audit of a graph variant under a mirror."
    )
    run.add_argument("store", type=Path)
    run.add_argument("--graph", choices=sorted(GRAPHS), required=True)
    run.add_argument("--mirror", choices=sorted(MIRRORS), required=True)
    run.add_argument("--surfaces", nargs="+", choices=SURFACES, default=list(SURFACES))
    run.add_argument("--rounds", type=int, default=8)
    run.add_argument("--splits", nargs="+", default=["train", "validation"])
    run.add_argument("--limit", type=int, default=None)
    run.add_argument("--out", type=Path, required=True)

    inv = commands.add_parser(
        "invariance", help="Renaming, reordering and the argument swap."
    )
    inv.add_argument("store", type=Path)
    inv.add_argument(
        "--problems", type=int, default=100, help="Sampled training proofs."
    )
    inv.add_argument("--seed", type=int, default=0)
    inv.add_argument("--rounds", type=int, default=4)
    inv.add_argument("--out", type=Path, required=True)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    if args.command == "collect":
        return _collect(args)
    if args.command == "verify":
        return _verify(args)
    if args.command == "invariance":
        return _invariance(args)
    return _audit(args)


def _collect(args: argparse.Namespace) -> int:
    chosen = profile_from_args(args)
    root = args.corpus.resolve()
    problems = select_problems(root, pattern=args.pattern, limit=None, seed=args.seed)
    train, test = holdout_split(problems, holdout_fraction=args.holdout, seed=args.seed)
    fit, validation = holdout_split(
        train, holdout_fraction=args.validation, seed=args.seed
    )
    split_of = {str(p.path): "train" for p in fit}
    split_of.update({str(p.path): "validation" for p in validation})
    split_of.update({str(p.path): "test" for p in test})
    ordered = [*fit, *validation, *test][: args.limit]
    meta = {
        "corpus_root": str(root),
        "pattern": args.pattern,
        "settings": list(chosen.settings),
        "profile": chosen.to_json(),
        "step_limit": args.steps,
        "timeout_seconds": args.timeout,
        "split": {
            "seed": args.seed,
            "holdout": args.holdout,
            "validation": args.validation,
        },
        "surfaces": list(SURFACES),
        "provenance": provenance(),
    }
    records: list[ProofRecord] = []
    started = time.monotonic()
    for count, problem in enumerate(ordered, start=1):
        path = Path(problem.path)
        relative = str(path.relative_to(root))
        try:
            closed, search_steps, elapsed = find_proof(
                problem, chosen, step_limit=args.steps, timeout_seconds=args.timeout
            )
            steps = None if closed is None else proof_steps(closed)
            replays = {}
            if closed is not None and steps is not None:
                matrix = closed.matrix
                replays = replay_summary(
                    lambda: State(matrix=matrix, tableau=Tableau()),
                    steps,
                    chosen.options,
                )
            records.append(
                ProofRecord(
                    problem=relative,
                    split=split_of[str(path)],
                    search_steps=search_steps,
                    elapsed_seconds=elapsed,
                    steps=steps,
                    replays=replays,
                )
            )
        except Exception as error:  # a parse or clausification failure is data
            records.append(
                ProofRecord(
                    problem=relative,
                    split=split_of[str(path)],
                    search_steps=0,
                    elapsed_seconds=0.0,
                    steps=None,
                    error=f"{type(error).__name__}: {error}",
                )
            )
        if count % 50 == 0 or count == len(ordered):
            solved = sum(1 for r in records if r.steps is not None)
            logger.info(
                "%d/%d problems, %d proofs, %.0f s",
                count,
                len(ordered),
                solved,
                time.monotonic() - started,
            )
            write_store(args.out, meta, records)
    write_store(args.out, meta, records)
    return 0


def _verify(args: argparse.Namespace) -> int:
    store = read_store(args.store)
    chosen = profile(store.meta["settings"])
    mismatches = 0
    checked = 0
    for record in store.records:
        if record.steps is None:
            continue
        matrix = build_state(store.problem(record), matrix_options=chosen.matrix).matrix
        for surface, stored in record.replays.items():
            try:
                trace = replay(
                    State(matrix=matrix, tableau=Tableau()),
                    record.steps,
                    surface,
                    chosen.options,
                )
                now = {"decisions": len(trace), "checksum": checksum(trace)}
            except ReplayError as error:
                now = {"error": str(error)}
            checked += 1
            if now != stored:
                mismatches += 1
                logger.warning(
                    "%s on %s: stored %s, now %s", record.problem, surface, stored, now
                )
    print(json.dumps({"replays": checked, "mismatches": mismatches}))
    return 0 if mismatches == 0 else 1


def _audit(args: argparse.Namespace) -> int:
    store = read_store(args.store)

    def progress(done: int, problem: str) -> None:
        if done % 25 == 0:
            logger.info("%d problems audited (%s)", done, problem)

    result = audit(
        store,
        GRAPHS[args.graph],
        MIRRORS[args.mirror],
        surfaces=args.surfaces,
        rounds=args.rounds,
        splits=args.splits,
        limit=args.limit,
        progress=progress,
    )
    write_audit(result, args.out)
    meta = {
        "store": str(args.store),
        "graph": args.graph,
        "mirror": args.mirror,
        "provenance": provenance(),
    }
    (Path(args.out) / "run.json").write_text(
        json.dumps(meta, indent=2) + "\n", encoding="utf-8"
    )
    return 0


def _invariance(args: argparse.Namespace) -> int:
    import random

    from scorer.invariance import (
        TRANSFORMS,
        InvarianceResult,
        binary_symbols,
        check,
        current_network,
        identity,
        swap_arguments,
        transform,
    )
    from scorer.refinement import Refiner

    store = read_store(args.store)
    chosen = profile(store.meta["settings"])
    start = chosen.options.start
    proofs = [r for r in store.proofs(("train",))]
    random.Random(args.seed).shuffle(proofs)
    sample = proofs[: args.problems]
    # Each pairing of a graph with the mirror of its network, and the
    # network itself for the current graph.
    setups = {
        "M0/m0-net": (GRAPHS["M0"], MIRRORS["m0-net"], None),
        "current/current-net": (
            GRAPHS["current"],
            MIRRORS["current-net"],
            current_network(args.seed, start),
        ),
    }
    report: dict[str, dict[str, object]] = {}
    for label, (spec, mirror, score) in setups.items():
        refiner = Refiner(mirror)
        for name in (*TRANSFORMS, "swap"):
            result = InvarianceResult()
            problems = 0
            for index, record in enumerate(sample):
                assert record.steps is not None
                matrix = build_state(
                    store.problem(record), matrix_options=chosen.matrix
                ).matrix
                if name == "swap":
                    symbols = binary_symbols(matrix)
                    if not symbols:
                        continue
                    t = identity(swap_arguments(matrix, symbols[0]), "swap")
                else:
                    t = transform(matrix, name, args.seed + index)
                check(
                    matrix,
                    record.steps,
                    t,
                    chosen.options,
                    spec=spec,
                    refiner=refiner,
                    rounds=args.rounds,
                    start=start,
                    score=score,
                    result=result,
                )
                problems += 1
            report.setdefault(label, {})[name] = {
                "problems": problems,
                **result.to_json(),
            }
            logger.info("%s %s: %s", label, name, report[label][name])
    args.out.mkdir(parents=True, exist_ok=True)
    meta = {"store": str(args.store), "rounds": args.rounds, "provenance": provenance()}
    (args.out / "invariance.json").write_text(
        json.dumps({"meta": meta, "results": report}, indent=2) + "\n", encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
