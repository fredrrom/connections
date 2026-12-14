from connections.syntax.formula import Atom, Function, Prefix, Variable
from connections.problem.matrix import Clause, Literal, Matrix
from connections.environment.actions import ApplyAction, UndoAction
from connections.environment.dynamics import Dynamics
from connections.environment.rules import Extension, Reduction, Start
from connections.environment.state import State
from connections.environment.tableau import Tableau


def lit(name: str, *args, neg: bool = False) -> Literal:
    return Literal(atom=Atom(name, args), polarity=not neg)


def literal_symbol(state: State, goal_id: int) -> str:
    literal = state.source_literal_at(goal_id)
    assert literal is not None
    return literal.atom.symbol


def literal_arg(state: State, goal_id: int, index: int = 0):
    literal = state.source_literal_at(goal_id)
    assert literal is not None
    return literal.atom.args[index]


def scoped_literal_arg(state: State, goal_id: int, index: int = 0):
    context = state.literal_context_at(goal_id)
    assert context is not None
    literal, instance_id = context
    variable = literal.atom.args[index]
    return variable if instance_id is None else (instance_id, variable)


def scoped_literal_ref(state: State, goal_id: int, index: int = 0):
    context = state.literal_context_at(goal_id)
    assert context is not None
    literal, instance_id = context
    return literal.atom.args[index], instance_id


def scoped_rule_literal_arg(rule, index: int = 0):
    variable = rule.clause.literal(index).atom.args[0]
    return variable if rule.instance_id is None else (rule.instance_id, variable)


def binding(variable, target, instance_id=None):
    return variable, (target, instance_id)


def _state_for(matrix: Matrix) -> State:
    problem = matrix
    tableau = Tableau()
    return State(problem, tableau)


def apply_rule(state: State, parent_goal_id: int, rule):
    return state.apply_rule(
        parent_goal_id=parent_goal_id,
        rule=rule,
    )


def test_dynamics_exposes_structured_goal_and_proof_step_views():
    state = _state_for(
        Matrix(
            (
                Clause((lit("p"), lit("q"))),
                Clause((lit("p", neg=True),)),
                Clause((lit("q", neg=True),)),
            )
        )
    )
    tableau = state.tableau
    dynamics = Dynamics

    assert tuple(goal.goal_id for goal in state.fringe) == (tableau.root_goal_id,)
    assert tuple(tableau.rule_applications) == ()

    start = dynamics.apply_actions(state, tableau.root).start[0]
    assert isinstance(start, ApplyAction)

    dynamics.transition(state, start)

    assert [literal_symbol(state, goal.goal_id) for goal in state.fringe] == [
        "p",
        "q",
    ]
    assert len(tableau.rule_applications) == 1
    assert (
        tableau.rule_applications[
            next(iter(tableau.rule_applications))
        ].rule.__class__.__name__.lower()
        == "start"
    )
    assert isinstance(dynamics.get_undo(state, tableau.root), UndoAction)


def test_dynamics_orders_goal_actions_before_undo():
    state = _state_for(
        Matrix(
            (
                Clause((lit("p"), lit("q"))),
                Clause((lit("p", neg=True),)),
                Clause((lit("q", neg=True),)),
            )
        )
    )
    tableau = state.tableau
    dynamics = Dynamics
    dynamics.transition(state, dynamics.apply_actions(state, tableau.root).start[0])

    goal = state.fringe[0]
    actions = [*dynamics.apply_actions(state, goal).ordered()]
    undo = dynamics.get_undo(state, tableau.root)
    assert undo is not None
    actions.append(undo)

    assert [
        action.rule.__class__.__name__.lower()
        if isinstance(action, ApplyAction)
        else "undo"
        for action in actions
    ] == ["extension", "undo"]
    assert actions[0] == dynamics.apply_actions(state, goal).extension[0]
    assert actions[-1] == undo


def test_dynamics_can_be_constructed_directly_from_problem_and_tableau():
    state = _state_for(
        Matrix(
            (
                Clause((lit("p"), lit("q"))),
                Clause((lit("p", neg=True),)),
                Clause((lit("q", neg=True),)),
            )
        )
    )
    dynamics = Dynamics

    assert len(dynamics.apply_actions(state, state.tableau.root).start) == 1


