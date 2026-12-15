# pycop

Our prover as a command, with the comparisons against leanCoP 2.1 that
Chapter 3 of the dissertation reports.

```bash
uv run --package pycop pycop prove path/to/problem.p
uv run --package pycop pycop prove path/to/problem.p --leancop '[cut]'
uv run --package pycop pycop prove path/to/problem.p --config run.toml
```

## Configuration

`pycop.config.Config` is one configuration: the clausal form, the proof
settings, the search settings (or none, for the symmetric closure), the
policy and the step budget. It is read from a TOML run file or from
leanCoP's options. leanCoP is a Prolog program; its options name the
settings of our prover that model its search: `def`, `nodef`, `reo(n)` and
`conj` the clausal form, `conj` the start clauses, `cut` and `comp(k)` the
search, always with iterative deepening. `scut` is not modelled.

## Parity with leanCoP 2.1

leanCoP 2.1's sources are bundled in `packages/pycop/leancop21/`,
instrumented to print the events of its search (see its `NOTICE.md`).
SWI-Prolog must be installed.

- **Matrices** (`pycop.parity.matrices`): our clausification against
  leanCoP's, per problem, compared after renaming each clause's variables
  apart and numbering generated names. `pycop parity matrices run` writes
  one row per problem and can store our matrices as TPTP cnf;
  `summarize` gives the counts and the problems left out.
- **Traces** (`pycop.parity.traces`): with leanCoP's regularity check, our
  depth-first search with iterative deepening, under leanCoP's order,
  should take leanCoP's steps. Our search runs through
  `connections.prover.run`; its labels are replayed and named as leanCoP
  prints its events, and the two sequences are compared. `pycop parity
  traces` runs the curated cases; `one`, `run` and `summarize` work on a
  problem or a corpus.

`pycop.parity.runner` runs either over a corpus: one worker process per
problem, under time and memory limits, one JSON row per problem, resuming
where a stopped run stopped. `scripts/clausification.sh` and
`scripts/parity.sh` run them over the corpora of the experiments.
