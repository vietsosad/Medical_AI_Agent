from __future__ import annotations

from typing import Any


def _compare(actual: Any, operator: str, expected: Any) -> bool:
    if operator == "EQ":
        return actual == expected
    if operator == "NEQ":
        return actual != expected
    try:
        left, right = float(actual), float(expected)
    except (TypeError, ValueError):
        return False
    return {"GT": left > right, "GTE": left >= right, "LT": left < right, "LTE": left <= right}.get(operator, False)


def _resource_count_is_required(atom: dict[str, Any]) -> bool:
    effect = atom.get("decision_effect") or {}
    return (
        str(atom.get("decision_point") or "").startswith("D_")
        and effect.get("impact") == "ASSIGN_ESI"
        and effect.get("candidate_esi") in {3, 4, 5}
    )


def _branch_matches(branch: list[dict[str, Any]], facts: dict[str, Any], *, require_resource_count: bool) -> bool:
    """One AND-branch: every required condition known and matching, every
    known optional one matching, and at least one condition actually known.

    Written independently of ``src/simple_agent/decision.py`` on purpose --
    the two implement the same rule (see that module's docstring) and
    cross-check each other through the dataset labels.
    """
    known = 0
    for condition in branch:
        key = condition.get("fact_target_id")
        required = condition.get("required", True) or (
            require_resource_count and key == "fact_target:resource_count"
        )
        if key not in facts:
            if required:
                return False
            continue
        if not _compare(facts[key], str(condition.get("operator", "EQ")), condition.get("expected_value")):
            return False
        known += 1
    return known > 0


def atom_matches(atom: dict[str, Any], facts: dict[str, Any]) -> bool:
    """Independent evaluator for the corpus's list-of-AND-branches format."""
    requirements = atom.get("requirements") or []
    require_resource_count = _resource_count_is_required(atom)
    if not requirements:
        return False
    if all(isinstance(item, dict) for item in requirements):
        branches = [requirements]
    else:
        branches = [item if isinstance(item, list) else [item] for item in requirements]
    return any(_branch_matches(branch, facts, require_resource_count=require_resource_count) for branch in branches)


def required_conditions(atom: dict[str, Any], branch_index: int = 0) -> list[dict[str, Any]]:
    requirements = atom.get("requirements") or []
    if not requirements:
        return []
    if isinstance(requirements[0], dict):
        return [item for item in requirements if item.get("required", True)]
    branch = requirements[min(branch_index, len(requirements) - 1)]
    return [item for item in branch if item.get("required", True)] if isinstance(branch, list) else []


def branch_conditions(atom: dict[str, Any], branch_index: int = 0) -> list[dict[str, Any]]:
    """All conditions for the selected branch, including optional discriminators."""
    requirements = atom.get("requirements") or []
    if not requirements:
        return []
    if isinstance(requirements[0], dict):
        return list(requirements)
    branch = requirements[min(branch_index, len(requirements) - 1)]
    return list(branch) if isinstance(branch, list) else []


def satisfied_esi(atoms: dict[str, dict[str, Any]], facts: dict[str, Any]) -> tuple[int | None, list[str]]:
    hits: list[tuple[int, str]] = []
    for atom_id, atom in atoms.items():
        effect = atom.get("decision_effect") or {}
        level = effect.get("candidate_esi")
        if atom.get("authority_scope") != "CLINICAL_AUTHORITY" or atom.get("atom_type") != "DECISION_CRITERION":
            continue
        if effect.get("impact") != "ASSIGN_ESI" or not isinstance(level, int):
            continue
        if atom_matches(atom, facts):
            hits.append((level, atom_id))
    if not hits:
        return None, []
    level = min(item[0] for item in hits)
    return level, [atom_id for atom_level, atom_id in hits if atom_level == level]
