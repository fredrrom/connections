from __future__ import annotations

from pathlib import Path

from pycop.cli import main


def test_prove_prints_the_szs_status(tmp_path: Path, capsys):
    problem = tmp_path / "tautology.p"
    problem.write_text("fof(c,conjecture,(p=>p)).\n", encoding="utf-8")

    assert main(["prove", str(problem), "--leancop", "[cut,comp(7)]"]) == 0

    out = capsys.readouterr().out
    assert "% SZS status Theorem for tautology.p" in out


def test_prove_with_a_run_file(tmp_path: Path, capsys):
    problem = tmp_path / "open.p"
    problem.write_text("fof(c,conjecture,p).\n", encoding="utf-8")
    run_file = tmp_path / "run.toml"
    run_file.write_text("budget = 50\n[search]\ncut = false\n", encoding="utf-8")

    assert main(["prove", str(problem), "--config", str(run_file)]) == 0

    assert "% SZS status CounterSatisfiable for open.p" in capsys.readouterr().out


def test_no_command_prints_the_usage(capsys):
    assert main([]) == 2
    assert "pycop prove" in capsys.readouterr().err
