from eval.simple_runtime.golden_validator import atom_matches, satisfied_esi


def test_independent_validator_honours_optional_discriminator_when_present():
    atom = {"authority_scope": "CLINICAL_AUTHORITY", "atom_type": "DECISION_CRITERION", "requirements": [{"fact_target_id": "resource", "operator": "EQ", "expected_value": 1, "required": False}], "decision_effect": {"impact": "ASSIGN_ESI", "candidate_esi": 4}}
    # Silence proves nothing: an all-optional branch needs one known condition (plan P0-02).
    assert not atom_matches(atom, {})
    assert atom_matches(atom, {"resource": 1})
    assert not atom_matches(atom, {"resource": 2})


def test_independent_validator_selects_most_urgent_satisfied_esi():
    atoms = {
        "esi1": {"authority_scope": "CLINICAL_AUTHORITY", "atom_type": "DECISION_CRITERION", "requirements": [{"fact_target_id": "airway", "operator": "EQ", "expected_value": "OBSTRUCTED"}], "decision_effect": {"impact": "ASSIGN_ESI", "candidate_esi": 1}},
        "esi3": {"authority_scope": "CLINICAL_AUTHORITY", "atom_type": "DECISION_CRITERION", "requirements": [{"fact_target_id": "resource", "operator": "GTE", "expected_value": 2}], "decision_effect": {"impact": "ASSIGN_ESI", "candidate_esi": 3}},
    }
    assert satisfied_esi(atoms, {"airway": "OBSTRUCTED", "resource": 2}) == (1, ["esi1"])


def test_a_bare_condition_is_its_own_branch_in_either_position():
    condition = {"fact_target_id": "airway", "operator": "EQ", "expected_value": "OBSTRUCTED"}
    pair = [{"fact_target_id": "a", "operator": "EQ", "expected_value": 1}, {"fact_target_id": "b", "operator": "EQ", "expected_value": 2}]
    for requirements in ([pair, condition], [condition, pair]):
        atom = {"requirements": requirements, "decision_effect": {"impact": "ASSIGN_ESI", "candidate_esi": 1}}
        assert atom_matches(atom, {"airway": "OBSTRUCTED"})
        assert atom_matches(atom, {"a": 1, "b": 2})
        assert not atom_matches(atom, {"a": 1})


def test_a_d_point_esi_3_to_5_criterion_needs_its_resource_count():
    atom = {
        "decision_point": "D_RESOURCE_PREDICTION",
        "requirements": [
            {"fact_target_id": "fever", "operator": "EQ", "expected_value": "YES"},
            {"fact_target_id": "fact_target:resource_count", "operator": "GTE", "expected_value": 2, "required": False},
        ],
        "decision_effect": {"impact": "ASSIGN_ESI", "candidate_esi": 3},
    }
    assert not atom_matches(atom, {"fever": "YES"})
    assert atom_matches(atom, {"fever": "YES", "fact_target:resource_count": 2})
