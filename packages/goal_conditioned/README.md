# goal-conditioned

Goal-conditioned learning over `connections`: learning from every search,
including the ones that fail, by relabelling them with the tasks they
reached. The method of Chapter 6 of the thesis (*Goal-Conditioned
Learning*); it builds on the `imitation` package, whose graph model,
trainer and actor-learner loop it reuses.

## The idea

A state of the environment pairs a derivation with its task, $[s, \omega]$,
so a policy over states is already conditioned on the task it pursues. A
search that fails on $\omega$ can still close a sub-tableau, and a closed
sub-tableau proves a task of its own. Relabelling the search with that
reached task turns a failure into a demonstration, so the agent learns
from the tasks it has not solved as well as from the ones it has.

## What is here

- `extraction`: a closed sub-tableau of any state, as a task with a closed
  tableau that proves it. The task is the sub-tableau's root literal as a
  unit clause together with either the whole source matrix (`"matrix"`, the
  default: the replayed choices face the alternatives the search faced) or
  only the clauses the sub-tableau uses (`"used"`, the smallest task it
  proves; its choices are mostly forced). Every reduction and factorisation
  must use a source inside the sub-tableau, unless `with_units` is set: then
  an outside source gets a unit clause (the path literal for a reduction,
  the complement of the solved goal's literal for a factorisation). Under
  the positive start mode a negative root literal has its predicate's
  polarity flipped throughout so that the start is positive; under the
  conjecture start mode the unit is the conjecture as it stands. The proof
  is rebuilt through `Dynamics` step for step; anything that does not
  rebuild does not extract. Classical matrices only, for now.
- `critic`: `HindsightCritic`, proof relabelling, a drop-in for
  `imitation`'s proof-cloning critic. It keeps proofs of the commanded task,
  and whenever a sub-tableau newly closes it replays the extracted task for
  the target surface and adds the choices as reached-task feedback,
  deduplicated by content. The artificial start decision, and decisions
  that choose an added unit clause, are dropped. Its `subtableaux` option
  relabels all self-contained sub-tableaux, only the outermost of each run,
  or also those extracted with units. `counts` tallies per round what
  relabelling yielded, and `reached_sources` maps each reached task to its
  source problem.
- `schemes`: `RunRelabellingCritic`, the two schemes that keep the run
  rather than replace it by the reached proof. Own-action relabelling labels
  each kept state with the run's own action; corrective relabelling labels it
  with the proof's next step when the state is on the proof, and otherwise
  with the undo of the oldest step that did not survive. Only the
  all-actions surface ever offers the chooser an undo, so corrective labels
  off the proof exist only there; on `dfs` and `id` they are counted as
  unexposed and skipped. `scheme_counts` tallies kept, on-proof, off-proof
  and skipped steps.
- `mixing`: each group weighted by proof as `imitation`'s learner weights
  all its feedback, then reached and commanded examples given total weight
  `alpha` and `1 - alpha`; `alpha = 0` trains exactly as proof aggregation
  does. Reached examples carry proof identities, so every reached proof
  counts once, its weight split between the runs that reached it.
- `experiment` and `cli`: `goal-conditioned-experiment`, proof aggregation
  with any of the critics (`--critic proof` is proof aggregation itself), a
  random holdout that no data-collecting run touches, and a final
  evaluation of the trained agent and of the leanCoP baseline on both
  splits. The option profile is `imitation`'s (`--settings` as for pycop,
  `--regularity`); extraction rebuilds under the run's regularity mode.
  Runs are reproducible from their arguments, and `config.json` records
  the decoded profile, the commit and the machine; use `--workers 1`,
  since threads share the interpreter and truncate episodes at the guard
  time-out.
- `report`: run directories to the thesis's Chapter 6 table rows and
  pgfplots data, from a manifest. The run plan, with the measure behind each
  cell and the cost of each run, is in [`EXPERIMENTS.md`](EXPERIMENTS.md).

## Still to do

1. Offline reinforcement learning on the stored searches, with success on
   reached and commanded tasks as the reward.
2. Prefixed (intuitionistic and modal) matrices.
3. Units for outside sources in the run-relabelling schemes.
4. A batch mode for the per-task transfer runs, and an option not to write
   `examples.jsonl`, which reaches gigabytes on a full corpus.

## Tests

```bash
uv run --package goal-conditioned pytest packages/goal_conditioned/tests
```
