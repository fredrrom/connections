# Development

```bash
uv sync --locked --all-packages --dev --group docs
```

## Checks

Run these before sending changes:

```bash
uv run pytest tests
uv run --package pycop pytest packages/pycop/tests
uv run ruff check .
uv run ty check
uv run --group docs mkdocs build --strict -f docs/mkdocs.yml
```

None of them need an external corpus. The tests that compare with leanCoP
2.1 run when SWI-Prolog is installed and are skipped otherwise.

A change to the dynamics must also keep the search equal to leanCoP's on
the curated cases:

```bash
uv run --package pycop pycop parity traces
```

`tests/unit/dynamics/test_golden_traces.py` replays recorded walks of the
dynamics; a change that alters any step of them is a change of behaviour.

## Workspace layout

```
connections/            workspace root, and the connections distribution
├── pyproject.toml      [tool.uv.workspace] members = ["packages/*"]
├── uv.lock             one lockfile, root only
├── docs/               this site
├── src/connections/    the library
├── tests/              the library's tests
└── packages/
    └── pycop/          the prover's command, its configuration, parity with leanCoP
```

The root never depends on a member, which keeps `connections`
independently installable.

## Documentation

Source lives under `docs/src/`, configured by `docs/mkdocs.yml`:

```bash
uv run --group docs mkdocs serve -f docs/mkdocs.yml    # http://127.0.0.1:8000/
```

The reference pages are generated from docstrings; fix the docstring, not
the page.

## Artifacts

Corpus rows, profiles and parity output go under `artifacts/`, which is
gitignored.