def test_transition_with_no_action_returns_same_state():
    state = _state_for(Matrix((Clause((lit("p"),)),)))

    assert Dynamics.transition(state, None) is state


def test_dynamics_returns_no_apply_actions_for_regularizable_goal():
    state = _state_for(
        Matrix(
            (
                Clause((lit("p"),)),
                Clause((lit("p", neg=True), lit("q"))),
                Clause((lit("q", neg=True), lit("q"), lit("r"))),
            )
        )
    )
    tableau = state.tableau
    dynamics = Dynamics
    dynamics.transition(state, dynamics.apply_actions(state, tableau.root).start[0])
    dynamics.transition(
        state, dynamics.apply_actions(state, state.fringe[0]).extension[0]
    )
    dynamics.transition(
        state, dynamics.apply_actions(state, state.fringe[0]).extension[0]
    )

    assert [literal_symbol(state, goal.goal_id) for goal in state.fringe] == [
        "q",
        "r",
    ]
    assert not dynamics.apply_actions(state, state.fringe[1])


def test_regularity_ignores_consumed_extension_literal():
    state = State(
        Matrix((Clause((lit("dummy"),)),)),
        Tableau(),
    )
    tableau = state.tableau
    start = apply_rule(state, tableau.root_goal_id, Start(Clause((lit("p"),))))
    (p_goal_id,) = start.child_goal_ids
    first_extension = apply_rule(
        state,
        p_goal_id,
        Extension(lit_idx=0, clause=Clause((lit("p", neg=True), lit("p", neg=True)))),
    )
    (negative_p_goal_id,) = first_extension.child_goal_ids
    second_extension = apply_rule(
        state,
        negative_p_goal_id,
        Extension(lit_idx=0, clause=Clause((lit("p"), lit("q")))),
    )
    (q_goal_id,) = second_extension.child_goal_ids

    assert Dynamics.is_regular(state, tableau.goals[q_goal_id])


def test_regularity_ignores_closed_sibling_literals():
    state = State(
        Matrix((Clause((lit("dummy"),)),)),
        Tableau(),
    )
    tableau = state.tableau
    start = apply_rule(state, tableau.root_goal_id, Start(Clause((lit("q"),))))
    (path_goal_id,) = start.child_goal_ids
    extension = apply_rule(
        state,
        path_goal_id,
        Extension(lit_idx=0, clause=Clause((lit("q", neg=True), lit("q"), lit("r")))),
    )
    left_goal_id, right_goal_id = extension.child_goal_ids

    assert not Dynamics.is_regular(state, tableau.goals[right_goal_id])

    apply_rule(state, left_goal_id, Reduction(source_goal_id=path_goal_id))

    assert Dynamics.is_regular(state, tableau.goals[right_goal_id])


def test_extension_constraint_delta_binds_new_clause_variables_to_older_goal_variables():
    x_var = Variable("X", vid=1)
    y_var = Variable("Y", vid=2)
    state = _state_for(
        Matrix(
            (
                Clause((lit("p", x_var),)),
                Clause((lit("p", y_var, neg=True),)),
            )
        )
    )
    tableau = state.tableau
    dynamics = Dynamics
    dynamics.transition(state, dynamics.apply_actions(state, tableau.root).start[0])

    goal_id = state.fringe[0].goal_id
    extension = dynamics.apply_actions(state, tableau.goals[goal_id]).extension[0]
    clause_var = scoped_rule_literal_arg(extension.rule)

    assert extension.rule.constraint_delta.term_bindings == (
        binding(clause_var, *scoped_literal_ref(state, goal_id)),
    )


def test_start_rule_carries_clause_free_variables():
    free_variable = Variable("X", prefix=Prefix((Function("w"),)))
    state = _state_for(
        Matrix((Clause((lit("p", free_variable),), free_variables=(free_variable,)),))
    )
    start = Dynamics.apply_actions(state, state.tableau.root).start[0]

    assert start.rule.constraint_delta.free_variables == (
        (free_variable, start.rule.instance_id),
    )

    Dynamics.transition(state, start)

    assert state.constraints.free_variables == (
        (free_variable, start.rule.instance_id),
    )


