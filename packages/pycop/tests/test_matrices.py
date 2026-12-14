from __future__ import annotations

import json
from pathlib import Path
import shutil

import pytest

from pycop.matrices import excluded, main, one_row, summary

needs_swipl = pytest.mark.skipif(shutil.which("swipl") is None, reason="needs swipl")


def _row(problem: str, native: str, match: str | None, error_type: str = "") -> dict:
    native_side = {"status": native, "seconds": 0.1, "clauses": 3, "literals": 5}
    if error_type:
        native_side["error_type"] = error_type
    return {
        "problem": problem,
        "settings": [],
        "reference": {"status": "ok", "seconds": 0.2, "clauses": 3, "literals": 5},
        "native": native_side,
        "match": match,
    }


def test_summary_counts_statuses_and_matches() -> None:
    rows = [
        _row("A/A1+1.p", "ok", "identical"),
        _row("A/A2+1.p", "ok", "reordered"),
        _row("B/B1+1.p", "error", None, "RecursionError"),
        _row("B/B2+1.p", "timeout", None),
    ]

    counts = summary(rows)["default"]

    assert counts["problems"] == 4
    assert counts["native"] == {"ok": 2, "error": 1, "timeout": 1}
    assert counts["match"] == {"identical": 1, "reordered": 1}
    assert counts["native_errors"] == {"RecursionError": 1}


def test_excluded_lists_the_problems_ours_does_not_pass() -> None:
    rows = [
        _row("A/A1+1.p", "ok", "identical"),
        _row("B/B1+1.p", "error", None, "RecursionError"),
    ]

    assert excluded(rows) == [("B/B1+1.p", "default", "error", "RecursionError")]


@needs_swipl
def test_one_row_matches_leancop_on_a_small_problem(tmp_path: Path) -> None:
    problem = tmp_path / "SYN000+1.p"
    problem.write_text("fof(c,conjecture,((p & q) => (q & p))).\n", encoding="utf-8")

    row = one_row(problem, root=tmp_path, timeout_seconds=30)

    assert row["problem"] == "SYN000+1.p"
    assert row["reference"]["status"] == "ok"
    assert row["native"]["status"] == "ok"
    assert row["match"] in {"identical", "reordered"}


@needs_swipl
def test_run_resumes_without_repeating_problems(tmp_path: Path) -> None:
    corpus = tmp_path / "Problems" / "SYN"
    corpus.mkdir(parents=True)
    (corpus / "SYN000+1.p").write_text("fof(c,conjecture,(p => p)).\n")
    (corpus / "SYN000+2.p").write_text("fof(a,axiom,p).\nfof(c,conjecture,p).\n")
    out = tmp_path / "rows.jsonl"
    arguments = [
        "run",
        "--root",
        str(tmp_path / "Problems"),
        "--pattern",
        "*+*.p",
        "--out",
        str(out),
        "--timeout",
        "30",
    ]

    assert main(arguments) == 0
    assert main(arguments) == 0

    rows = [json.loads(line) for line in out.read_text().splitlines()]
    assert sorted(row["problem"] for row in rows) == [
        "SYN/SYN000+1.p",
        "SYN/SYN000+2.p",
    ]


def test_clauses_are_compared_up_to_renaming_per_clause() -> None:
    from pycop.matrices import _match

    ours = {"normalized_clauses": ["[p('$VAR'(0))]", "[q('$VAR'(1),'$VAR'(3))]"]}
    theirs = {"normalized_clauses": ["[p('$VAR'(0))]", "[q('$VAR'(2),'$VAR'(5))]"]}
    swapped = {"normalized_clauses": ["[q('$VAR'(1),'$VAR'(3))]", "[p('$VAR'(0))]"]}

    assert _match(ours, theirs) == "identical"
    assert _match(ours, swapped) == "reordered"


@needs_swipl
def test_run_stores_our_matrices_with_a_manifest(tmp_path: Path) -> None:
    corpus = tmp_path / "Problems" / "SYN"
    corpus.mkdir(parents=True)
    (corpus / "SYN000+1.p").write_text("fof(a,axiom,p).\nfof(c,conjecture,p).\n")
    store = tmp_path / "clausified"

    assert (
        main(
            [
                "run",
                "--root",
                str(tmp_path / "Problems"),
                "--pattern",
                "*+*.p",
                "--out",
                str(tmp_path / "rows.jsonl"),
                "--store",
                str(store),
            ]
        )
        == 0
    )

    stored = store / "SYN" / "SYN000+1.p"
    assert stored.read_text().count("cnf(") >= 1
    entry = json.loads((store / "manifest.jsonl").read_text().splitlines()[0])
    assert entry["path"] == "SYN/SYN000+1.p"
    assert entry["source_has_conjecture"] is True


@needs_swipl
def test_rows_record_peak_memory_and_the_store_its_recipe(tmp_path: Path) -> None:
    corpus = tmp_path / "Problems" / "SYN"
    corpus.mkdir(parents=True)
    (corpus / "SYN000+1.p").write_text("fof(c,conjecture,(p => p)).\n")
    store = tmp_path / "clausified"
    out = tmp_path / "rows.jsonl"
    arguments = ["run", "--root", str(tmp_path / "Problems"), "--pattern", "*+*.p"]
    arguments += ["--out", str(out), "--store", str(store), "--memory-mb", "2048"]

    assert main(arguments) == 0

    row = json.loads(out.read_text().splitlines()[0])
    assert row["native"]["peak_mb"] >= row["native"]["baseline_mb"] > 0
    assert row["reference"]["peak_mb"] > 0
    recipe = json.loads((store / "corpus.json").read_text())
    assert recipe["memory_mb"] == 2048 and recipe["pattern"] == "*+*.p"
