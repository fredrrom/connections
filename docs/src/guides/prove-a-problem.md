# Prove a problem

## The command

```bash
uv run --package pycop pycop prove examples/socrates.p
# % SZS status Theorem for socrates.p
# % steps 5 (undos 1), 0.000 s, verdict proved
```

By default this is depth-first search with iterative deepening, cut and
comp(7), under leanCoP's order: the settings that model leanCoP 2.1's
default options. Other leanCoP options, or a run file:

```bash
uv run --package pycop pycop prove problem.p --leancop '[conj,cut]'
uv run --package pycop pycop prove problem.p --config run.toml --budget 10000
```

The run file is described in `pycop/config.py`.

## From Python

```python
from pathlib import Path

from connections.dynamics import DfsSettings, DfsTableau, ProofSettings
from connections.policies import leancop
from connections.problem.clausify import matrix_from_file
from connections.prover import run
from connections.szs import status

matrix = matrix_from_file(Path("examples/socrates.p"))
x = DfsTableau(
    matrix,
    ProofSettings(),
    DfsSettings(iterative_deepening=True, cut=True, completeness_bound=7),
)
search = run(x, leancop, budget=10_000)
print(status(search, x).value, search.steps)
```

`Tableau(matrix)` in place of `DfsTableau` runs on the symmetric closure
itself, where any inference nothing depends on can be undone; with
`leancop` as the policy it repeats its first choice, so use `uniform` or
`undo` from `connections.policies` there.