def test_extension_rule_carries_clause_free_variables():
    free_variable = Variable("X", prefix=Prefix((Function("w"),)))
    state = _state_for(
        Matrix(
            (
                Clause((lit("p", Variable("Y")),)),
                Clause(
                    (lit("p", Variable("X"), neg=True),),
                    free_variables=(free_variable,),
                ),
            )
        )
    )
    Dynamics.transition(
        state, Dynamics.apply_actions(state, state.tableau.root).start[0]
    )

    goal = state.fringe[0]
    extension = Dynamics.apply_actions(state, goal).extension[0]

    assert extension.rule.constraint_delta.free_variables == (
        (free_variable, extension.rule.instance_id),
    )

    Dynamics.transition(state, extension)

    assert state.constraints.free_variables == (
        (free_variable, extension.rule.instance_id),
    )


def test_start_rule_rejects_inadmissible_free_variables():
    first = Variable("X", prefix=Prefix((Function("a"),)))
    second = Variable("X", prefix=Prefix((Function("b"),)))
    state = State(
        Matrix(
                (
                    Clause(
                        (lit("p", Variable("X")),),
                        free_variables=(first, second),
                    ),
                )
            ).stamped(logic="D", domain="varying"),
        Tableau(),
    )

    assert Dynamics.apply_actions(state, state.tableau.root).start == ()


def test_extension_rule_rejects_inadmissible_free_variables():
    free_variable = Variable("X", prefix=Prefix((Function("a"),)))
    state = State(
        Matrix(
                (
                    Clause(
                        (
                            lit(
                                "p",
                                Function(
                                    "sk",
                                    prefix=Prefix((Function("a"), Function("b"))),
                                ),
                            ),
                        )
                    ),
                    Clause(
                        (lit("p", Variable("X"), neg=True),),
                        free_variables=(free_variable,),
                    ),
                )
            ).stamped(logic="D", domain="cumulative"),
        Tableau(),
    )
    Dynamics.transition(
        state, Dynamics.apply_actions(state, state.tableau.root).start[0]
    )

    assert Dynamics.apply_actions(state, state.fringe[0]).extension == ()


def test_undo_removes_bindings_owned_by_removed_rule_application():
    x_var = Variable("X", vid=1)
    y_var = Variable("Y", vid=2)
    state = _state_for(
        Matrix(
            (
                Clause((lit("p", x_var),)),
                Clause((lit("p", y_var, neg=True),)),
            )
        )
    )
    dynamics = Dynamics
    dynamics.transition(
        state, dynamics.apply_actions(state, state.tableau.root).start[0]
    )
    goal_id = state.fringe[0].goal_id
    extension = dynamics.apply_actions(state, state.tableau.goals[goal_id]).extension[0]

    dynamics.transition(state, extension)
    assert state.constraints.term_bindings

    undo = dynamics.get_undo(state, state.tableau.goals[goal_id])
    assert undo is not None
    dynamics.transition(state, undo)

    assert state.constraints.term_bindings == {}


def test_extension_rules_use_source_clause_instances():
    x_var = Variable("X", vid=1)
    y_var = Variable("Y", vid=2)
    state = _state_for(
        Matrix(
            (
                Clause((lit("p", x_var),)),
                Clause((lit("p", y_var, neg=True), lit("q", y_var))),
            )
        )
    )
    dynamics = Dynamics
    dynamics.transition(
        state, dynamics.apply_actions(state, state.tableau.root).start[0]
    )
    goal_id = state.fringe[0].goal_id

    extension = dynamics.apply_actions(state, state.tableau.goals[goal_id]).extension[0]

    assert extension.rule.clause is state.matrix.clauses[1]
    assert extension.rule.clause_idx == 1
    assert extension.rule.instance_id is not None
    selected_var = scoped_rule_literal_arg(extension.rule, 0)
    sibling_var = scoped_rule_literal_arg(extension.rule, 1)
    assert selected_var == sibling_var
    assert extension.rule.constraint_delta.term_bindings == (
        binding(selected_var, *scoped_literal_ref(state, goal_id)),
    )


