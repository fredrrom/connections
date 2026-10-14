# Chapter 6 experiments: run plan

This is the plan for the evaluation of Chapter 6 of the thesis, "Learning from
Partial Success". For each table and figure it gives the hypothesis tested, the
measure, the runs, the commands, the manifest entry and the cost on this
machine. Every number comes from run directories written by
`goal_conditioned.cli`. `goal_conditioned.report` turns them into LaTeX table
bodies and pgfplots data, so nothing is copied by hand.

Arms:
- **PA** is proof aggregation, `--critic proof`.
- **GC** is goal-conditioned proof aggregation with proof relabelling,
  `--critic hindsight`.
- **corrective** and **own-action** are the run-relabelling schemes,
  `--critic corrective` and `--critic own-action`.

Only commanded tasks are measured. Reached tasks are easier than the commanded
distribution, so they appear only in the yield counts.

## Measures

They are as in Chapter 3 and `packages/imitation/README.md`. Here is what
`report.py` computes for each.

| Measure | Definition | Computed from |
|---|---|---|
| success | `solved` of the run, 1{s_T : ω} | `evaluation.jsonl` |
| search cost T | T = min(H, first t with s_t : ω). A closure at exactly H counts as a success: the library's step limit counts actions, and the agent observes the state its last step reached | `T` |
| proof size \|s_T\| | rule applications of the closed tableau | `proof_size` |
| directness J_D | \|s_T\| / T for a solved task. The mean over tasks is the mean of the ratios | derived |
| regret W | T − \|s_T\| | derived |
| aggregate success J_S(π; Ω; H) | tasks solved. Tables give counts | final agent's evaluation |
| budget curve | J_S(π; Ω; H′) = #{solved and T ≤ H′} / \|Ω\| for H′ ≤ H, from the stopping times of the one run set at H. A budget above H is refused | `T` |
| transfer Δ_J(ω) | J(π_Ω, ω) − J(π_ω, ω) for J_S and J_D. Δ_JD is defined only on tasks that both agents solve | corpus run, per-task runs |

Conventions:
- **Comparisons.** T, \|s_T\|, J_D and W of two or more agents are compared on
  their common solved set only, which is the intersection of their solved
  tasks. Each row of a `.tex` file ends with a comment `% common solved set: n
  tasks`.
- **Whole corpus and holdout.**
  - The **whole corpus** is the train split plus the holdout: every task of the
    corpus, solved by the final agent. This is the manifest's
    `whole = ["train", "holdout"]`; see Decision 1.
  - The **holdout** is the random split of `--holdout`. `report.py` checks that
    no holdout task appears in `training.jsonl`, among the reached sources, or in
    `examples.jsonl`. A violation goes to `notes.txt`.
- **Task identity.** A task is identified by its file name. Runs that name the
  same file by different paths still match. A run in which two problems share a
  name is refused.
- **Final agent.** The final agent is `pi_<surface>` at the run's last round,
  evaluated on both splits.
- **π_leanCoP.** π_leanCoP is `pi_leancop`: iterative deepening with the
  first-action chooser under the run's options. Every run evaluates it on both
  splits.
- **"Never solved".** A commanded training task is never solved when no
  training pass of the run (`training.jsonl`, policies π_0 to π_4) solved it.
  The final agent collects no data, so its solves do not count here.

## Common protocol

These settings follow Chapter 5 so that rows carry over.

| Setting | Value | Flag |
|---|---|---|
| Option profile | cut, comp(7), positive start, lemma factorization | `--settings cut comp=7` (leanCoP settings as for pycop; `conj` would mark the conjecture and start from it) |
| Budget | H = 1000 steps, 120-second wall-clock guard | `--horizon 1000 --timeout 120` |
| Rounds | 5 | `--max-rounds 5` (default) |
| Learner | width 64, 3 message rounds, Adam 1e-3, batch 64, patience 5, at most 100 epochs | `--hidden 64 --rounds 3 --lr 1e-3 --batch-size 64 --patience 5 --epochs 100` |
| Split | random holdout of 20 %, seed 0 | `--holdout 0.2 --seed 0` |
| Mix | α = 0.5 | `--alpha 0.5` (default; ignored by `--critic proof`) |
| Extraction | whole matrix, sub-tableaux of at least 2 applications, all self-contained ones | defaults of `--context`, `--min-applications`, `--subtableaux` |
| Surfaces | π_markov, π_dfs, π_id | `--surface all-actions`, `dfs`, `id` |
| Parallelism | one process per arm, one torch thread | `--workers 1`, `--torch-threads 1` (default), see Scope |

Shell setup used by the commands below:

