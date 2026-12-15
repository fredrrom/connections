# Connections

[![tests](https://github.com/fredrrom/connections/actions/workflows/python-app.yml/badge.svg?branch=main)](https://github.com/fredrrom/connections/actions/workflows/python-app.yml)
[![docs](https://github.com/fredrrom/connections/actions/workflows/pages.yml/badge.svg?branch=main)](https://fredrrom.github.io/connections/)
[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](https://github.com/fredrrom/connections/blob/main/LICENSE)

A prover for clausal connection tableaux in classical first-order logic, built as a library, and the comparisons with leanCoP 2.1 that check it.

Design notes, guides, and the API reference are in the [docs](https://fredrrom.github.io/connections/).

## Quick start: prove a problem

With [uv](https://docs.astral.sh/uv/) installed:

```bash
git clone https://github.com/fredrrom/connections
cd connections
uv run --package pycop pycop prove examples/socrates.p
# % SZS status Theorem for socrates.p
```

## Start here

| Goal | Guide |
|---|---|
| Prove a problem | [CLI and Python entry points](docs/src/guides/prove-a-problem.md) |
| Understand the system | [Architecture](docs/src/design/architecture.md) |
| Contribute | [Development guide](docs/src/guides/development.md) |

## What's included

| Component | Purpose |
|---|---|
| [`connections`](src/connections/) | The parts of the prover: TPTP parsing and clausification (`problem`), the transition systems on a tableau (`dynamics`), policies, the run and its replay (`prover`), the SZS status (`szs`). |
| [`pycop`](packages/pycop/) | The `pycop` command, the configuration of a run, and the comparisons with the bundled [leanCoP 2.1](https://www.leancop.de): its matrices and its search, step for step. |

## Install the core library

If you want to build on the library without installing `pycop`:

```bash
pip install git+https://github.com/fredrrom/connections.git
```

This installs only `connections`. To use the prover, follow the quick start
above. For a development checkout, see [Development](docs/src/guides/development.md).

## Papers

This repo is the code home of the following papers:

- *Imitation Learning for Connection-Tableau Construction*
  (Rømming et al.; [arXiv:2608.26009](https://arxiv.org/abs/2608.26009), 2026).
  Its code (the `imitation` package and the agents it uses) is on the
  `main` branch.
- *Connections: Markov Decision Processes for Classical, Intuitionistic and
  Modal Connection Calculi*
  (Rømming, Otten, Holden; [AReCCa 2023](https://ceur-ws.org/Vol-3613/)).
  The library this repo grew from, now [`connections`](src/connections/);
  the citation is below.

## Citation

For the imitation learning provers and experiments:

```bibtex
@misc{imitation_2026,
    author        = {Rømming, Fredrik and Bakšys, Mantas and
                     Fixman, Martin S. and Holden, Sean B.},
    title         = {Imitation Learning for Connection-Tableau Construction},
    year          = {2026},
    eprint        = {2608.26009},
    archivePrefix = {arXiv},
    primaryClass  = {cs.AI},
}
```

For the library and its calculi:

```bibtex
@inproceedings{connections_2023,
    author     = {Rømming, Fredrik and Otten, Jens and Holden, Sean B.},
    title      = {Connections: {Markov} {Decision} {Processes} for {Classical},
                  {Intuitionistic} and {Modal} {Connection} {Calculi}},
    booktitle  = {Proceedings of the First International Workshop on
                  Automated Reasoning with Connection Calculi (AReCCa)},
    series     = {{CEUR} {Workshop} {Proceedings}},
    volume     = {3613},
    year       = {2023},
    pages      = {107--118},
}
```

## License

This project is licensed under GNU GPL v3 or later. See [`LICENSE`](LICENSE).

The parity comparisons bundle leanCoP 2.1 by Jens Otten
(<https://www.leancop.de>), under the GNU General Public License, as their
reference. It is not part of the `connections` or `pycop` API. One file
carries local parity instrumentation and is marked as modified. See
[`packages/pycop/leancop21/NOTICE.md`](packages/pycop/leancop21/NOTICE.md)
for the changes.
