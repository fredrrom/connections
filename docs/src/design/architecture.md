# Architecture

The library is organised by the parts of the prover, in the order a problem
passes through them. Each part depends only on the ones before it.

| Part | Module | What it holds |
|---|---|---|
| The language | `connections.syntax` | terms, formulas, logics |
| The input | `connections.problem` | TPTP parsing (`tptp`), clausification in leanCoP's clausal form (`clausify`), the matrix with its indexes (`matrix`), matrices as TPTP cnf (`cnf`), the corpora (`corpora`) |
| The transition systems | `connections.dynamics` | the labels of steps (`labels`), the substitution of a tableau (`bindings`), regularity (`regularity`), the proof and search settings (`settings`), `Tableau` (the symmetric closure of the calculus) and `DfsTableau` (the tableau with the marks of depth-first search) |
| The policy | `connections.policies` | leanCoP's order, uniform, and the undo-biased policy |
| A run | `connections.prover` | `run` (the loop of a policy on a state, under a step budget), `replay`, `Search` |
| The verdict | `connections.szs` | the SZS status of a search |

A state offers `actions()`, the labels of its steps, in leanCoP's order, and
`apply(label)`, which makes one in place. `DfsTableau` is a `Tableau`: every
step of depth-first search is a step of the symmetric closure with the same
label, and its `apply` makes the step on the tableau before it updates the
marks. A policy is any callable from a state and its actions to one of them.

A search is recorded as its labels. The state is deterministic, so replaying
the labels rebuilds every state and its actions, and every measure follows
from them: steps, undos, the proof found, the size of the action set.

`pycop` (under `packages/`) is the application: the `pycop` command, the
configuration of a run, and the comparisons with leanCoP 2.1.