```bash
CLI="uv run --package goal-conditioned python -m goal_conditioned.cli"
COMMON="--settings cut comp=7 --horizon 1000 --timeout 120 --max-rounds 5 \
  --holdout 0.2 --seed 0 --hidden 64 --rounds 3 --lr 1e-3 --batch-size 64 \
  --patience 5 --epochs 100 --workers 1 -q"
RUNS=~/runs/ch6                      # outside the repository

# one arm: corpus, surface, critic, output name
$CLI corpora/m2k $COMMON --surface dfs --critic hindsight --output $RUNS/m2k/gc-dfs
```

Output directories are named `<corpus>/<arm>-<surface>[-<variant>]`, for
example `m2k/pa-dfs`, `m2k/gc-all-actions`, `m2k/gc-dfs-alpha0.25`. The harness
refuses an output directory that already holds a run.

## The manifest and the report

```bash
uv run --package goal-conditioned python -m goal_conditioned.report \
  $RUNS/manifest.toml --out ~/dev/phd/latex/phd-dissertation/results/gc
```

The manifest is TOML or JSON. A run written by the harness needs only its
directory: the cell is read from `config.json`. Corpus, scheme, surface and
variant can also be given, and are then checked against the config.

```toml
horizon = 1000                 # H of every run; checked against each config
rounds = 5                     # --max-rounds; checked
whole = ["train", "holdout"]   # splits that make up "whole corpus"
surface = "dfs"                # surface of tab:gc-relabelling, fig:gc-rounds,
                               # tab:gc-ablation (another for pilots, e.g. "id")

[[runs]]
dir = "m2k/pa-dfs"             # paths are relative to the manifest

[[runs]]
dir = "m2k/gc-dfs-alpha0.25"   # variant read from the config: "alpha=0.25"

[[runs]]                       # a run without config.json names its cell
dir = "ch5/ppo-m2k-markov"
corpus = "M2k"
scheme = "PPO"
surface = "markov"

[leancop]                      # optional; default: the first run of the corpus
M2k = "m2k/pa-id"

[[transfer]]
corpus = "M2k"
scheme = "GC"
surface = "dfs"
corpus_run = "m2k/gc-dfs"                  # pi_Omega
per_task = "transfer/m2k-gc-dfs/*"         # one pi_omega run per task
```

Cells are keyed by four fields:

| Field | Values | Read from |
|---|---|---|
| corpus | `M2k`, `MPTP`, `TPTP` | `problems` |
| scheme | `PA`, `GC`, `corrective`, `own-action`, `PPO` | `critic` |
| surface | `markov`, `dfs`, `id` (`all-actions` is accepted for `markov`) | `surface` |
| variant | `default`, or the settings that differ from the defaults (see below) | settings |

The variant names are `alpha=0.25`, `alpha=0.75`, `context=used`,
`subtableaux=outermost`, `subtableaux=with-units`, `min-applications=4` and
`start=conjecture`. A run that changes several settings joins their names with
`,`.

The report writes these files:

| File | Thesis object |
|---|---|
| `tab-gc-relabelling.tex` | tab:gc-relabelling |
| `tab-gc-task-level.tex` | tab:gc-task-level (M2k, MPTP) |
| `tab-gc-task-level-tptp.tex` | TPTP rows, for the appendix |
| `tab-gc-corpus-level.tex` | tab:gc-corpus-level |
| `tab-gc-scheme-comparison.tex` | tab:gc-scheme-comparison |
| `tab-gc-ablation.tex` | tab:gc-ablation |
| `fig-gc-directness-<corpus>-<surface>.dat` | fig:gc-directness |
| `fig-gc-rounds-<corpus>.dat` | fig:gc-rounds |
| `fig-gc-budget-<corpus>.dat` | fig:gc-budget |
| `fig-gc-transfer-<corpus>-<scheme>-<surface>-{js,jd}.dat` | fig:gc-transfer histograms |
| `fig-gc-transfer-…-tasks.csv`, `…-summary.csv` | per-task Δ, and mean, median, quartiles and the shares better and worse, split by whether the base agent solved the task |
| `runs.csv` | wall time per run, not for the thesis. Use it to recalibrate the costs below |
| `notes.txt` | missing files, split mismatches, holdout leaks, config mismatches, π_leanCoP disagreements |

How the outputs fit into the thesis:
- **Tables.** Each `.tex` file holds the rows between `\midrule` and
  `\bottomrule` of the placeholder. A missing cell prints as `--`. A run that is
  absent never stops the report.
  - Read the rows in with the TeX primitive. LaTeX's `\input` directly before
    `\bottomrule` stops with "Misplaced \noalign"; this was tested with
    pdflatex.
    ```latex
    % preamble
    \makeatletter\newcommand*\inputrows[1]{\@@input #1 }\makeatother
    % in the placeholder, replacing its rows
    \midrule
    \inputrows{results/gc/tab-gc-corpus-level}
    \bottomrule
    ```
