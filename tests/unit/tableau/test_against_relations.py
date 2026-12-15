"""The tableau package against the relations it replaces, step by step.

Temporary: removed with ``connections.relations``; the golden traces keep
the comparison afterwards.
"""

from __future__ import annotations

import random

import pytest

from connections.relations import proof as old
from connections.relations.search.dfs import DepthFirst
from connections.relations.search.dfs import DfsSettings as OldDfsSettings
from connections.tableau import DfsTableau, Tableau
from tests.unit.tableau.cases import (
    DFS_SETTINGS,
    MATRICES,
    PROOF_SETTINGS,
    encode,
)


def _old_proof(name: str) -> old.ProofSettings:
    new = PROOF_SETTINGS[name]
    return old.ProofSettings(
        start=new.start, factorization=new.factorization, regularity=new.regularity
    )


@pytest.mark.parametrize("settings", sorted(PROOF_SETTINGS))
@pytest.mark.parametrize("name", sorted(MATRICES))
def test_the_tableau_offers_what_the_symmetric_closure_did(
    name: str, settings: str
) -> None:
    relation = old.SymmetricClosure(MATRICES[name](), _old_proof(settings))
    state = relation.initial()
    x = Tableau(MATRICES[name](), PROOF_SETTINGS[settings])
    for seed in (0, 1):
        rng = random.Random(seed)
        for _ in range(40):
            before = relation.enabled(state)
            actions = x.actions()
            assert [encode(s) for s in before] == [encode(a) for a in actions]
            assert state.success == x.closed
            if not actions or x.closed:
                break
            i = rng.randrange(len(actions))
            relation.step(state, before[i])
            x.apply(actions[i])


@pytest.mark.parametrize("name", sorted(MATRICES))
def test_the_marked_tableau_offers_what_depth_first_did(name: str) -> None:
    for settings, dfs in DFS_SETTINGS.items():
        for seed in (0, 1, 2):
            relation = DepthFirst(
                MATRICES[name](),
                settings=OldDfsSettings(
                    iterative_deepening=dfs.iterative_deepening,
                    cut=dfs.cut,
                    early_backtracking=dfs.early_backtracking,
                    completeness_bound=dfs.completeness_bound,
                ),
            )
            state = relation.initial()
            x = DfsTableau(MATRICES[name](), dfs=dfs)
            rng = random.Random(seed)
            for step in range(80):
                before = relation.enabled(state)
                actions = x.actions()
                where = (settings, seed, step)
                assert [encode(s) for s in before] == [encode(a) for a in actions], (
                    where
                )
                assert (state.bound, state.rounds, state.stopped) == (
                    x.bound,
                    x.rounds,
                    x.stopped,
                ), where
                if not actions or x.closed:
                    break
                i = rng.randrange(len(actions))
                relation.step(state, before[i])
                x.apply(actions[i])
