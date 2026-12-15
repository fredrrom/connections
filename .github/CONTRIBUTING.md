# Contributing

`connections` is a prover for clausal connection tableaux in classical
first-order logic, built as a library. `pycop` is its command and its
comparisons with leanCoP 2.1.

## Development Setup

Use `uv` for local development.

The development workflow, normal checks, documentation commands, parity
diagnostics, corpus runners, and profiling commands are documented in
[`docs/src/guides/development.md`](../docs/src/guides/development.md).

The fast local checks are:

```bash
uv run pytest tests
uv run --package pycop pytest packages/pycop/tests
uv run ruff check .
uv run ty check
uv run --group docs mkdocs build --strict -f docs/mkdocs.yml
```

Do not edit the bundled leanCoP 2.1 sources under
`packages/pycop/leancop21/`. Local SWI-Prolog compatibility adapters belong
under `packages/pycop/leancop21/helpers/`. leanCoP is Jens Otten's, under
the GNU General Public License; its provenance and the file carrying local
parity instrumentation are recorded in `packages/pycop/leancop21/NOTICE.md`,
which must be updated alongside any further change.

## Release Checklist

Use the relevant `docs/src/changelog.md` section as the GitHub release body. Do not tag
or publish a release until the release checklist has been run and reviewed.