- **Figures.** Each `.dat` file has whitespace-separated columns under a header
  row, `nan` where a value is missing, and `#` comment lines.
  - pgfplots reads these files directly. All four kinds were tested with
    pdflatex: `const plot` on a `semilogxaxis`, `unbounded coords=jump`, and
    `ybar`.
  - The thesis does not load pgfplots yet; it needs `\usepackage{pgfplots}` and
    `\pgfplotsset{compat=1.18}`.

## Tables and figures

All cells are at cut,comp(7) and use the common protocol above. "Arms" counts
full five-round runs; their cost is in the Cost section.

### tab:gc-relabelling: what relabelling yields [H1]

- **Measure.** One row per corpus, summed over the rounds of the GC π_dfs run.
  - closed sub-tableaux seen: Σ `closed_seen`;
  - share self-contained: Σ `self_contained` / Σ `closed_seen`;
  - reached tasks: the number of `reached_sources` keys, which are the distinct
    reached tasks;
  - from unsolved: the reached tasks whose source is a commanded training task
    that no training pass solved;
  - replay failures: Σ `replay_failures`, which counts reached-task replays;
  - examples, commanded and reached: the unique choicepoints of each group in
    the last retraining (`rounds.json`), which is the data the final agent
    learnt from.

  The row comment adds three more numbers: the critic's tallies of examples
  added (repeats across rounds included), the number of never-solved commanded
  tasks that yield a reached task, and the self-contained share at the minimum
  size (see below).
- **Runs.** The GC π_dfs runs of the corpus-level table. No extra arms.
- **Commands.**
  ```bash
  $CLI corpora/m2k $COMMON --surface dfs --critic hindsight --output $RUNS/m2k/gc-dfs
  ```
- **Manifest.** `[[runs]] dir = "m2k/gc-dfs"`. The same holds for `mptp/gc-dfs`
  and `tptp/gc-dfs`.
- **Caveat on the share column.** As defined, the share is dominated by
  one-step sub-tableaux. In a 20-problem smoke run (base agent, H = 2000), 1551
  of 1913 closed sub-tableaux were single extensions. The share was 89 % overall
  but 41 % among sub-tableaux of at least 2 applications.
- **Proposal.** Restrict the column to sub-tableaux of at least
  `min_applications` applications. The critic would need two more count fields
  in `RelabellingCounts`: `closed_sized` and `self_contained_sized`, the same
  counts restricted to sub-tableaux of at least `min_applications` rule
  applications. `report.py` already reads them when present and prints the
  restricted share in the row comment. Switching the column is Decision 8.
- **Caveat on "from unsolved".** `reached_sources` keeps the first source of each
  reached task. A task first reached from a solved task and later from an
  unsolved one counts as "from solved", and the reverse case counts as "from
  unsolved". A strict count needs every source per key. That is an optional
  change to the critics, which would record the source on every relabel,
  including of seen keys.
- **Magnitudes for a sanity check** (20 M2k problems, base agent, cut+comp(7),
  positive start):

  | Source | H | Reached tasks | Examples |
  |---|---|---|---|
  | coordinator's smoke | 2000 | 104 (all), 78 (outermost), 181 (with-units) | commanded 109, reached 470 / 358 / 627 |
  | own timing run with the earlier critic | 1000 | 12 | 57 reached |
  | 12-problem harness smoke, 2 rounds | 200 | 2 (212 closed, 92 % self-contained) | |

### tab:gc-task-level: task-level measures [H4, H3]

- **Measure.** Over the whole corpus, take S = solved(PA final) ∩ solved(GC
  final) for each corpus and surface. The row gives the means over S of T,
  \|s_T\|, J_D and W, PA then GC; n = \|S\| is in the row comment.
  - H4 holds if GC's J_D on S is not lower than PA's.
  - H3 is read off the π_markov row's W.
- **Runs.** PA and GC × {π_markov, π_dfs, π_id} × {M2k, MPTP}, the same runs as
  the corpus-level table. TPTP rows go to `tab-gc-task-level-tptp.tex` for the
  appendix.
- **Commands.** As in the corpus-level table.
- **Manifest.** The PA and GC runs. Nothing extra.

### fig:gc-directness: distribution of J_D

- **Measure.** The empirical distribution function of J_D over S (the tasks
  both solve), PA against GC, one panel per surface, on M2k.
  - Row i of the `.dat` file holds the i-th smallest J_D of each arm and
    F = i/n.
  - The rows (0, 0, 0) and (1, 1, 1) close the curve.
  - Draw `\addplot[const plot] table[x=pa, y=F]` and the same with `x=gc`.
