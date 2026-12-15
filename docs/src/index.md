# Connections

A prover for clausal connection tableaux in classical first-order logic,
built as a library, and the comparisons with leanCoP 2.1 that check it.

A prover here is a transition system lifted from the connection calculus,
with a policy that chooses among its steps. The base system has the
symmetric closure of the calculus as its transition relation: a state is a
tableau, and a step is an inference (start, extension, reduction,
factorization) or the undo of one. Depth-first search is the same tableau
with marks: what was tried at each goal, what a cut took away, the bound of
iterative deepening. A policy maps a state and the steps it offers to one of
them. A search is the sequence of steps it took, from which every state can
be rebuilt.

## Start here

| | |
|---|---|
| [Install](guides/install.md) | the workspace, or just the library |
| [Prove a problem](guides/prove-a-problem.md) | the command and the Python entry points |
| [Architecture](design/architecture.md) | the parts of the prover and where each lives |
| [Development](guides/development.md) | the checks, the layout, the docs |

## Packages

| | |
|---|---|
| [pycop](packages/pycop.md) | the prover's command, its configuration, parity with leanCoP 2.1 |

## Scope

Classical first-order logic; TPTP FOF and CNF input, clausified as leanCoP
does. The library handles one problem at a time and starts no processes;
running over a corpus is the packages' business.
