"""Phase 7.1C-2: the logical-role configuration (``deploy/backup/roles.toml``).

Backups never contain roles or passwords (``pg_dumpall --globals-only`` is
not used). Roles are created on the target by ``bootstrap_roles.sql``, and
compared everywhere by LOGICAL name, so source and target clusters may name
their roles differently.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from packly.cli.backup_manifest import RoleMap


@dataclass(frozen=True)
class RoleConfig:
    map: RoleMap
    owner: str  # the NOLOGIN owner of a restored database (actual name)
    login: tuple[str, ...] = ()  # login roles; passwords come from the secret store
    expected_settings: list[Any] = field(default_factory=list)
    expected_acls: list[Any] = field(default_factory=list)


def parse_roles(document: dict[str, Any]) -> RoleConfig:
    logical = document.get("logical", {})
    target = document.get("target", {})
    if not isinstance(logical, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in logical.items()
    ):
        raise ValueError("roles.toml: [logical] must map role names to logical names")
    owner = target.get("owner")
    if not isinstance(owner, str) or not owner:
        raise ValueError("roles.toml: [target] owner is required")
    if logical.get(owner) != "owner":
        raise ValueError("roles.toml: the target owner must map to the logical 'owner'")
    login = tuple(target.get("login", ()))
    return RoleConfig(
        map=RoleMap(dict(logical)),
        owner=owner,
        login=login,
        expected_settings=list(document.get("expected_settings", [])),
        expected_acls=list(document.get("expected_acls", [])),
    )


def load_roles(path: Path) -> RoleConfig:
    with open(path, "rb") as handle:
        return parse_roles(tomllib.load(handle))