- **Runs.** The M2k PA and GC runs. Nothing extra.

### tab:gc-corpus-level: tasks solved [H2]

- **Measure.** The count of tasks the final agent solves, over the whole corpus
  and over the holdout, PA against GC, for each corpus and surface. The
  π_leanCoP row comes from `pi_leancop`.
  - Without a `[leancop]` entry, the first run of the corpus in the manifest is
    used.
  - Every run evaluates π_leanCoP, so the runs should agree. A disagreement,
    caused by the wall-clock guard on a loaded machine, is noted.
- **Runs.** 3 corpora × 3 surfaces × {PA, GC} = 18 arms.
- **Commands** (M2k shown; MPTP and TPTP are the same with their corpus
  directory).
  ```bash
  for s in all-actions dfs id; do
    $CLI corpora/m2k $COMMON --surface $s --critic proof     --output $RUNS/m2k/pa-$s
    $CLI corpora/m2k $COMMON --surface $s --critic hindsight --output $RUNS/m2k/gc-$s
  done
  ```
- **Manifest.** One `[[runs]] dir = …` per output directory.

### tab:gc-scheme-comparison: relabelling schemes [H2, H3]

- **Measure.** M2k only. Each row gives:
  - tasks solved by π_dfs, whole corpus and holdout;
  - tasks solved by π_markov, whole corpus and holdout;
  - the mean W of π_markov on the tasks that every scheme with a π_markov run
    solves.

  The row comment names those schemes and n. Adding the PPO row later changes
  the common set and so the other rows' W (Decision 9).
- **Runs.** PA and GC with π_dfs and π_markov come from the corpus-level table.
  Four more arms are needed: corrective and own-action × {dfs, all-actions}.
  - The PPO row is Chapter 5's. Its runs must write `evaluation.jsonl` in this
    harness's format (same split, seed 0, holdout 0.2, same profile) and be
    listed with `scheme = "PPO"`.
  - That loop does not exist yet.
- **Commands.**
  ```bash
  for c in corrective own-action; do for s in dfs all-actions; do
    $CLI corpora/m2k $COMMON --surface $s --critic $c --output $RUNS/m2k/$c-$s
  done; done
  ```
- **Table head.** The chapter has no placeholder for this table yet.
  ```latex
  \begin{tabular}{@{}lrrrrr@{}}
  \toprule
   & \multicolumn{2}{c}{\(\pi_{\mathrm{dfs}}\)} & \multicolumn{3}{c}{\(\pi_{\mathrm{markov}}\)} \\
  \cmidrule(lr){2-3}\cmidrule(l){4-6}
  Scheme & whole & holdout & whole & holdout & \(W\) \\
  \midrule
  \inputrows{results/gc/tab-gc-scheme-comparison}
  \bottomrule
  \end{tabular}
  ```

### fig:gc-rounds: rounds of aggregation

- **Measure.** One panel per corpus, π_dfs. The columns of
  `fig-gc-rounds-<corpus>.dat` are:

  | Column | Meaning |
  |---|---|
  | `round` | k; π_0 is the base chooser |
  | `pa`, `gc` | training tasks that π_k solves, from its training pass. The final agent's value comes from its evaluation on the train split |
  | `gc_reached` | reached tasks extracted from the runs of π_{k−1}, the data π_k was trained on; draw as bars |
  | `leancop` | π_leanCoP on the train split; draw as a horizontal reference line |
  | `pa_ever`, `gc_ever` | tasks solved by any of π_0 … π_k |

  - Only the train split is measured, since the holdout is never run during
    training.
  - A run that halted (a round that changed nothing) is carried on to π_5 with
    `gc_reached` = 0. This is exact, since deterministic agents would repeat the
    round.
- **Runs.** The PA and GC π_dfs runs. Nothing extra.

### fig:gc-budget: budget curves

- **Measure.** J_S(π; Ω; H′) over the whole corpus, for H′ from 1 to H = 1000,
  from the T of the final evaluation. There is one row per budget at which some
  curve steps up.
  - The columns are `H`, `leancop` and `pa_<surface>`/`gc_<surface>`.
  - Draw with `xmode=log`, `const plot` and `unbounded coords=jump`.
- **Runs.** The corpus-level runs. Nothing extra and no rerun.

### fig:gc-transfer: transfer histograms

See the Transfer section for the protocol.

