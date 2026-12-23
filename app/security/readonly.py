"""Read-only enforcement by construction.

* Adapters must subclass ``ReadOnlyAdapter``; defining a public method whose name implies mutation
  raises ``TypeError`` at class-definition time.
* The agent tool registry (``TOOL_REGISTRY``) lists every tool the investigation can call, each flagged
  read-only. ``assert_registry_read_only`` is exercised by the test-suite.
* There is intentionally no function anywhere in the code base that executes remediation.
"""
from __future__ import annotations

import re
from typing import Any, Callable

FORBIDDEN_METHOD_PATTERN = re.compile(
    r"^(create|insert|update|upsert|delete|remove|drop|write|set|put|post|patch|push|commit|apply|deploy|"
    r"restart|reboot|stop|start|kill|exec|execute|run|shell|invoke|rollback|revert|scale|modify|mutate|"
    r"grant|revoke|attach|detach|reset|truncate)(_|$)",
    re.I,
)

_ALLOWED_PUBLIC = {"collect", "describe", "source_type", "name", "origin", "is_configured"}


class ReadOnlyViolation(TypeError):
    pass


class ReadOnlyAdapter:
    """Base class for all evidence adapters."""

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        for attr, value in cls.__dict__.items():
            if attr.startswith("_") or not callable(value):
                continue
            if attr in _ALLOWED_PUBLIC:
                continue
            if FORBIDDEN_METHOD_PATTERN.match(attr):
                raise ReadOnlyViolation(
                    f"{cls.__name__}.{attr}() looks write-capable. NEXUS AI adapters are read-only."
                )


# Tool registry used by the workflow. Each tool is a pure read/analysis function.
TOOL_REGISTRY: dict[str, dict[str, Any]] = {}


def register_tool(name: str, description: str) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    def deco(fn: Callable[..., Any]) -> Callable[..., Any]:
        TOOL_REGISTRY[name] = {"description": description, "read_only": True, "callable": fn}
        return fn

    return deco


def assert_registry_read_only() -> None:
    for name, meta in TOOL_REGISTRY.items():
        if not meta["read_only"]:
            raise ReadOnlyViolation(f"tool {name} is not read-only")
        if FORBIDDEN_METHOD_PATTERN.match(name):
            raise ReadOnlyViolation(f"tool name {name} implies mutation")
