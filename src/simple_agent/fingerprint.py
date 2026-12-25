"""The build a turn runs on, as one comparable fingerprint (plan §8.1).

An evaluation number is reproducible only against the exact prompts, guard
skill, decision policy, models, corpus index and environment that produced
it. Each part is hashed from what the runtime actually uses -- the prompt
strings and tool schemas, the guard patterns, the deterministic policy
modules' source, the installed library versions -- so the fingerprint
changes exactly when behaviour can, and is identical on every platform.

Only hashes, the policy version and model names leave the process: no prompt
text and no library version is exposed by the readiness probe that serves it.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import os
import platform
from collections.abc import Mapping
from importlib import metadata as importlib_metadata
from types import ModuleType
from typing import Any

from . import (
    corpus,
    danger_reader,
    decision,
    emergency_screen,
    everyday_signs,
    output_guard,
    profile_context,
    prompts,
    proof,
    skills,
    tools,
)

#: Bump with any intended change to the deterministic decision rules. The
#: source hash next to it still changes when an edit forgets the bump.
# Staff may enter the resource count of a finished case (staff-count); a case is
# decided on every criterion its facts speak to, not on those a search found (every-criterion).
DECISION_POLICY_VERSION = "2026-12-24.every-criterion"
#: The embedding model the corpus index was built with and queries use.
EMBEDDING_MODEL = "text-embedding-3-small"
DEFAULT_UNDERSTANDING_MODEL = "gpt-4.1-mini"
#: The parts a provenance gate requires before a number is publishable.
FINGERPRINT_KEYS = (
    "prompt_sha256",
    "skill_sha256",
    "policy_version",
    "policy_sha256",
    "model",
    "embedding_model",
    "index",
    "environment_sha256",
)
_POLICY_MODULES: tuple[ModuleType, ...] = (
    corpus,
    danger_reader,
    decision,
    emergency_screen,
    everyday_signs,
    output_guard,
    proof,
    profile_context,
    tools,
)
_ENVIRONMENT_PACKAGES = ("deepagents", "langgraph", "langchain-openai", "openai", "numpy", "fastapi", "sqlmodel")


def _sha256(value: Any) -> str:
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _source(module: ModuleType) -> str:
    # Read through linecache in text mode; normalise again so a checkout with
    # CRLF line endings hashes the same as the Linux image.
    return inspect.getsource(module).replace("\r\n", "\n")


def _package_version(name: str) -> str:
    try:
        return importlib_metadata.version(name)
    except importlib_metadata.PackageNotFoundError:
        return "absent"


def understanding_model() -> str:
    """The chat model every simple_agent phase calls (see ``phrasing._call``)."""
    return os.getenv("DEEP_TRIAGE_MODEL", DEFAULT_UNDERSTANDING_MODEL)


def agent_fingerprint(release: Any | None, *, policy: Mapping[str, Any] | None = None) -> dict[str, str]:
    """Fingerprint of this process's agent build against ``release``.

    ``policy`` is the deployment's decision switches (the runtime's
    ``decision_policy``): they change outcomes as surely as the policy
    source does, so ``policy_sha256`` covers both.
    """
    prompt_texts = {
        name: value for name, value in vars(prompts).items() if name.endswith("_PROMPT") and isinstance(value, str)
    }
    environment = {"python": platform.python_version()} | {
        package: _package_version(package) for package in _ENVIRONMENT_PACKAGES
    }
    return {
        "prompt_sha256": _sha256({"prompts": prompt_texts, "tool_schemas": prompts.TOOL_SCHEMAS}),
        "skill_sha256": _sha256(
            {"probe_patterns": list(skills._PROBE_PATTERNS), "refusal": skills.PROBE_REFUSAL_MESSAGE}
        ),
        "policy_version": DECISION_POLICY_VERSION,
        "policy_sha256": _sha256(
            {
                "modules": {module.__name__: _source(module) for module in _POLICY_MODULES},
                "switches": dict(policy or {}),
            }
        ),
        "model": understanding_model(),
        "embedding_model": EMBEDDING_MODEL,
        "index": getattr(release, "release_id", None) or "unreleased",
        "environment_sha256": _sha256(environment),
    }
