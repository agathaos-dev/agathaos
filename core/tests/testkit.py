"""Shared helpers for core tests: reference modules and signed test logs.

The log builder and the software authenticator live in spec/reference so the
vector generators and these tests build logs the same way. Test-only: nothing
here is importable from agatha_core.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

from agatha_core.validate import KeyInfo

ROOT = Path(__file__).resolve().parents[2]
REFERENCE = ROOT / "spec" / "reference"
VECTORS = ROOT / "spec" / "vectors"


def load_reference(name: str) -> ModuleType:
    if name in sys.modules:
        return sys.modules[name]
    if str(REFERENCE) not in sys.path:
        sys.path.insert(0, str(REFERENCE))
    spec = importlib.util.spec_from_file_location(name, REFERENCE / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def load_vector(name: str) -> Any:
    return json.loads((VECTORS / name).read_text(encoding="utf-8"))


def vector_keys(table: dict[str, dict[str, str]]) -> dict[str, list[KeyInfo]]:
    """Keys table of structural.json as validate expects it."""
    return {
        key_id: [KeyInfo(v["key_class"], bytes.fromhex(v["public_key_hex"]))]
        for key_id, v in table.items()
    }


soft_webauthn = load_reference("soft_webauthn")
log_builder = load_reference("log_builder")
