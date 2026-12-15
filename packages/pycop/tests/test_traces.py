from __future__ import annotations

from pathlib import Path
import shutil

import pytest

from pycop.config import Config
from pycop.parity.traces import (
    CASES,
    events,
    first_difference,
    run_cases,
    strip_truncation,
    strip_wind_down,
)
from connections.dynamics import DfsTableau
from connections import prover

needs_swipl = pytest.mark.skipif(shutil.which("swipl") is None, reason="needs swipl")


def test_a_pure_wind_down_tail_is_stripped():
    assert strip_wind_down(
        ["start", "extension"], ["start", "extension", "cut", "cut", "pathlim"]
    ) == ["start", "extension"]


def test_a_wind_down_tail_with_search_in_it_is_kept():
    reference = ["start", "extension", "cut", "extension"]
    assert strip_wind_down(["start", "extension"], reference) == reference


def test_stripping_needs_our_trace_to_be_a_prefix():
    reference = ["start", "extension", "cut"]
    assert strip_wind_down(["start", "reduction"], reference) == reference
    assert strip_wind_down(["a", "b", "c"], ["a", "b"]) == ["a", "b"]


def test_a_truncation_tail_without_inferences_is_stripped():
    native = ["start", "extension", "backtrack"]
    assert strip_truncation(native, native + ["pathlim_hit", "backtrack"]) == native
    kept = native + ["backtrack", "extension"]
    assert strip_truncation(native, kept) == kept


def test_first_difference_names_the_index_and_both_events():
    assert first_difference(["a", "b"], ["a", "c"]) == {
        "index": 1,
        "native": "b",
        "reference": "c",
    }
    assert first_difference(["a"], ["a", "cut"]) == {
        "index": 1,
        "native": None,
        "reference": "cut",
    }
    assert first_difference(["a"], ["a"]) is None


def test_our_events_for_a_tautology(tmp_path: Path):
    problem = tmp_path / "t.p"
    problem.write_text("fof(c,conjecture,(p=>p)).\n", encoding="utf-8")
    config = Config.from_leancop(["cut", "comp(7)"])
    matrix = config.clausal_form.matrix(problem)
    search = prover.run(config.initial(matrix), config.make_policy(), 100)
    x = config.initial(matrix)
    assert isinstance(x, DfsTableau)

    assert events(x, search.labels) == ["start", "extension", "cut"]


@needs_swipl
def test_the_classical_cases_take_leancops_steps():
    rows = run_cases()

    assert [Path(row["problem"]).stem for row in rows] == [case.name for case in CASES]
    for row in rows:
        assert row["status_match"], row
        assert row["trace_match"], row
