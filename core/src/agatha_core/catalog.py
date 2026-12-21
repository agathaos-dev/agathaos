"""Typed access to the agatha/v0 catalog of event types (spec/schemas/catalog.json).

The catalog ships inside the package as a byte-identical copy of the spec file
(decision 0026).
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache
from importlib.resources import files
from types import MappingProxyType
from typing import Any


@dataclass(frozen=True)
class ActorKindSpec:
    name: str
    fields: tuple[str, ...]
    optional: tuple[str, ...]
    schemes: tuple[str, ...]
    key_class: str


@dataclass(frozen=True)
class TypeSpec:
    name: str
    actors: tuple[str, ...]
    roles: tuple[str, ...]
    data: tuple[str, ...]
    logs: tuple[str, ...]  # the kinds of log the type belongs to (spec section 9, "Logs")
    # Whether a batch signature may sign it (spec section 3): True, False,
    # "replicas" (only an event carrying `replicates`) or "invitation" (a replica, or
    # an event of an invitation batch: one `person.added` and that person's
    # `role.granted` events).
    batch: bool | str = True
    # Groups of `data` fields of which an event carries exactly one (spec section 8,
    # step 3), such as `proposal` or `proposals` (section 6, "Lists of proposals").
    one_of: tuple[tuple[str, ...], ...] = ()


@dataclass(frozen=True)
class Catalog:
    format: str
    actor_kinds: Mapping[str, ActorKindSpec]
    tools: tuple[str, ...]
    tool_pattern: str
    organization_pattern: str
    logs: tuple[str, ...]
    roles: tuple[str, ...]
    types: Mapping[str, TypeSpec]
    enums: Mapping[str, tuple[str | int, ...]]
    anchors: Mapping[str, tuple[str, ...]]
    anchors_optional: Mapping[str, tuple[str, ...]]  # typed by spec section 7
    rules: Mapping[str, tuple[str, ...]]  # known rule kinds and their fields
    rules_optional: Mapping[str, tuple[str, ...]]  # typed by spec section 8, "Rules"

    def type_spec(self, name: str) -> TypeSpec | None:
        return self.types.get(name)

    def is_valid_tool(self, tool: str) -> bool:
        return tool in self.tools or re.fullmatch(self.tool_pattern, tool) is not None

    def is_organization_id(self, value: object) -> bool:
        return isinstance(value, str) and re.fullmatch(self.organization_pattern, value) is not None


def _parse(raw: Mapping[str, Any]) -> Catalog:
    actor_kinds = {
        name: ActorKindSpec(
            name=name,
            fields=tuple(spec["fields"]),
            optional=tuple(spec.get("optional", ())),
            schemes=tuple(spec["schemes"]),
            key_class=spec["key_class"],
        )
        for name, spec in raw["actor_kinds"].items()
    }
    types = {
        name: TypeSpec(
            name=name,
            actors=tuple(spec["actors"]),
            roles=tuple(spec["roles"]),
            data=tuple(spec["data"]),
            logs=tuple(spec.get("logs", ("team",))),
            batch=spec.get("batch", True),
            one_of=tuple(tuple(group) for group in spec.get("one_of", ())),
        )
        for name, spec in raw["types"].items()
    }
    return Catalog(
        format=raw["format"],
        actor_kinds=MappingProxyType(actor_kinds),
        tools=tuple(raw["tools"]),
        tool_pattern=raw["tool_pattern"],
        organization_pattern=raw["organization_pattern"],
        logs=tuple(raw["logs"]),
        roles=tuple(raw["roles"]),
        types=MappingProxyType(types),
        enums=MappingProxyType({k: tuple(v) for k, v in raw["enums"].items()}),
        anchors=MappingProxyType({k: tuple(v) for k, v in raw["anchors"].items()}),
        anchors_optional=MappingProxyType(
            {k: tuple(v) for k, v in raw["anchors_optional"].items()}
        ),
        rules=MappingProxyType({k: tuple(v) for k, v in raw["rules"].items()}),
        rules_optional=MappingProxyType({k: tuple(v) for k, v in raw["rules_optional"].items()}),
    )


@cache
def load_catalog() -> Catalog:
    text = files("agatha_core").joinpath("catalog.json").read_text(encoding="utf-8")
    return _parse(json.loads(text))


CATALOG = load_catalog()
