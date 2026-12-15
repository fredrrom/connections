# Install

This repository is a [uv](https://docs.astral.sh/uv/) workspace.
`connections` is the library at the root; `pycop` is a member under
`packages/`.

## From a checkout

```bash
git clone https://github.com/fredrrom/connections
cd connections
uv sync
```

`uv sync` resolves the whole workspace against the single root `uv.lock`.
For development work, add the groups:

```bash
uv sync --dev --group docs
```

## Just the library

`connections` depends only on `lark`:

```bash
uv add connections
```

It ships one utility script, `connections-download-corpora`, which fetches
the standard corpora into `corpora/raw/` at the workspace root
(`corpora/clausified/` holds their matrices; both are kept out of git).

## Python

Python 3.11 or later.

## Optional external tools

Neither is needed for the normal checks:

- **SWI-Prolog** (`swipl` on `PATH`) for the comparisons with leanCoP 2.1
  in [pycop](../packages/pycop.md).
- **A benchmark corpus** such as TPTP for corpus runs. Nothing reads a corpus
  path from the environment.