def test_reduction_constraint_delta_binds_new_goal_variables_to_older_path_variables():
    x_var = Variable("X", vid=1)
    u_var = Variable("U", vid=2)
    v_var = Variable("V", vid=3)

    state = State(
        Matrix((Clause((lit("dummy"),)),)),
        Tableau(),
    )
    tableau = state.tableau
    start = apply_rule(
        state,
        tableau.root_goal_id,
        Start(Clause((lit("p", x_var, neg=True), lit("q")))),
    )
    path_goal_id, _sibling_goal_id = start.child_goal_ids
    extension = apply_rule(
        state,
        path_goal_id,
        Extension(lit_idx=0, clause=Clause((lit("p", u_var), lit("p", v_var)))),
    )
    (current_goal_id,) = extension.child_goal_ids

    path_var = literal_arg(state, path_goal_id)
    current_var = literal_arg(state, current_goal_id)
    dynamics = Dynamics
    reduction = dynamics.apply_actions(state, tableau.goals[current_goal_id]).reduction[
        0
    ]

    assert reduction.rule.constraint_delta.term_bindings == (
        binding(current_var, path_var),
    )


def test_factorization_sources_from_closed_siblings_on_path_only():
    state = State(
        Matrix((Clause((lit("dummy"),)),)),
        Tableau(),
    )
    tableau = state.tableau
    root = apply_rule(state, tableau.root_goal_id, Start(Clause((lit("p"), lit("q")))))
    closed_goal_id, open_goal_id = root.child_goal_ids

    apply_rule(state, closed_goal_id, Reduction(source_goal_id=tableau.root_goal_id))
    open_step = apply_rule(
        state,
        open_goal_id,
        Extension(lit_idx=0, clause=Clause((lit("q", neg=True), lit("p")))),
    )
    (target_goal_id,) = open_step.child_goal_ids

    assert tableau.goals[open_goal_id].factorization_source_goal_ids_by_signed_symbol[
        lit("p").signed_symbol
    ] == (closed_goal_id,)
    assert (
        lit("p").signed_symbol
        not in tableau.goals[
            target_goal_id
        ].factorization_source_goal_ids_by_signed_symbol
    )
    assert state.current_path_factorization_source_goal_ids_for(
        target_goal_id, lit("p").signed_symbol
    ) == (closed_goal_id,)

    dynamics = Dynamics
    factorization_actions = dynamics.apply_actions(
        state, tableau.goals[target_goal_id]
    ).factorization

    assert len(factorization_actions) == 1
    assert factorization_actions[0].rule.source_goal_id == closed_goal_id
    assert factorization_actions[0].rule.mode == "unify"
    assert (
        str(factorization_actions[0]) == f"factorization(source_goal={closed_goal_id})"
    )

    lemma_actions = dynamics.apply_actions(
        state, tableau.goals[target_goal_id], factorization="equal"
    ).factorization

    assert len(lemma_actions) == 1
    assert lemma_actions[0].rule.source_goal_id == closed_goal_id
    assert lemma_actions[0].rule.mode == "equal"
    assert lemma_actions[0].rule.constraint_delta.term_bindings == ()
    assert str(lemma_actions[0]) == f"lemma(source_goal={closed_goal_id})"
    Dynamics.transition(state, lemma_actions[0])
    assert tableau.goals[target_goal_id].closed is True


def test_factorization_constraint_delta_binds_new_goal_variables_to_closed_source_variables():
    x_var = Variable("X", vid=1)
    y_var = Variable("Y", vid=2)
    state = State(
        Matrix((Clause((lit("dummy"),)),)),
        Tableau(),
    )
    tableau = state.tableau
    root = apply_rule(
        state, tableau.root_goal_id, Start(Clause((lit("p", x_var), lit("q"))))
    )
    closed_goal_id, open_goal_id = root.child_goal_ids

    apply_rule(state, closed_goal_id, Reduction(source_goal_id=tableau.root_goal_id))
    open_step = apply_rule(
        state,
        open_goal_id,
        Extension(lit_idx=0, clause=Clause((lit("q", neg=True), lit("p", y_var)))),
    )
    (target_goal_id,) = open_step.child_goal_ids

    source_var = literal_arg(state, closed_goal_id)
    target_var = literal_arg(state, target_goal_id)
    factorization = Dynamics.apply_actions(
        state, tableau.goals[target_goal_id]
    ).factorization[0]

    lemma_actions = Dynamics.apply_actions(
        state, tableau.goals[target_goal_id], factorization="equal"
    ).factorization

    assert factorization.rule.constraint_delta.term_bindings == (
        binding(target_var, source_var),
    )
    assert factorization.rule.mode == "unify"
    assert lemma_actions == ()


