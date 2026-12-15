"""The ``pycop`` command.

``pycop prove PROBLEM`` runs one configuration of the prover on one problem
and prints its SZS status and the size of the search. ``pycop parity
matrices ...`` and ``pycop parity traces ...`` are the comparisons with
leanCoP 2.1 (Tables 3.2 and 3.3).
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

from connections.prover import run
from connections.szs import status
from pycop.config import Config

USAGE = """usage: pycop prove PROBLEM [options]
       pycop parity matrices {run,one,summarize} ...
       pycop parity traces [{cases,one,run,summarize}] ..."""


def prove_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pycop prove", description="Run the prover on one problem."
    )
    parser.add_argument("problem")
    source = parser.add_mutually_exclusive_group()
    source.add_argument(
        "--leancop",
        default="[cut,comp(7)]",
        help="leanCoP's options, modelled by our settings (default: [cut,comp(7)])",
    )
    source.add_argument("--config", default=None, help="a TOML run file")
    parser.add_argument(
        "--regularity",
        choices=("letz", "leancop", "none"),
        default="letz",
        help="the regularity check with --leancop (default: Letz and Stenz's)",
    )
    parser.add_argument("--budget", type=int, default=None, help="the step budget H")
    parser.add_argument("--timeout", type=float, default=None, help="seconds")
    parser.add_argument("--source-dir", action="append", default=[])
    return parser


def prove(argv: list[str]) -> int:
    args = prove_parser().parse_args(argv)
    if args.config is not None:
        config = Config.from_toml(Path(args.config))
    else:
        config = Config.from_leancop(args.leancop, regularity=args.regularity)
    budget = config.budget if args.budget is None else args.budget
    problem = Path(args.problem)
    matrix = config.clausal_form.matrix(problem, args.source_dir)
    x = config.initial(matrix)
    search = run(x, config.make_policy(), budget, args.timeout)
    print(f"% SZS status {status(search, x).value} for {problem.name}")
    print(
        f"% steps {search.steps} (undos {search.undos}), "
        f"{search.seconds:.3f} s, verdict {search.verdict}"
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments[:1] == ["prove"]:
        return prove(arguments[1:])
    if arguments[:2] == ["parity", "matrices"]:
        from pycop.parity.matrices import main as matrices

        return matrices(arguments[2:])
    if arguments[:2] == ["parity", "traces"]:
        from pycop.parity.traces import main as traces

        return traces(arguments[2:])
    print(USAGE, file=sys.stderr)
    return 0 if arguments[:1] in (["-h"], ["--help"]) else 2


__all__ = ["main", "prove", "prove_parser"]


if __name__ == "__main__":
    raise SystemExit(main())
