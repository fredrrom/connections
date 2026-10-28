# scorer

The scorer network on its own, for Chapter 4 of the thesis: what a network
can tell apart, its invariance, and its cost per decision, measured on fixed
demonstrations without search.

```bash
uv run --package scorer scorer collect corpora/m2k --settings cut 'comp(7)' --out runs/m2k
uv run --package scorer scorer verify runs/m2k
uv run --package scorer scorer audit runs/m2k --graph M0 --mirror m0-net --out runs/m2k-audit/M0
```

`collect` runs π_leanCoP (leanCoP's iterative deepening with the
first-action chooser) on each problem and stores the proof as its rule
applications in the order they were made, with the problem's split
(imitation's holdout split, then a validation share of the training
problems) and the replay checksum on each surface (`id`, `dfs`, `all`).
Decisions are recomputed by replay, so every graph variant sees the same
decisions. `audit` reports, per surface and per number of rounds in each
tier, how many chosen candidates a network of the mirrored kind can tell
apart from their rivals; see `scorer.audit`.