def _apply_clause(state: State, goal_id: int, clause_idx: int, mode="unify") -> None:
    goal = state.tableau.goals[goal_id]
    (action,) = (
        action
        for action in Dynamics.apply_actions(state, goal, factorization=mode).ordered()
        if getattr(action.rule, "clause_idx", None) == clause_idx
    )
    Dynamics.transition(state, action)


def _factorize(state: State, goal_id: int, source_goal_id: int, mode="unify") -> None:
    goal = state.tableau.goals[goal_id]
    (action,) = (
        action
        for action in Dynamics.apply_actions(state, goal, factorization=mode).factorization
        if action.rule.source_goal_id == source_goal_id
    )
    Dynamics.transition(state, action)


def _children(state: State, goal_id: int) -> tuple[int, ...]:
    app_id = state.tableau.goals[goal_id].applied_rule_application_id
    assert app_id is not None
    return tuple(state.tableau.rule_applications[app_id].child_goal_ids)


def _undo_at(state: State, goal_id: int) -> None:
    undo = Dynamics.get_undo(state, state.tableau.goals[goal_id])
    assert undo is not None
    Dynamics.transition(state, undo)


def test_undo_removes_factorizations_whose_source_reopens():
    # The matrix is not valid: P(k1), Q(k1), not R(k1), and R(k2), not P(k2),
    # not Q(k2) falsify every clause. Keeping the factorization below b after
    # its source a reopens would let b serve as a source back into a's
    # subtree, a cycle that closes the tableau.
    x, y, z = Variable("X", vid=1), Variable("Y", vid=2), Variable("Z", vid=3)
    k1, k2 = Function("k1"), Function("k2")
    state = _state_for(
        Matrix(
            (
                Clause((lit("p", x), lit("q", x), lit("r", x)), free_variables=(x,)),
                Clause((lit("p", y, neg=True), lit("q", y)), free_variables=(y,)),
                Clause((lit("q", z, neg=True), lit("p", z)), free_variables=(z,)),
                Clause((lit("q", k1, neg=True),)),
                Clause((lit("r", k2, neg=True),)),
            )
        )
    )
    root = state.tableau.root_goal_id
    _apply_clause(state, root, 0)
    a, b, _ = _children(state, root)
    _apply_clause(state, a, 1)
    (below_a,) = _children(state, a)
    _apply_clause(state, below_a, 3)
    _apply_clause(state, b, 2)
    (below_b,) = _children(state, b)
    _factorize(state, below_b, a)

    _undo_at(state, below_a)

    assert not state.tableau.goals[a].closed
    assert state.tableau.goals[below_b].applied_rule_application_id is None
    assert not state.tableau.goals[b].closed
    sources = {
        action.rule.source_goal_id
        for action in Dynamics.apply_actions(
            state, state.tableau.goals[below_a]
        ).factorization
    }
    assert b not in sources


def test_undo_removes_equality_factorizations_that_lose_their_binding():
    x = Variable("X", vid=1)
    a = Function("a")
    state = _state_for(
        Matrix(
            (
                Clause((lit("p", a), lit("q", x), lit("p", x)), free_variables=(x,)),
                Clause((lit("p", a, neg=True),)),
                Clause((lit("q", a, neg=True),)),
            )
        )
    )
    root = state.tableau.root_goal_id
    _apply_clause(state, root, 0, mode="equal")
    p_a, q_x, p_x = _children(state, root)
    _apply_clause(state, p_a, 1, mode="equal")
    _apply_clause(state, q_x, 2, mode="equal")
    _factorize(state, p_x, p_a, mode="equal")
    assert state.tableau.root.closed

    _undo_at(state, q_x)

    assert state.tableau.goals[p_a].closed, "the source itself is untouched"
    assert state.tableau.goals[p_x].applied_rule_application_id is None, (
        "without the binding of X, p(X) no longer equals p(a)"
    )