- **Measure.**
  - Δ_JS(ω) = J_S(π_Ω, ω) − J_S(π_ω, ω), and Δ_JD(ω) the same for J_D on tasks
    both solve.
  - The histograms use bins of width 0.1 centred on −1, −0.9, …, 1, so a
    deterministic Δ_JS falls into the bins −1, 0 and 1.
  - The `.dat` columns are `center count share`.
  - The summary CSV splits the tasks by whether the base agent solved ω. For PA
    this separates interference (solved) from pure transfer (not solved).
- **Runs.**
  - π_Ω is the GC (and PA) π_dfs corpus run.
  - π_ω is one per-task run per sampled task and arm.

### tab:gc-ablation: factors of GC [H1, H2]

- **Measure.** Tasks solved by the final π_dfs on M2k, whole corpus and
  holdout, changing one factor at a time from the default.
  - The default rows all come from `m2k/gc-dfs`.
  - The α = 0 row is the PA run. With α = 0 the training set and loss are
    exactly PA's (`mixing.py`).
- **Runs.** 7 arms besides the default GC and PA runs.
  ```bash
  B="$CLI corpora/m2k $COMMON --surface dfs --critic hindsight"
  $B --alpha 0.25                --output $RUNS/m2k/gc-dfs-alpha0.25
  $B --alpha 0.75                --output $RUNS/m2k/gc-dfs-alpha0.75
  $B --context used              --output $RUNS/m2k/gc-dfs-used
  $B --subtableaux outermost     --output $RUNS/m2k/gc-dfs-outermost
  $B --subtableaux with-units    --output $RUNS/m2k/gc-dfs-units
  $B --min-applications 4        --output $RUNS/m2k/gc-dfs-min4
  $B --settings conj             --output $RUNS/m2k/gc-dfs-conjecture
  ```
  `--settings` appends, so the last arm runs leanCoP's `cut,comp(7),conj`:
  the conjecture is marked in the matrix and the start is from it.
- **Manifest.** One `[[runs]] dir = …` each. The variant is read from the
  config.

## Transfer

Chapter 3 defines Δ_J against π_ω, which is the same method fed only ω's own
experience, starting from π_0.

**Protocol.**
1. Choose π_0 (Decision 5).
   - **Strict.** π_0 is the uniform random choice, as Chapter 3 defines it.
     - The harness's base chooser is first-action. Uniform random needs a new
       flag, here assumed as `--base random` (it does not exist).
     - π_Ω must then also be a corpus run from π_0, which adds one corpus arm
       per method.
     - Where π_ω learns nothing, π_ω = π_0 is stochastic, and its J_S needs
       several evaluation episodes per task. `report.py` averages them, but the
       harness evaluates each task once.
   - **Pragmatic.** π_0 is the first-action base chooser β_0 for both sides.
     - π_Ω is then the main GC (or PA) π_dfs run, so no extra corpus run is
       needed.
     - This deviates from the definition, and the deviation must be stated.
2. Sample the tasks. The sample is uniform and seeded, drawn from π_Ω's train
   split, and the same for PA and GC:
   ```bash
   python - <<'EOF' > $RUNS/transfer-sample.txt
   import json, random
   train = json.load(open("$RUNS/m2k/gc-dfs/split.json"))["train"]
   print("\n".join(random.Random(0).sample(sorted(train), 300)))
   EOF
   ```
3. Run π_ω per task and arm. The harness accepts a single problem file.
   ```bash
   xargs -P 4 -I{} sh -c 'n=$(basename {} .p); $CLI {} $COMMON --holdout 0 \
     --surface dfs --critic hindsight --output $RUNS/transfer/m2k-gc-dfs/$n' \
     < $RUNS/transfer-sample.txt
   ```
   PA is the same with `--critic proof` and `transfer/m2k-pa-dfs`. A per-task
   run usually halts after one or two rounds:
   - A task that the base agent does not solve, and that yields no reached
     task, halts after round 0 with π_ω = π_0.
4. The manifest gets one `[[transfer]]` entry per arm, as above.

**How many tasks.** All 2003 tasks with π_dfs cost about 2003 × (4 s + 4
episodes × 21 to 55 s), which is 50 to 125 core-hours per arm. A uniform sample
of n = 300 costs 7 to 20 core-hours per arm.

**How sampling affects the histogram.** A uniform sample estimates the shares in
each bin without bias. The standard error of a share is at most 0.5/√n, which is
±2.9 points at n = 300.
- Δ_JD exists only on tasks both π_Ω and π_ω solve, about the corpus solve
  rate times n. Its histogram is therefore wider and rests on fewer tasks.
- If the interference/transfer split matters, stratify by whether β_0 solves
  the task and weight the strata back.
- With π_id, every task costs only a few seconds, so all 2003 fit in a few
  hours. That is an option if π_dfs is too expensive (Decision 6).

