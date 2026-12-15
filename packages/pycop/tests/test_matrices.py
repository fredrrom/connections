from __future__ import annotations

import json
from pathlib import Path
import shutil
from typing import Any

import pytest

from pycop.parity.matrices import SCHEMA, excluded, main, one_row, summary

needs_swipl = pytest.mark.skipif(shutil.which("swipl") is None, reason="needs swipl")

# Two rows as the run on the i9 wrote them (2026-12-14), schema v1.
I9_ROWS: list[dict[str, Any]] = [
    {
        "match": "identical",
        "native": {
            "baseline_mb": 34.7,
            "clauses": 15,
            "literals": 37,
            "peak_mb": 34.7,
            "seconds": 0.0055,
            "status": "ok",
        },
        "native_only": [],
        "problem": "l20_zfmisc_1.p",
        "reference": {
            "clauses": 15,
            "literals": 37,
            "peak_mb": 31.1,
            "seconds": 0.0249,
            "status": "ok",
        },
        "reference_only": [],
        "schema": "pycop.clausification_parity_row.v1",
        "settings": [],
    },
    {
        "match": None,
        "native": {
            "baseline_mb": 60.4,
            "clauses": None,
            "literals": None,
            "peak_mb": 408.6,
            "seconds": 61.3713,
            "status": "timeout",
        },
        "native_only": [],
        "problem": "ALG/ALG053+1.p",
        "reference": {
            "clauses": None,
            "literals": None,
            "peak_mb": 2316.7,
            "seconds": 60.1128,
            "status": "timeout",
        },
        "reference_only": [],
        "schema": "pycop.clausification_parity_row.v1",
        "settings": [],
    },
]


def test_summary_reads_the_rows_of_the_i9_run():
    counts = summary(I9_ROWS)["default"]

    assert counts["problems"] == 2
    assert counts["native"] == {"ok": 1, "timeout": 1}
    assert counts["reference"] == {"ok": 1, "timeout": 1}
    assert counts["match"] == {"identical": 1}
    assert counts["seconds"]["native"] == {"median": 0.0055, "max": 0.0055}
    assert counts["clauses"] == {"median": 15, "max": 15}


def test_excluded_lists_the_problems_ours_does_not_pass():
    assert excluded(I9_ROWS) == [("ALG/ALG053+1.p", "default", "timeout", "")]


def test_summarize_writes_the_excluded_list(tmp_path: Path, capsys):
    rows = tmp_path / "rows.jsonl"
    rows.write_text("".join(json.dumps(row) + "\n" for row in I9_ROWS), "utf-8")
    listing = tmp_path / "excluded.tsv"

    assert main(["summarize", str(rows), "--excluded", str(listing)]) == 0

    assert json.loads(capsys.readouterr().out)["default"]["problems"] == 2
    assert listing.read_text("utf-8") == "ALG/ALG053+1.p\tdefault\ttimeout\t\n"


@needs_swipl
def test_one_row_has_the_format_of_the_i9_rows(tmp_path: Path):
    problem = tmp_path / "SYN000+1.p"
    problem.write_text("fof(c,conjecture,((p & q) => (q & p))).\n", encoding="utf-8")

    row = one_row(problem, root=tmp_path, timeout_seconds=30, store=tmp_path / "store")

    assert row["schema"] == SCHEMA
    assert set(row) - {"stored"} == set(I9_ROWS[0])
    assert set(row["native"]) == set(I9_ROWS[0]["native"])
    assert set(row["reference"]) == set(I9_ROWS[0]["reference"])
    assert row["match"] == "identical"
    assert (tmp_path / "store" / "SYN000+1.p").exists()
