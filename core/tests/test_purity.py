"""Invariant 3: the projection reads no clock, randomness, network or environment."""

import ast
from pathlib import Path

import agatha_core

PACKAGE = Path(agatha_core.__file__).resolve().parent
FORBIDDEN = {
    "time",
    "datetime",
    "random",
    "secrets",
    "os",
    "socket",
    "urllib",
    "http",
    "subprocess",
    "uuid",
}
PURE_MODULES = [
    "projection",
    "order",
    "canonical",
    "ids",
    "validate",
    "models",
    "catalog",
    "metrics",
    "task_view",
    "members",
    "rules",
    "queues",
    "proposals",
    "report",
    "utc",
    "progress",
    "decision_graph",
]


def imported_roots(module: str) -> set[str]:
    tree = ast.parse((PACKAGE / f"{module}.py").read_text(encoding="utf-8"))
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            roots.add(node.module.split(".")[0])
    return roots


def test_pure_modules_import_nothing_impure() -> None:
    for module in PURE_MODULES:
        assert not imported_roots(module) & FORBIDDEN, module


def test_projection_imports_only_pure_core_modules() -> None:
    core_imports = {
        node.module
        for node in ast.walk(ast.parse((PACKAGE / "projection.py").read_text(encoding="utf-8")))
        if isinstance(node, ast.ImportFrom)
        and node.module
        and node.module.startswith("agatha_core")
    }
    allowed = {f"agatha_core.{m}" for m in [*PURE_MODULES, "crypto", "encoding"]}
    assert core_imports <= allowed
