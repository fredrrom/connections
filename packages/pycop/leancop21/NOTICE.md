# leanCoP 2.1, the reference prover

This directory bundles leanCoP 2.1, which the parity comparisons use as
their reference. It is **not** part of `pycop`'s or `connections`' own
source. It is included so that parity results are reproducible against a
fixed reference rather than whatever happens to be installed.

leanCoP is by **Jens Otten** and distributed under the **GNU General Public
License**. `pycop` and `connections` are GPL-3.0-or-later, so redistribution
here is compatible; see `LICENSE` in the repository root for the license
text. Upstream: <https://www.leancop.de>

Copyright (c) 1999-2022 by Jens Otten. GNU General Public License.

    leancop21/
        leancop21.pl          core prover (ECLiPSe)
        leancop21_swi.pl      SWI-Prolog variant          [modified, see below]
        leancop21_sic.pl      SICStus variant
        def_mm.pl             clausal form transformation
        leancop_main.pl       prover entry point
        leancop_main_trans.pl translation entry point
        leancop_proof.pl      proof presentation
        leancop_tptp2.pl      TPTP syntax translation
        leancop.sh            invocation script
        ReadMe_leancop        upstream ReadMe
        helpers/              ours: SWI-Prolog compatibility, matrix dump

## Modifications

`leancop21_swi.pl` carries changes made for this project between 2023 and
2026, stated in its header block: trace mode and choice tracing, step
budgets, `lit_trace/4` source metadata, marker-literal handling. They exist
so that a reference run prints the events of its search, which is what
makes trace parity checkable at all. They add instrumentation and do not
change the search leanCoP performs.

Everything else in this directory except `helpers/` is unmodified upstream.
**Do not edit these files further.** SWI-Prolog adapters belong in
`helpers/`.

## Citing

If you are citing the reference prover rather than this software, cite
Otten's papers on leanCoP rather than this repository. `CITATION.cff` in the
repository root covers `connections` only.
