from __future__ import annotations

import json
from pathlib import Path
import shutil
from typing import Any

import pytest

from pycop.parity.matrices import (
    SCHEMA,
    excluded,
    main,
    one_row,
    prolog_atom,
    prolog_number,
    prolog_symbol,
    summary,
)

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


# What SWI-Prolog 9.2 and 10.0 print with write_canonical for the same terms.
_ATOMS = {
    "abc": "abc",
    "Abc": "'Abc'",
    "aBc": "aBc",
    "_a": "'_a'",
    "0": "'0'",
    "37.97615": "'37.97615'",
    "$true__m": "'$true__m'",
    "@<_terminates": "'@<_terminates'",
    "==>": "==>",
    "+": "+",
    ".": "'.'",
    "A proposition": "'A proposition'",
    "it's": "'it\\'s'",
    "back\\slash": "'back\\\\slash'",
    "#": "#",
    "": "''",
    "!": "!",
    ";": ";",
    ",": "','",
    "|": "'|'",
    "[]": "'[]'",
    "{}": "{}",
    "/*x": "'/*x'",
    "aé": "aé",
    "1a": "'1a'",
}
_NUMBERS = {
    "0": "0",
    "-5": "-5",
    "+5": "+(5)",
    "1/2": "/(1,2)",
    "-3/4": "/(-3,4)",
    "+3/4": "/(+(3),4)",
    "37.97615": "37.97615",
    "2.50": "2.5",
    "1e5": "100000.0",
    "0.0001": "0.0001",
    "0.00001": "1.0e-5",
    "999999999999999.0": "999999999999999.0",
    "1.0e15": "1.0e+15",
    "12.5e20": "1.25e+21",
    "-2.5e-9": "-2.5e-9",
}


def test_atoms_print_as_write_canonical_prints_them():
    assert {name: prolog_atom(name) for name in _ATOMS} == _ATOMS


def test_numbers_print_as_prolog_reads_them():
    assert {text: prolog_number(text) for text in _NUMBERS} == _NUMBERS


def test_symbols_print_by_their_kind():
    assert prolog_symbol('"Apple"') == '"Apple"'
    assert prolog_symbol('"say \\"hi\\""') == '"say \\"hi\\""'
    assert prolog_symbol("'0'") == "'0'"
    assert prolog_symbol("0") == "0"
    assert prolog_symbol("'+'") == "+"
    assert prolog_symbol("'it\\'s'") == "'it\\'s'"
    assert prolog_symbol("p_defini") == "p_defini"


@needs_swipl
def test_constants_of_every_kind_match_leancop(tmp_path: Path):
    problem = tmp_path / "SYN000+1.p"
    problem.write_text(
        "fof(a,axiom,(p(\"Apple\") & p('0') & p(0) & p(37.5) & p(-2) & p(1/2)"
        " & p('AuntAgatha') & p('A b') & p('it\\'s') & '@<_x'(a) & r('+',c)))."
        "\nfof(c,conjecture,q).\n",
        encoding="utf-8",
    )

    for settings in ((), ("conj",)):
        row = one_row(problem, root=tmp_path, settings=settings, timeout_seconds=30)
        assert row["match"] == "identical", (settings, row)


@needs_swipl
def test_conj_without_a_conjecture_marks_like_leancop(tmp_path: Path):
    problem = tmp_path / "GRP000+1.p"
    problem.write_text(
        "fof(a1,axiom,![X]:f(X,e) = X).\nfof(a2,axiom,![X]:(p(X) | X = e)).\n",
        encoding="utf-8",
    )

    row = one_row(problem, root=tmp_path, settings=("conj",), timeout_seconds=30)

    assert row["match"] == "identical", row
