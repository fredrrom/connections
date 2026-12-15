# Changelog

## Unreleased (rewrite branch)

Rebuilt around the parts of the prover; `main` keeps the previous code.

### Changed

- The library is `syntax`, `problem` (TPTP, clausification, the matrix,
  cnf, corpora), `dynamics` (labels, bindings, regularity, settings,
  `Tableau` for the symmetric closure of the calculus, `DfsTableau` for
  depth-first search as marks on the tableau), `policies`, `prover` (`run`,
  `replay`, `Search`) and `szs`.
- A state offers `actions()` and `apply(label)`; a policy is a callable from
  a state and its actions to one of them; a search is recorded as its
  labels.
- An exhausted search says the problem has no proof only with a warrant (a
  complete fragment, searched systematically); otherwise `GaveUp`.
- `pycop` is the `pycop` command (`prove`, `parity matrices`, `parity
  traces`), its configuration (`pycop.config`), and the parity with leanCoP
  2.1 (`pycop.parity`), whose sources moved to `packages/pycop/leancop21/`.
- Python 3.11 or later.

### Removed

- The agent, environment, interaction and constraints packages of the
  library; the `imitation`, `goal_conditioned` and `scorer` packages;
  intuitionistic and modal parity (iLeanCoP, MLeanCoP, prefix unification);
  pycop's strategy schedules and corpus runner.

## 0.1.0 - Unreleased

Initial prover-loop release.

### Changed

- `MarkovAgent` is the paper's memoryless policy: it shows the whole surface
  A(s), every apply action of every fringe goal and then the undos. It used to
  show only the first fringe goal that had actions, with no undo, while its
  docstring and the paper said A(s); the whole-surface agent lived in
  `imitation` as `AllActionsMarkovAgent`. That name remains as an alias, and
  datasets keep their surface key. The narrow agent is `FirstGoalAgent`
  (surface `first-goal`). Runs recorded before this change with surface
  `markov` used the narrow agent.

### Fixed

- A step budget counts actions, not percepts. The rollout checked the budget
  before showing the agent its state, so a proof completed with the last
  allowed step was reported as ResourceOut. The agent now sees every state it
  reaches, and an episode is truncated only when the agent offers an action
  the budget no longer allows; `success_curve` counts a closure at T under
  every budget of at least T.
- An undo that is not the newest re-validates what it leaves: the
  connections made after it are re-solved in order, each from the bindings
  of the applications before it, and removed when they no longer unify, and
  factorizations whose source is gone or reopened are removed. Before, such
  an undo could leave a closed root on a satisfiable matrix. A differential
  test checks every transition of random interaction sequences, out-of-order
  undos included, against the state rebuilt from scratch.

### Added

- The `imitation` package: a Russell-and-Norvig learning agent over the
  library. A `PerformanceRecipe` fixes the action surface; the critic
  replays found proofs into labeled demonstrations; the learning element
  fits a plain-torch graph network with segmented cross-entropy and hands
  back a picklable model; `DAggerAgent` is an `ActorLearnerAgent` -- an
  ordinary `Agent` whose internals are the actor-learner architecture --
  and `run_experiment(agent, problems, horizon, total_steps)` drives
  training while the agent alone decides whether its barrier moves at the
  wave tick.
  `imitation.measures` computes success, search cost, proof size,
  directness and waste from run records, with budget curves.
- `run_schedule`, `build_state` and `rollout` as the entry points, over `environment` for
  the transition system and `run` for everything above it. Agents implement
  policies: `Agent` is percept-in action-out, `AgentStatus` its word about its
  own search, and the judge in `interaction` produces outcomes and SZS from outside
  the agent. `MarkovAgent`, `OnlineDFSAgent` and `OnlineIDAgent` take a
  chooser and `AgentOptions`; a learned agent is a different chooser.
- Public action records under `connections.environment.actions`.
- Corpus selection, run rows, summaries and profiling in `pycop.runs`.
- DFS and iterative-deepening policy components with first-action default
  selection.
- Transactional term, prefix, and free-variable constraint stores.
- Native TPTP parsing for `fof`, `cnf`, `qmf`, and `include`.
- Native matrix construction for the 0.1 classical FOF/CNF slice and an
  initial prefix-annotated non-classical slice.
- `pycop` CLI with settings, schedules, source directories, trace output,
  corpus JSONL output, and budget options.
- `connections-download-corpora` CLI for benchmark setup.
- `pycop.parity` diagnostics for leanCoP-family parity checks.
- MkDocs documentation under `docs/`.

### Public Boundary

The main API is:

```python
from connections.interaction import Problem, Result, StrategySchedule, run_schedule

problem = Problem("problem.p")
schedule = StrategySchedule.single(make_strategy())

result: Result = run_schedule(problem, schedule=schedule)
result.szs_status
result.to_dict()
```

`run` handles one problem and returns a `Result`; `Result.to_dict` is the
serialisation contract. Below it, `rollout(state, policy=...)` is a policy
acting in *P(M)* from a state, and `build_state` is where a file becomes one.

A fresh policy is constructed from each strategy's policy options. Policies
choose among the actions `Dynamics` admits, and a successful result exposes the
final closed state.

Use this changelog section as the GitHub release body for `0.1.0`.
