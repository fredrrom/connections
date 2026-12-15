"""The tableau package against traces recorded from the relations it replaced.

Each trace is a uniform random walk: its labels, and at every state a
fingerprint of the actions offered, in order. The walk is made again on the
tableau and must offer the same actions and take the same labels.
"""

from __future__ import annotations

import gzip
import json
from pathlib import Path
from typing import Any

import pytest

from tests.unit.dynamics.cases import MATRICES, closure, depth_first, walk

FIXTURE = Path(__file__).parents[2] / "fixtures" / "golden_traces.json.gz"


def _traces() -> list[dict[str, Any]]:
    with gzip.open(FIXTURE, "rt") as fh:
        return json.load(fh)["traces"]


TRACES = _traces()


@pytest.mark.parametrize("kind", ["closure", "dfs"])
@pytest.mark.parametrize("name", sorted(MATRICES))
def test_the_walks_of_the_replaced_relations_are_made_again(
    name: str, kind: str
) -> None:
    cases = [t for t in TRACES if t["matrix"] == name and t["kind"] == kind]
    assert cases
    for trace in cases:
        make = closure if kind == "closure" else depth_first
        x = make(name, trace["settings"])
        labels, digests = walk(x, trace["seed"], trace["steps"])
        where = (trace["settings"], trace["seed"])
        assert digests == trace["digests"], where
        assert labels == trace["labels"], where
