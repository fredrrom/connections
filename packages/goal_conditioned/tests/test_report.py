"""The Chapter 6 measures over run directories, on hand-checked toy runs.

The fixtures hold six tasks: a-d are trained on, e and f are held out, and
the budget is H = 100. ``m2k-pa-dfs`` solves a, b, c and e; ``m2k-gc-dfs``
solves a, c, d, e and f; the tasks both solve are a, c and e.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from goal_conditioned.report import (
    HOLDOUT,
    TRAIN,
    Report,
    RunSpec,
    ablation_rows,
    budget_curve,
    budget_points,
    common_solved,
    histogram,
    holdout_leaks,
    identity,
    load_manifest,
    main,
    outcomes,
    read_run,
    relabelling_yield,
    rounds_series,
    solved,
    summarise,
    task_level,
    transfer_points,
)

FIXTURES = Path(__file__).parent / "fixtures"
RUNS = FIXTURES / "runs"
WHOLE = (TRAIN, HOLDOUT)


def final(name: str, splits=WHOLE):
    run = read_run(RUNS / name)
    found = outcomes(run, run.final_agent, splits)
    assert found is not None
    return found


def test_task_level_measures_compare_on_the_common_solved_set():
    pa, gc = final("m2k-pa-dfs"), final("m2k-gc-dfs")
    common = common_solved(pa, gc)
    assert common == {"a.p", "c.p", "e.p"}, "b (PA only) and d, f (GC only) are out"

    left, right = task_level(pa, common), task_level(gc, common)
    assert left.tasks == right.tasks == 3
    assert left.steps == pytest.approx((10 + 8 + 30) / 3)
    assert left.proof_size == pytest.approx((5 + 8 + 15) / 3)
    assert left.directness == pytest.approx((0.5 + 1.0 + 0.5) / 3)
    assert left.waste == pytest.approx((5 + 0 + 15) / 3)
    assert right.steps == pytest.approx((5 + 16 + 15) / 3)
    assert right.directness == pytest.approx((1.0 + 0.5 + 1.0) / 3)
    assert right.waste == pytest.approx((0 + 8 + 0) / 3)
    assert right.steps is not None and right.proof_size is not None
    assert right.waste == pytest.approx(right.steps - right.proof_size)


def test_task_level_refuses_a_task_the_agent_did_not_solve():
    pa, gc = final("m2k-pa-dfs"), final("m2k-gc-dfs")
    with pytest.raises(ValueError, match="common solved set"):
        task_level(pa, solved(gc))


def test_whole_corpus_and_holdout_are_counted_apart():
    assert len(solved(final("m2k-pa-dfs"))) == 4
    assert len(solved(final("m2k-pa-dfs", (TRAIN,)))) == 3
    assert len(solved(final("m2k-pa-dfs", (HOLDOUT,)))) == 1
    assert len(solved(final("m2k-gc-dfs"))) == 5
    assert len(solved(final("m2k-gc-dfs", (HOLDOUT,)))) == 2


def test_budget_curve_is_read_off_the_stopping_times():
    gc = final("m2k-gc-dfs")  # solved after T = 5, 16, 40, 15, 50 of six tasks
    horizon = 100
    assert budget_points(gc, horizon) == (1, 5, 15, 16, 40, 50, 100)

    budgets = (1, 4, 5, 15, 16, 49, 50, 100)
    curve = budget_curve(gc, budgets, horizon)
    # A run that closed after T steps counts under every budget H' >= T.
    assert [round(6 * share) for share in curve] == [0, 0, 1, 2, 3, 4, 5, 5]
    assert curve[-1] == pytest.approx(len(solved(gc)) / len(gc))

    with pytest.raises(ValueError, match="exceeds the run budget"):
        budget_curve(gc, (101,), horizon)
    with pytest.raises(ValueError, match="recorded at H = 100"):
        budget_points(gc, 50)


def test_reached_tasks_from_commanded_tasks_never_solved():
    run = read_run(RUNS / "m2k-gc-dfs")
    found = relabelling_yield(run)
    assert found is not None
    assert (found.rounds, found.closed_seen, found.self_contained) == (2, 30, 15)
    assert found.self_contained_share == pytest.approx(0.5)
    assert found.reached == 5
    assert found.replay_failures == 1
    # The unique choicepoints of the last retraining, not the tallies.
    assert (found.examples_commanded, found.examples_reached) == (10, 12)
    # The passes solved {a} and then {a, c}. d is solved only by the final
    # agent, which collects no data, so it counts as never solved: k1 (a)
    # and k4 (c) do not count, k2 (b), k3 (d) and k5 (d) do.
    assert found.from_unsolved == 3
    assert found.unsolved_sources == 2
    assert (found.added_commanded, found.added_reached) == (10, 12)
    assert found.sized_share is None, "the critic does not count by size"


def test_self_contained_share_at_the_minimum_size(tmp_path):
    run_dir = tmp_path / "sized"
    run_dir.mkdir()
    payload = json.loads((RUNS / "m2k-gc-dfs" / "relabelling.json").read_text())
    payload["counts"]["0"].update(closed_sized=4, self_contained_sized=1)
    payload["counts"]["1"].update(closed_sized=4, self_contained_sized=3)
    (run_dir / "relabelling.json").write_text(json.dumps(payload))
    found = relabelling_yield(read_run(run_dir))
    assert found is not None
    assert found.self_contained_share == pytest.approx(15 / 30)
    assert found.sized_share == pytest.approx(4 / 8)


def test_from_unsolved_is_missing_without_the_training_records(tmp_path):
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    source = RUNS / "m2k-gc-dfs" / "relabelling.json"
    (run_dir / "relabelling.json").write_text(source.read_text())
    found = relabelling_yield(read_run(run_dir))
    assert found is not None and found.reached == 5
    assert found.from_unsolved is None
    assert found.examples_commanded is None


def test_rounds_series_ends_with_the_final_agent():
    points = rounds_series(read_run(RUNS / "m2k-gc-dfs"))
    assert points is not None
    assert [(p.index, p.solved, p.ever_solved, p.reached) for p in points] == [
        (0, 1, 1, None),
        (1, 2, 2, 3),
        (2, 3, 3, 2),
    ]


def test_a_halted_run_is_carried_on_to_the_last_round(tmp_path):
    run_dir = tmp_path / "halted"
    shutil.copytree(RUNS / "m2k-gc-dfs", run_dir)
    rounds = json.loads((run_dir / "rounds.json").read_text())
    (run_dir / "rounds.json").write_text(json.dumps({**rounds, "stopped": "halted"}))
    points = rounds_series(read_run(run_dir), rounds=4)
    assert points is not None
    assert [(p.index, p.solved, p.reached) for p in points[2:]] == [
        (2, 3, 2),
        (3, 3, 0),
        (4, 3, 0),
    ]
    finished = rounds_series(read_run(RUNS / "m2k-gc-dfs"), rounds=4)
    assert finished is not None and len(finished) == 3, "only a halted run is carried"


def test_a_run_is_identified_by_its_config():
    assert identity(read_run(RUNS / "m2k-gc-dfs-used")) == {
        "corpus": "M2k",
        "scheme": "GC",
        "surface": "dfs",
        "variant": "context=used",
    }
    assert identity(read_run(RUNS / "m2k-corrective-markov"))["surface"] == "markov"
    # PA ignores alpha, so its 0.5 in the settings is not a variant.
    assert identity(read_run(RUNS / "m2k-pa-dfs"))["variant"] == "default"

    report = Report.load(load_manifest(FIXTURES / "manifest.toml"))
    assert report.run("M2k", "GC", "dfs", "context=used") is not None
    spec = RunSpec(dir=RUNS / "m2k-gc-dfs-used", variant="alpha=0.25")
    report.identify(spec, report.read(spec.dir))
    assert any("config says 'context=used'" in note for note in report.notes)


def test_transfer_deltas_and_histograms():
    report = Report.load(load_manifest(FIXTURES / "manifest.toml"))
    (spec,) = report.manifest.transfer
    points = {p.problem: p for p in transfer_points(report, spec)}
    assert set(points) == {"a.p", "b.p", "c.p"}, "absolute and relative paths match"
    assert points["a.p"].delta_success == 0
    assert points["a.p"].delta_directness == pytest.approx(1.0 - 0.5)
    assert points["b.p"].delta_success == -1
    assert points["b.p"].delta_directness is None, "pi_Omega does not solve b"
    assert points["c.p"].delta_success == 1
    assert [p.base_solved for p in points.values()] == [True, False, False]

    counts = dict(histogram(p.delta_success for p in points.values()))
    assert (counts[-1.0], counts[0.0], counts[1.0]) == (1, 1, 1)
    assert sum(counts.values()) == 3
    summary = summarise([p.delta_success for p in points.values()])
    assert (summary.mean, summary.median) == (0, 0)
    assert summary.better == summary.worse == pytest.approx(1 / 3)


def test_a_missing_run_or_file_is_a_missing_cell_not_an_error():
    run = read_run(RUNS / "does-not-exist")
    assert run.evaluation is None and run.notes
    used = read_run(RUNS / "m2k-gc-dfs-used")
    assert used.training is None and used.relabelling is None
    assert any("relabelling.json: missing" in note for note in used.notes)
    assert relabelling_yield(used) is None
    assert rounds_series(used) is None


def test_holdout_tasks_in_training_are_reported(tmp_path):
    run_dir = tmp_path / "leaky"
    run_dir.mkdir()
    (run_dir / "split.json").write_text((RUNS / "m2k-gc-dfs" / "split.json").read_text())
    (run_dir / "examples.jsonl").write_text(
        json.dumps({"chosen_index": 0, "problem_path": "corpora/m2k/e.p#reached:k9"})
        + "\n"
    )
    assert holdout_leaks(read_run(run_dir)) == {"e.p"}
    assert holdout_leaks(read_run(RUNS / "m2k-gc-dfs")) == frozenset()


def test_tasks_sharing_a_file_name_are_refused(tmp_path):
    run_dir = tmp_path / "clash"
    run_dir.mkdir()
    (run_dir / "split.json").write_text(
        json.dumps({"seed": 0, "train": ["x/a.p", "y/a.p"], "holdout": []})
    )
    run = read_run(run_dir)
    assert run.split is None
    assert any("share the key" in note for note in run.notes)


def test_the_cli_writes_every_table_and_figure(tmp_path):
    assert main([str(FIXTURES / "manifest.toml"), "--out", str(tmp_path)]) == 0
    written = {path.name for path in tmp_path.iterdir()}
    assert {
        "tab-gc-relabelling.tex",
        "tab-gc-task-level.tex",
        "tab-gc-corpus-level.tex",
        "tab-gc-scheme-comparison.tex",
        "tab-gc-ablation.tex",
        "fig-gc-directness-m2k-dfs.dat",
        "fig-gc-rounds-m2k.dat",
        "fig-gc-budget-m2k.dat",
        "fig-gc-transfer-m2k-gc-dfs-js.dat",
        "fig-gc-transfer-m2k-gc-dfs-jd.dat",
        "fig-gc-transfer-m2k-gc-dfs-tasks.csv",
        "fig-gc-transfer-m2k-gc-dfs-summary.csv",
        "runs.csv",
        "notes.txt",
    } <= written

    def rows(name: str) -> list[str]:
        return (tmp_path / name).read_text().splitlines()

    def data(name: str) -> list[str]:
        return [row for row in rows(name) if not row.startswith("#")]

    relabelling = rows("tab-gc-relabelling.tex")
    assert relabelling[0].startswith(r"M2k & 30 & 0.50 & 5 & 3 & 1 & 10 & 12 \\")
    assert relabelling[1] == r"MPTP & -- & -- & -- & -- & -- & -- & -- \\"

    corpus = rows("tab-gc-corpus-level.tex")
    assert corpus[0] == (
        r"M2k & \(\pi_{\text{leanCoP}}\) & \multicolumn{2}{c}{1} & "
        r"\multicolumn{2}{c}{0} \\"
    )
    assert corpus[1] == r" & \(\pi_{\mathrm{markov}}\) & 3 & 3 & 1 & 0 \\"
    assert corpus[2] == r" & \(\pi_{\mathrm{dfs}}\) & 4 & 5 & 1 & 2 \\"
    assert corpus[3] == r" & \(\pi_{\mathrm{id}}\) & 2 & -- & 0 & -- \\"

    task = rows("tab-gc-task-level.tex")
    assert task[1].startswith(
        r" & \(\pi_{\mathrm{dfs}}\) & 16.0 & 12.0 & 9.3 & 9.3 & 0.67 & 0.83 & 6.7 & 2.7 \\"
    )
    assert task[1].endswith("common solved set: 3 tasks")

    schemes = rows("tab-gc-scheme-comparison.tex")
    # W of pi_markov on the tasks PA, GC and corrective all solve: a and b.
    assert schemes[0].startswith(r"PA & 4 & 1 & 3 & 1 & 5.5 \\")
    assert schemes[1] == r"PPO & -- & -- & -- & -- & -- \\"
    assert schemes[2].startswith(r"proof relabelling & 5 & 2 & 3 & 0 & 0.5 \\")
    assert schemes[3].startswith(r"corrective relabelling & -- & -- & 3 & 1 & 1.0 \\")

    ablation = rows("tab-gc-ablation.tex")
    assert ablation[0] == r"mix \(\alpha\) & \(0\) (PA) & 4 & 1 \\"
    assert ablation[2] == r" & \(0.5\) (default) & 5 & 2 \\"
    assert ablation[5] == r" & used clauses & 1 & 0 \\"
    assert ablation[7] == r" & outermost only & -- & -- \\"

    assert data("fig-gc-directness-m2k-dfs.dat") == [
        "pa gc F",
        "0 0 0",
        "0.5 0.5 0.333333",
        "0.5 1 0.666667",
        "1 1 1",
        "1 1 1",
    ]
    assert data("fig-gc-rounds-m2k.dat") == [
        "round leancop pa gc gc_reached pa_ever gc_ever",
        "0 1 1 1 nan 1 1",
        "1 1 2 2 3 2 2",
        "2 1 3 3 2 3 3",
    ]
    budget = data("fig-gc-budget-m2k.dat")
    assert budget[0].split() == [
        "H", "leancop", "pa_markov", "gc_markov", "pa_dfs", "gc_dfs", "pa_id"
    ]
    assert budget[-1].split()[0] == "100"
    assert data("fig-gc-transfer-m2k-gc-dfs-js.dat")[1:2] == ["-1 1 0.333333"]

    notes = (tmp_path / "notes.txt").read_text()
    assert "runs/missing: no such run" in notes


def test_a_json_manifest_can_move_the_single_surface_outputs(tmp_path):
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "horizon": 100,
                "rounds": 2,
                "surface": "id",
                "runs": [str(RUNS / "m2k-pa-id"), {"dir": str(RUNS / "m2k-pa-dfs")}],
            }
        )
    )
    report = Report.load(load_manifest(manifest))
    assert report.manifest.surface == "id"
    ablation = ablation_rows(report)
    assert ablation[0] == r"mix \(\alpha\) & \(0\) (PA) & 2 & 0 \\", "PA pi_id"