## Seeds

The agents are deterministic and training is the only stochastic part, as in
Chapter 5.

- Use **seed 0** for every arm. This gives one split, shared by all arms, so
  that PA and GC are paired task by task.
- `--seed` sets the problem order, the holdout split and the training seed
  together. Extra seeds are therefore Monte Carlo cross-validation: split and
  initialisation vary together.
- Add **seeds 1 and 2** for the main H2 comparison: M2k, PA and GC, π_dfs and
  π_markov. That is 8 more arms. Report the spread in the text.
  - `report.py` does not aggregate over seeds. Use one manifest and one output
    directory per seed.
- To vary only the initialisation on a fixed holdout, the harness would need
  separate `--split-seed` and training seeds. This is a suggested code change.

## Order

The cheapest decisive results come first.

1. **Pipeline check (done).** The 12- and 20-problem harness smoke runs went
   through `report.py`. See Cost. The 20-problem π_id pair (16 train, 4
   holdout) gave these numbers, which are smoke and not evidence:
   - PA and GC both solve 11 tasks over the whole corpus.
   - On the 11 tasks both solve, GC is more direct: T 110.9 against 180.5, and
     J_D 0.25 against 0.19.
   - Relabelling yielded 4354 closed sub-tableaux, 94 % of them self-contained,
     and 98 reached tasks.
   - 56 of the reached tasks came from 5 commanded tasks that no pass solved.
   - The final retraining used 85 commanded and 194 reached choicepoints.
2. **H1 go/no-go: yield.**
   - Command: `$CLI corpora/m2k $COMMON --surface dfs --critic hindsight
     --max-rounds 1 --limit 400 --output $RUNS/pilot/yield-dfs`.
   - It needs no training beyond round 0's. The base pass on 320 training tasks
     costs about 1.5 h.
   - The harness then trains π_1 and evaluates it on all 400 tasks, which costs
     another 3 to 5 h. A `--no-evaluation` flag (assumed, does not exist) would
     save that.
   - Go if "from unsolved" is a sizeable share of the reached tasks and of the
     never-solved tasks. If it is near zero, revisit `--subtableaux with-units`
     and `--min-applications` before any training runs.
3. **H2 pilot and α, on π_id.**
   - π_id arms are cheap: about 2 to 5 h each on all of M2k.
   - Run PA and GC with α ∈ {0.25, 0.5, 0.75} on the full M2k: 4 arms, about
     half a day as parallel processes.
   - If GC does not beat PA at any α, stop and rethink before the expensive
     surfaces.
   - Should this fix α before the main runs? Only if 0.5 is clearly worse.
     Choose by tasks solved on the **train split** only, never the holdout, and
     say in the thesis that α was chosen on M2k training tasks with π_id
     (Decision 3).
   - These runs also fill the M2k π_id rows.
4. **M2k π_dfs, PA and GC.** These fill most of the cells: the corpus and task
   levels, directness, rounds, budget, the relabelling row for M2k and the
   ablation defaults. They are the first expensive runs.
5. **M2k π_markov: PA, GC, corrective and own-action** (H3, scheme table).
6. **M2k π_dfs: corrective and own-action, and the 5 non-α ablation arms.** Add
   the 2 α arms on π_dfs if the pilot did not already settle α.
7. **Transfer sample** (M2k, π_dfs or π_id).
8. **Seeds 1 and 2** for step 4 and the π_markov PA/GC arms.
9. **MPTP, then TPTP.** These need the corpora (`uv run
   connections-download-corpora mptp2078 tptp-v9.2.1`) and a cluster.

## Cost

**Measurements.** All on this machine: Apple M2, 8 cores, 16 GB, shared with
three other agents (load average 3 to 7). Profile cut,comp(7), H = 1000,
120-second guard. M2k problems were taken in `select_problems` order, seed 0.