def _extension_clauses(state: State, goal_id: int, regularity) -> set[int | None]:
    goal = state.tableau.goals[goal_id]
    return {
        action.rule.clause_idx
        for action in Dynamics.apply_actions(
            state, goal, regularity=regularity
        ).extension
    }


def test_path_regularity_rejects_a_binding_that_repeats_a_closed_literal():
    # p(Y) is closed while Y and Z are unbound, so it differs from its parent
    # p(Z). Closing q(Z) with not q(a) binds Z to a, and p(Y), bound to a
    # when it was closed, then repeats p(Z) on its branch.
    x, y, z, w = (Variable(name, vid=i) for i, name in enumerate("XYZW", 1))
    a, b = Function("a"), Function("b")
    state = _state_for(
        Matrix(
            (
                Clause((lit("p", z), lit("r", b)), free_variables=(z,)),
                Clause(
                    (lit("p", x, neg=True), lit("p", y), lit("q", x)),
                    free_variables=(x, y),
                ),
                Clause((lit("p", a, neg=True),)),
                Clause((lit("q", a, neg=True),)),
                Clause((lit("r", w, neg=True),), free_variables=(w,)),
            )
        )
    )
    root = state.tableau.root_goal_id
    _apply_clause(state, root, 0)
    p_z, _ = _children(state, root)
    _apply_clause(state, p_z, 1)
    p_y, q_z = _children(state, p_z)
    _apply_clause(state, p_y, 2)

    assert 3 in _extension_clauses(state, q_z, "leancop")
    assert 3 not in _extension_clauses(state, q_z, "path")
    assert 3 not in _extension_clauses(state, q_z, "branch")


def test_branch_regularity_rejects_an_extension_whose_connected_literal_repeats():
    # The running example of the paper: extending not P with {P, R} adds a
    # connected leaf P below the ancestor P, which only "branch" counts.
    x = Variable("X", vid=1)
    c = Function("c")
    state = _state_for(
        Matrix(
            (
                Clause((lit("p"), lit("r"))),
                Clause((lit("p", neg=True), lit("q", x)), free_variables=(x,)),
                Clause((lit("p", neg=True), lit("q", c, neg=True))),
                Clause((lit("r", neg=True),)),
            )
        )
    )
    root = state.tableau.root_goal_id
    _apply_clause(state, root, 0)
    p, _ = _children(state, root)
    _apply_clause(state, p, 1)
    (q_x,) = _children(state, p)
    _apply_clause(state, q_x, 2)
    (not_p,) = _children(state, q_x)

    assert 0 in _extension_clauses(state, not_p, "leancop")
    assert 0 in _extension_clauses(state, not_p, "path")
    assert 0 not in _extension_clauses(state, not_p, "branch")
    for regularity in ("leancop", "path", "branch"):
        reductions = Dynamics.apply_actions(
            state, state.tableau.goals[not_p], regularity=regularity
        ).reduction
        assert [action.rule.source_goal_id for action in reductions] == [p]


def test_undo_keeps_bindings_a_later_connection_relied_on():
    # Not valid: P(a), not P(b), not Q(a), Q(b), and not R falsify every
    # clause. Closing p(X) against not p(a) records no binding, since q's
    # extension had already bound X to a. Undoing q's extension must not
    # free X while p(X) stays connected to not p(a).
    x = Variable("X", vid=1)
    a, b = Function("a"), Function("b")
    state = _state_for(
        Matrix(
            (
                Clause((lit("p", x), lit("q", x)), free_variables=(x,)),
                Clause((lit("q", a, neg=True), lit("r"))),
                Clause((lit("p", a, neg=True),)),
                Clause((lit("q", b, neg=True),)),
            )
        )
    )
    root = state.tableau.root_goal_id
    _apply_clause(state, root, 0)
    p_x, q_x = _children(state, root)
    _apply_clause(state, q_x, 1)
    _apply_clause(state, p_x, 2)

    _undo_at(state, q_x)

    assert state.tableau.goals[p_x].closed
    assert 3 not in _extension_clauses(state, q_x, "leancop"), (
        "X is still a for p(X), so q(X) cannot close against not q(b)"
    )
