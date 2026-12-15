from __future__ import annotations

from pathlib import Path

import pytest

from connections.dynamics import DfsSettings, DfsTableau, ProofSettings, Tableau
from connections.problem.clausify import matrix_from_file
from pycop.config import ClausalForm, Config, split_options


def test_leancop_options_name_our_settings():
    config = Config.from_leancop("[def,conj,reo(3),cut,comp(7)]")

    assert config.clausal_form == ClausalForm("def", 3, True)
    assert config.proof == ProofSettings(
        start="conjecture", factorization="identity", regularity="leancop"
    )
    assert config.search == DfsSettings(
        iterative_deepening=True, cut=True, completeness_bound=7
    )
    assert config.policy == "leancop"


def test_no_options_is_leancop_without_cut():
    config = Config.from_leancop([], regularity="letz")

    assert config.search == DfsSettings(iterative_deepening=True)
    assert config.proof.regularity == "letz"


@pytest.mark.parametrize("options", ["[scut]", "[noeq]", "[comp(7)]"])
def test_options_we_do_not_model_are_refused(options: str):
    with pytest.raises(ValueError):
        Config.from_leancop(options)


def test_split_options_keeps_parentheses():
    assert split_options("[def,reo(2),comp(7)]") == ["def", "reo(2)", "comp(7)"]
    assert split_options("cut") == ["cut"]


def test_a_run_file_sets_every_part(tmp_path: Path):
    run_file = tmp_path / "run.toml"
    run_file.write_text(
        'budget = 500\nrelation = "dfs"\n'
        '[proof]\nregularity = "none"\n'
        "[search]\ncut = true\ncompleteness_bound = 3\n"
        '[policy]\nname = "undo"\nseed = 7\nc = 12\n',
        encoding="utf-8",
    )

    config = Config.from_toml(run_file)

    assert config.budget == 500
    assert config.proof.regularity == "none"
    assert config.search == DfsSettings(
        iterative_deepening=True, cut=True, completeness_bound=3
    )
    assert (config.policy, config.seed, config.c) == ("undo", 7, 12)


def test_the_closure_has_no_search_settings(tmp_path: Path):
    config = Config.from_dict({"relation": "closure", "policy": {"name": "uniform"}})
    problem = tmp_path / "p.p"
    problem.write_text("fof(c,conjecture,(p=>p)).\n", encoding="utf-8")
    matrix = matrix_from_file(problem)

    assert config.search is None
    assert type(config.initial(matrix)) is Tableau
    assert isinstance(Config().initial(matrix), DfsTableau)
