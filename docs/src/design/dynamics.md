# Dynamics

The transition system a policy acts in. This is `environment/`, sitting on
`syntax` and `constraints` and knowing nothing above it: no budgets, no
schedules, no statuses, no processes, and no problems-as-files.

## The system

A matrix *M* induces a transition system

    P(M) = (S, A, s0, T, S✓)

whose states are annotated partial connection tableaux for *M*, whose actions
are tableau edits, whose initial state is the empty tableau, and whose goal set
*S✓* is the closed tableaux. `T` is partial: it is defined exactly on the edits
the calculus admits at a state, and `A(s)` denotes the actions enabled there.

Notation is the inter-conjecture paper's, unchanged. Where this doc and the
thesis describe the same object they use the same symbols for it.

Everything a proof needs is in the state. Nothing about *how* the tableau was
built is -- no stack, no depth bound, no record of what has been tried. That
belongs to a policy.

## What a state holds

The state is *[d, ω]*: the derivation together with its static context. The
derivation is the tableau, the rigid substitution accumulated so far, and the
proof-object annotations undoing needs. The context ω is the matrix itself,
stamped with its logic and domain -- they parameterize which connections are
admissible and whether a closed tableau's constraints are satisfiable, so two
stamps over the same clauses are two transition systems. Identity is by
content: the same matrix reached through different formulations compares
equal, which is what lets agent memory about ω transfer on content rather than
provenance. Turning a *file* into a state is parsing and clausification,
which is `run`'s job, not the calculus's.

The static/dynamic split is load-bearing beyond tidiness: relabelling a
trajectory rewrites the context half of *[d, ω]*, and that is only legal
because ω never contaminates *d*.

## Actions

An edit either extends the tableau or removes part of it.

**Applying a rule** to an open goal: start, extension, reduction, or
factorization. Each records what it introduced -- the nodes it added and the
constraints it posted -- so that undoing it is well defined.

Start selection, factorization scope, and the depth limit are query options
on the same footing: `apply_actions(state, goal, factorization=...,
start=..., depth_limit=...)`. The calculus validates whatever it is asked
about; which subset to serve is the caller's option, and "conjecture" start
falls back to the positive clauses when the matrix has no conjecture-role
clauses, matching leanCoP. Under a depth limit, extension candidates whose
clause is not ground are withheld at the limit, and the withheld ones whose
terms unify are reported with their positions -- that report is what lets an
iterative-deepening agent decide whether deepening could still change
anything. What keeps this sound is the completeness criterion in
[running](running.md): ignoring redundant rule families is free, pruning
non-redundant ones forfeits the exhaustion claim.

**Undoing an application** at a node. Any application the tableau carries may be
undone, not only the most recent, so the action space is not a stack. A policy
that wants stack search imposes it in its own memory; the system does not.

## What a transition guarantees

Soundness rests here. A policy that acts only through `T` produces a sequence of
valid partial tableaux, so any accepting state it reaches is a checkable closed
tableau. Nothing a policy does can produce an unsound proof, because `T` admits
only edits the calculus permits.

Completeness rests elsewhere. Whether the reachable accepting states are ever
reached depends on how a policy explores, and a policy that prunes -- as
restricted backtracking does -- may make some unreachable. That distinction
matters for what an exhausted search is allowed to claim; see
[running](running.md).

## Undoing

A prune removes the dependent rule applications and resets the constraints they
introduced. Because the substitution is global, dependence is not confined to
the pruned subtree: an application elsewhere may have been justified by a
binding the prune retracts.

Three properties make arbitrary-node undo well defined:

- **The solved form depends on the set of live applications, not their order.**
  A most general unifier is a function of the constraint set, so removing a
  constraint and re-solving gives the same result however the survivors were
  ordered.
- **Acyclicity is preserved.** A surviving binding set is a subset of one that
  already passed an occurs check.
- **Regularity cannot be newly violated.** Pruning only weakens the
  substitution, and regularity forbids equal literals on a branch.

