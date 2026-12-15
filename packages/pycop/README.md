# pycop

Our connection prover, built on [`connections`](../../README.md), as a
command, with Chapter 3's comparisons against leanCoP 2.1.

```bash
uv run --package pycop pycop prove path/to/problem.p                  # leanCoP's [cut,comp(7)]
uv run --package pycop pycop prove path/to/problem.p --leancop '[cut]'
uv run --package pycop pycop prove path/to/problem.p --config run.toml
```

A configuration (`pycop/config.py`) is the clausal form, the proof
settings, the search settings (or `-||-` without a search), the policy and
the step budget H. It is read from a TOML run file or from leanCoP's
options. leanCoP is a Prolog program; its options name the settings of our
prover that model its search (`scut` is not modelled).

## Parity with leanCoP 2.1

leanCoP 2.1's sources are in `leancop21/`, instrumented to print the events
of its search (see `leancop21/NOTICE.md`). SWI-Prolog must be installed.

- **Matrices** (Table 3.2): our clausification against leanCoP's, per
  problem, compared up to renaming within each clause.

  ```bash
  uv run --package pycop pycop parity matrices run --root corpora/raw/m2k \
      --out m2k-default.jsonl --cpus 0-7,10-25 --timeout 60 --memory-mb 4096
  uv run --package pycop pycop parity matrices summarize m2k-default.jsonl
  ```

- **Traces** (Table 3.3): with leanCoP's regularity check, our DFS with
  iterative deepening under leanCoP's order should take leanCoP's steps.
  The curated cases run by default; corpora with `run`.

  ```bash
  uv run --package pycop pycop parity traces
  uv run --package pycop pycop parity traces one path/to/problem.p --setting cut --setting 'comp(7)'
  uv run --package pycop pycop parity traces run --root corpora/raw/m2k --out m2k.jsonl \
      --setting cut --setting 'comp(7)'
  uv run --package pycop pycop parity traces summarize m2k.jsonl
  ```

`scripts/clausification.sh` and `scripts/parity.sh` run both over the
corpora of the experiments.