| What | Sample | Wall time | Mean per episode | Note |
|---|---|---|---|---|
| π_leanCoP (id, first action) | 20 episodes | 1.0 s | 0.05 s | 11 solved |
| learned π_id (smoke model, 38 examples) | 20 episodes | 13 s | 0.65 s | 9 solved; ≈ 1 ms per model call |
| base π_dfs (first action) | 33 episodes | 690 s | 20.9 s | median 0.19 s; 4 time-outs at 120 s; 8 solved |
| base π_dfs + `HindsightCritic` | 20 episodes | 259 s | 13.0 s | same episodes as base π_dfs: no measurable overhead |
| learned π_dfs (smoke model) | 10 episodes | 549 s | 55 s | 3 time-outs; a model call takes 1 ms on a small state and ~170 ms at 700 rule applications |
| base π_markov (all actions, first action) | 20 episodes | 270 s | 13.5 s | median 0.06 s; 2 time-outs |
| `imitation-experiment`, default options, π_dfs, 20 problems | pass 0 | ≈ 5.6 min | ≈ 17 s | the learned pass 1 hit 120-s time-outs; stopped at the 10-minute limit |
| training, synthetic | 2000 examples × 3 epochs | 4.4 s (1 torch thread), 6.2 s (8) | 0.73 ms (1 thread), 1.0 ms (8) per example-epoch | batch 64, width 64, CPU; one thread is not slower on these graphs |
| training, harness smoke | 75 to 279 examples | 0.6 to 39 s per round | 1.0 to 2.6 ms per example-epoch | default torch threads; GC trains 37 to 71 epochs, PA 6 to 10 |
| harness, 12 problems, H = 200, 2 rounds, π_dfs | one arm each | PA 22 s, GC 36 s | | 20-s guard |
| harness, 20 problems (16 train, 4 holdout), π_id | one arm each | PA 24 s, GC 115 s | | both halted after 4 rounds; GC's time is training |

Wall time is dominated by the 120-second guard. Episodes on π_dfs and π_markov
that do not close build tableaux of hundreds of rule applications. Both a
symbolic step and a model call slow down as the tableau grows, so the mean
episode time is roughly 120 s × the time-out rate. π_id stays shallow under
comp(7) and is about 100 times cheaper.

**Extrapolation per arm.** M2k has 1602 training and 401 holdout tasks, and
there are R = 5 rounds.

    seconds ≈ N_train × (c_0 + (R − 1) × c_π)          training passes
            + R × |D| × E × (0.7 to 2.5 ms)             retraining
            + (N_train + N_hold) × (c_π + 0.05 s)       final evaluation

The symbols are:
- c_0: the base chooser's mean episode time;
- c_π: the learned agent's mean episode time;
- |D|: the training set, taken as 10,000 choicepoints (Chapter 5: 12,000 to
  16,000 at the end);
- E: epochs, 30 to 100.

| Arm on M2k | c_0 | c_π | Core-hours |
|---|---|---|---|
| π_id | 0.05 s | 0.65 s | 2 to 5 (mostly training) |
| π_dfs | 21 s | 20 to 55 s | 57 to 140 |
| π_markov | 13.5 s | 20 to 55 s (assumed like π_dfs) | 53 to 135 |

The learned c_π is the least certain number. It comes from a model trained on 38
examples. A trained model either closes faster or wanders into the same large
tableaux. Recalibrate it from `runs.csv` after the first full round.

**Totals by experiment** (core-hours; MPTP and TPTP scaled by task count, with a
per-step factor of 1 to 3 for their larger matrices left open):

| Experiment | Arms | Core-hours |
|---|---|---|
| H1 yield check (400 tasks) | 1 partial | 2 to 6 |
| α pilot and M2k π_id, PA and GC | 4 | 8 to 20 |
| M2k π_dfs and π_markov, PA and GC | 4 | 220 to 550 |
| Scheme comparison, extra arms | 4 | 220 to 550 |
| Ablation, π_dfs | 7 | 400 to 980 |
| Transfer, n = 300, PA and GC, π_dfs | 600 short runs | 14 to 40 |
| Transfer, all 2003 tasks, PA and GC, π_id | 4006 short runs | 4 to 7 (a per-task π_id run took 3.8 s in the smoke) |
| Seeds 1 and 2 | 8 | 440 to 1,100 |
| MPTP, 6 arms | 6 | 240 to 1,750 |
| TPTP FOF, 6 arms | 6 | several times MPTP, by task count |

A per-task transfer run costs about 4 s of start-up plus 3 to 5 episodes. A
halted run stops after one or two rounds.

## Scope

**One arm is one process.** Within an arm, acting is Python under the GIL.
- `--workers N` runs episodes on threads, and its speed-up is not real. On 16
  problems with π_dfs, two rounds and a 20-second guard:

  | Workers | Wall time | Time-outs | Steps reached at a time-out |
  |---|---|---|---|
  | 1 | 326 s | 12 | 280 to 953 |
  | 4 | 144 s | 23 | 176 to 948 |

  The solved counts agreed, but only by luck: under GIL contention each
  episode gets less CPU before the wall-clock guard fires. Threads therefore
  change the measure (T, the budget curve). Use `--workers 1`.
- An M2k π_dfs or π_markov arm therefore takes its 53 to 140 core-hours as wall
  time: three to six days, on any machine.
- Making a single arm faster needs one of:
  - episodes in separate processes, with the critic's observations sent back.
    This is a harness change: the tap critic runs inside the episode.
  - a shorter wall-clock guard, which is Decision 11.
  - faster steps on large tableaux.