What remains is the obligation to re-validate closures whose justification was
retracted, and to cascade when reopening one invalidates another. Undo meets it
in two steps:

- **Re-solving connections.** Constraint deltas record only what an
  application introduced, so an application that used an earlier binding
  without introducing one of its own records no dependence on it. Only
  applications made after a removed one can have used its bindings, so their
  bindings are rolled back and each re-solves its connection, in the order the
  applications were made, from the bindings of those made before it, taking
  ownership of what it needs. One whose connection no longer unifies is
  removed. Re-solving on top of the bindings they kept would not do: an
  application could then connect through a binding a later one owns, and a
  later chronological undo of that one would break the connection without
  re-solving it. A chronological undo leaves no later application and
  re-solves nothing.
- **Re-validating factorizations.** A factorization is removed when its source
  has been removed or reopened, or, in equality mode, when its two literals are
  no longer equal under the substitution.

A removal can retract further bindings or reopen further goals, so both steps
repeat until every remaining application is justified. Since a factorization is
applied only from a closed source and removed once that source reopens,
factorization dependencies stay acyclic.

## Regularity

A regularity condition removes a transition from consideration when it would put
two equal same-polarity literals on one branch. It is an admissibility side
condition, so it lives in the system rather than in a policy: an irregular edit
is not something a policy may choose to avoid, it is something `T` does not
admit. With rigid variables it matters which literals are compared and under
which substitution, and `Dynamics.apply_actions` takes a `regularity` mode:

- `"leancop"`, the default, is leanCoP's check: when a goal is acted on, the
  goal and its open siblings must differ from every literal on its active path
  under the current substitution. Closed literals are not checked again and the
  connected literal of an extension is never checked, so later bindings can
  leave a closed branch irregular.
- `"path"` is the condition of Otten's connection calculus: the goal literals
  on every branch stay distinct under every later substitution. A candidate is
  rejected when a literal it adds equals one above it on its branch, or when
  its bindings make two literals on a branch equal.
- `"branch"` is Letz and Stenz's definition: as `"path"`, with the connected
  literal of each extension counted as a leaf of its branch.

Stepwise parity with leanCoP holds in `"leancop"` mode.

## The boundary with policies

`Dynamics` decides what is admissible. A policy decides what to do among the
admissible. The interface between them is one function:

```python
Agent.__call__: State -> Action | None
```

Everything a policy wants to remember -- a stack of untried alternatives, a
depth bound, a search tree, a learned scorer -- is its own state, and none of it
is visible to the system. That is what makes a leanCoP-style search and a
planner instances of the same interface rather than variants of the system.

The composition of policies from smaller parts, and why it fits reactive
policies but not planners, is in [running](running.md).

!!! note "When iterative deepening stops"

    The ID agent deepens only if the iteration reached a candidate the bound
    withheld: one whose place in the goal's list of alternatives came up
    after every alternative before it had been tried. This is leanCoP's
    `pathlim` flag, kept in the agent's memory, so it needs nothing from the
    chooser. Under cut a closed goal's remaining alternatives are discarded,
    so a withheld candidate listed after the one that closed the goal never
    counts. An iteration that fails without such a hit is a fixed point: a
    deeper bound would replay it. It refutes the problem only when the search
    is complete (no cut or scut, positive start); otherwise the agent gives
    up. The two m2k overclaims once documented here (t100_relat_1,
    t10_enumset1) were fixed by e09c9e8.

!!! warning "Known gap"

    Iterative deepening does not respect this boundary today. Trace-parity work
    against `{i,m}leanCoP` pushed path-limit tracing and extension-candidate
    bookkeeping into the policy, so legal action generation is no longer
    entirely `Dynamics`'. The current behaviour is what parity requires and
    should not be changed to fix the layering; the target is an ID that is again
    a small search-control layer over DFS, with candidate generation back where
    it belongs.
