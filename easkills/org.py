"""Optional organisational ownership catalog (``org/teams.yaml``).

When a repository maintains ``org/teams.yaml``, ``validate`` checks that every
``owner``, ``businessOwner``, ``technicalOwner`` and ``dataSteward`` named in the
model resolves to a declared team (by id, name, email or alias), emitting ``GOV006``
when an unrecognised owner is used. Repositories without ``org/teams.yaml`` are
unaffected.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from . import dsl, genschema

ORG_RELATIVE = Path("org") / "teams.yaml"


@dataclass
class Team:
    id: str
    name: str
    email: str = ""
    lead: str = ""
    domain: str = ""
    aliases: list[str] = field(default_factory=list)

    def tokens(self) -> set[str]:
        raw = [self.id, self.name, self.email, *self.aliases]
        return {item.strip().casefold() for item in raw if item and item.strip()}


@dataclass
class OrgCatalog:
    root: Path
    path: Path
    exists: bool = False
    teams: dict[str, Team] = field(default_factory=dict)
    schema_errors: list[tuple[str, str]] = field(default_factory=list)
    parse_error: str = ""

    def known_owners(self) -> frozenset[str]:
        tokens: set[str] = set()
        for team in self.teams.values():
            tokens.update(team.tokens())
        return frozenset(tokens)

    def matches(self, owner: str) -> bool:
        key = owner.strip().casefold()
        if not key:
            return False
        return key in self.known_owners()


def load(root: Path) -> OrgCatalog:
    """Load ``org/teams.yaml`` if present; return ``exists=False`` when absent."""
    path = root / ORG_RELATIVE
    catalog = OrgCatalog(root=root, path=path, exists=path.is_file())
    if not catalog.exists:
        return catalog

    try:
        data = dsl.load_yaml(path.read_text(encoding="utf-8-sig"))
    except (OSError, *dsl.YAML_ERRORS) as exc:
        catalog.parse_error = str(exc)
        return catalog

    if not isinstance(data, dict):
        catalog.parse_error = f"{ORG_RELATIVE.as_posix()} must be a YAML mapping"
        return catalog

    validator = Draft202012Validator(genschema.load_org_schema())
    for error in sorted(validator.iter_errors(data), key=lambda e: [str(p) for p in e.absolute_path]):
        locator = "/".join(str(p) for p in error.absolute_path) or "(root)"
        catalog.schema_errors.append((locator, error.message))

    for item in data.get("teams") or []:
        if not isinstance(item, dict) or not item.get("id") or not item.get("name"):
            continue
        team = Team(
            id=str(item["id"]),
            name=str(item["name"]),
            email=str(item.get("email") or ""),
            lead=str(item.get("lead") or ""),
            domain=str(item.get("domain") or ""),
            aliases=[str(a) for a in (item.get("aliases") or []) if str(a).strip()],
        )
        catalog.teams[team.id] = team

    return catalog