**What fits on this laptop.** The laptop runs four to six arms at a time, about
100 core-hours a day when nothing else runs. That covers:
- the H1 yield check;
- the α pilot and all π_id arms on M2k: hours each;
- transfer on π_id for all 2003 tasks, or a π_dfs sample of a few hundred;
- one pair of M2k π_dfs arms (PA and GC) in parallel, over three to six days.
  That is enough for a first look at H2 and H4.

**What needs a bigger machine.** Everything else on π_dfs and π_markov: the
scheme comparison, the ablation, the seeds, MPTP and TPTP.
- That is about 1,500 to 4,000 core-hours, or 30 to 40 single-process arms.
- On a cluster with a core per arm, the wall time is about that of the slowest
  arm, three to six days.
- On this laptop it would take months.

**The guard and load.** The 120-second guard makes results depend on the machine
and its load, as the thread test shows for contention. Time-outs on a loaded
laptop differ from those on Chapter 5's Xeon cores.
- Run PA and GC of one comparison on the same machine under similar load,
  with no more parallel arms than free cores.
- Keep `--torch-threads 1`, the default, so that training in parallel arms
  does not oversubscribe the cores. It also keeps training identical between
  otherwise identical runs.
- `notes.txt` reports when π_leanCoP, evaluated in every run, disagrees between
  runs. That disagreement is the symptom (Decision 11).

## Not yet available

| Cell or step | What is missing |
|---|---|
| PPO row of tab:gc-scheme-comparison | Chapter 5's PPO loop (not written), writing `evaluation.jsonl` on this split |
| Strict transfer (π_0 uniform random) | a `--base random` option in the harness (assumed name) |
| Cheap H1 yield check | a `--no-evaluation` option (assumed name); without it the check also evaluates π_1 |
| Share self-contained at the minimum size | `closed_sized` and `self_contained_sized` in `RelabellingCounts` (proposed); `report.py` reads them |
| Strict "from unsolved" | every source per reached task, not the first |
| MPTP and TPTP rows | the corpora (not downloaded) and the runs |
| Seed spread | no aggregation over seeds in `report.py`; one manifest per seed |
| Figures in the thesis | pgfplots is not loaded, and the four figure bodies are still to be written; the `.dat` files are ready |
| tab:gc-scheme-comparison | no placeholder in the chapter yet; head above |

## Decisions to confirm

1. **"Whole corpus"** means train ∪ holdout, so the holdout tasks are counted
   inside it. The alternative is the train split alone: set `whole =
   ["train"]` in the manifest and rename the column.
2. **Holdout** is 20 % with seed 0.
3. **α.** Either keep 0.5 fixed in advance and run the ablation after, or choose
   it in the π_id pilot on training tasks.
4. **Training protocol.** Use Chapter 5's early stopping (patience 5, at most
   100 epochs). The alternative is to train to convergence (`--target-accuracy
   1.0 --epochs 200`, no patience), which Chapter 5 found worth up to +34 tasks
   at higher cost.
5. **π_0 for transfer.** Strict uniform random, or the first-action chooser
   stated as a deviation.
6. **Transfer surface and sample.** π_dfs with n ≈ 300, or π_id on all tasks.
7. **Examples columns of tab:gc-relabelling.** Unique choicepoints of the last
   retraining (as implemented), or the critic's tallies of examples added (in
   the row comment).
8. **Share self-contained.** Keep the definition, or switch to sub-tableaux of
   at least `min_applications` (needs the two count fields).
9. **W in tab:gc-scheme-comparison.** It is on the tasks that every scheme
   present solves. When the PPO row arrives, either include it, which moves
   the other rows, or keep the common set fixed without it.
10. **Budget boundary.** The harness counts a closure at exactly H as a success,
    as Chapter 3 defines T, and the curve uses T ≤ H′. `imitation`'s
    `success_curve` and Chapter 5's runs cut such a closure off. This is a
    one-step difference at the boundary only.
11. **The 120-second guard** on a laptop. Either keep it and run every
    comparison on one machine with `--workers 1`, or rely on the step budget
    alone where time allows. A shorter guard would make arms faster but would
    change what counts as solved.
12. **fig:gc-rounds.** Halted runs are carried on to π_5. The bars are reached
    tasks per round, and the lines count training tasks only.
13. **π_leanCoP.** Its numbers come from the `pi_leancop` evaluation inside the
    runs (iterative deepening, first action, same options), not from a separate
    run.
14. **fig:gc-directness.** It is drawn on the common solved set, as the caption
    says, not on each agent's own solved tasks.
