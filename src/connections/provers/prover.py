"""A prover is a search relation and a policy (D32); a search is its run.

The loop is the same for every search relation and policy: compute the
enabled steps, let the policy sample one, make it; stop at a proof, when no
step is left, or when the step budget or the wall-clock guard runs out.
"""

from __future__ import annotations

from dataclasses import dataclass
import time
from typing import Any

from connections.provers.policies.base import Observation, Policy
from connections.provers.record import Search, Verdict
from connections.relations.proof.inferences import Step, Undo
from connections.relations.search.base import SearchRelation


@dataclass
class Prover:
    """A search relation with a policy."""

    relation: SearchRelation[Any]
    policy: Policy

    def search(
        self,
        budget: int,
        *,
        seed: int = 0,
        record: bool = False,
        timeout: float | None = None,
    ) -> Search:
        """One search of at most ``budget`` steps."""

        relation, policy = self.relation, self.policy
        policy.seed(seed)
        state = relation.initial()
        result = Search(verdict="budget", seed=seed, trace=[] if record else None)
        clock = time.perf_counter
        start = clock()
        enabled_total = 0
        verdict: Verdict = "budget"
        while True:
            tableau = relation.tableau(state)
            if tableau.success:
                verdict = "proved"
                break
            if result.steps >= budget:
                break
            if timeout is not None and clock() - start > timeout:
                verdict = "time"
                break
            t0 = clock()
            steps = relation.enabled(state)
            t1 = clock()
            if not steps:
                verdict = "exhausted"
                result.seconds_enabled += t1 - t0
                break
            step: Step = policy(Observation(tableau, steps))
            t2 = clock()
            relation.step(state, step)
            t3 = clock()
            result.seconds_enabled += t1 - t0
            result.seconds_policy += t2 - t1
            result.seconds_step += t3 - t2
            result.steps += 1
            enabled_total += len(steps)
            if isinstance(step, Undo):
                result.undos += 1
            else:
                result.inferences += 1
            result.max_tableau = max(result.max_tableau, len(tableau.inferences))
            if result.trace is not None:
                result.trace.append(step)
        result.verdict = verdict
        result.seconds = clock() - start
        result.mean_enabled = enabled_total / result.steps if result.steps else 0.0
        if verdict == "proved":
            result.proof_inferences = len(relation.tableau(state).inferences)
        return result


__all__ = ["Prover"]
