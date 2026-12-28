"""Import an Open Group ArchiMate Model Exchange file into ``model/staging/``.

The adoption path for a repository that does not start empty. Real organisations have
an architecture already -- in Archi, in a commercial tool, in whatever exported the
XML -- and a discipline nobody can migrate *into* is a discipline nobody adopts. So
this is ``aoef.py`` run backwards, with the repository's own rules applied to what
comes in:

* **Everything lands in staging.** An import is a proposal like any other; promotion
  is still the only write path into ``approved/`` and still runs the gate.
* **Nothing imported is evidence.** The old tool's content arrives as *claims*: every
  concept without governance metadata to say otherwise is marked ``assumed: true``
  with an import rationale, so ``PROV006`` lists it and the fact-register work starts
  from an honest zero. A ``provenance`` property from a previous export is kept as
  information, never trusted as verification.
* **Coordinates are discarded; what is content-shaped is kept.** Layout is computed
  deterministically at render time, so the import drops the pixels and keeps a view's
  content: which elements it shows, its reading order (as ``layout.order``), and -- because
  nesting is derived from Composition and Aggregation -- every nesting the model backs with
  one. A nesting the source drew with no such relationship is named in the report.
* **What cannot be imported is named.** Unsupported types, skipped relationships and
  every identifier that had to be renamed are in the report -- a migration summary
  that quietly drops content is how models lose limbs.

The import itself never judges the model: a relationship the ArchiMate 3.2 matrix
forbids is imported as-is and left for ``validate`` to report, because "your previous
tool allowed this" is exactly the finding a migration should surface, in the gate
where every other finding lives.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from lxml import etree

from . import aoef, genschema, oracle

# Property keys `aoef.py` writes for governance metadata; lifted back into DSL fields
# on import (and removed from the property map, so nothing exists twice).
LIFTED_SCALARS = {"owner": "owner", "lastReviewed": "lastReviewed"}
LIFTED_LISTS = {"appliesTo": "appliesTo", "standards": "standards"}

# The exchange format models a junction as a typed element; the 3.2 matrix (and this
# DSL) knows the one concept `Junction`. Mapped, not dropped: junctions sit on
# relationship chains, and removing one silently severs the chain. The kind survives as
# the closed property `junctionType`, which the compiler turns back into the exchange type
# -- before 0.22.0 an imported OrJunction came back out as an AndJunction.
TYPE_ALIASES = {"AndJunction": "Junction", "OrJunction": "Junction"}
JUNCTION_KINDS = {"AndJunction": "and", "OrJunction": "or"}

SLUG_CHARS = set("abcdefghijklmnopqrstuvwxyz0123456789._-")
SLUG_MAX = genschema.SLUG_MAX_LENGTH  # read from the schema, so the two cannot drift


class ImportRefusal(RuntimeError):
    pass


@dataclass
class ImportReport:
    source: str
    targets: list[str]
    ids: str
    sha256: str
    elements: int = 0
    relationships: int = 0
    views: int = 0
    renamed: list[dict[str, str]] = field(default_factory=list)
    skipped: list[dict[str, str]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    xsd_errors: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "sourceSha256": self.sha256,
            "targets": self.targets,
            "ids": self.ids,
            "counts": {
                "elements": self.elements,
                "relationships": self.relationships,
                "views": self.views,
            },
            "renamed": self.renamed,
            "skipped": self.skipped,
            "notes": self.notes,
            "xsdErrors": self.xsd_errors,
        }


def _slugify(text: str) -> str:
    lowered = text.lower()
    replaced = "".join(ch if ch in SLUG_CHARS else "-" for ch in lowered)
    collapsed = re.sub(r"-{2,}", "-", replaced)
    trimmed = collapsed.strip("-._")
    return trimmed[:SLUG_MAX].rstrip("-._")


def _strip_export_prefix(identifier: str, *, view: bool = False) -> str:
    """``aoef.concept_id`` prefixes every slug with ``id-`` (and views additionally
    with ``view-``) to make a valid NCName; peel ``id-view-`` only on views so an
    element slug starting with ``view-`` survives a round-trip intact."""
    prefixes = ("id-view-", "id-") if view else ("id-",)
    for prefix in prefixes:
        if identifier.startswith(prefix) and len(identifier) > len(prefix):
            return identifier[len(prefix) :]
    return identifier


@dataclass
class _IdAllocator:
    mode: str  # "names" | "identifiers"
    report: ImportReport
    used: set[str] = field(default_factory=set)

    def allocate(self, identifier: str, name: str, *, view: bool = False) -> str:
        from_identifier = _slugify(_strip_export_prefix(identifier, view=view))
        from_name = _slugify(name)
        candidates = (
            [from_name, from_identifier] if self.mode == "names" else [from_identifier, from_name]
        )
        base = next((c for c in candidates if c), "imported")
        slug = base
        suffix = 2
        while slug in self.used:
            # The suffix makes room for itself: appended to an 80-character base it produced
            # an id the schema rejects -- found by running import over other people's models
            # (tools/corpus_run.py), where long derived relationship names collide often.
            tail = f"-{suffix}"
            slug = f"{base[: SLUG_MAX - len(tail)].rstrip('-._')}{tail}"
            suffix += 1
        self.used.add(slug)
        if slug != identifier:
            self.report.renamed.append({"from": identifier, "to": slug})
        return slug


def _text_of(node: etree._Element, tag: str) -> str:
    child = node.find(f"{{*}}{tag}")
    return (child.text or "").strip() if child is not None else ""


def _properties_of(node: etree._Element, definitions: dict[str, str]) -> dict[str, str]:
    out: dict[str, str] = {}
    container = node.find("{*}properties")
    if container is None:
        return out
    for prop in container.findall("{*}property"):
        key = definitions.get(prop.get("propertyDefinitionRef", ""), "")
        value = _text_of(prop, "value")
        if key:
            out[key] = value
    return out


def _lift_governance(item: dict[str, Any], properties: dict[str, str], source_name: str) -> None:
    """Move exported governance metadata back into DSL fields; mark the rest assumed.

    The `provenance` property, if present, is *kept as a property*: it says what the
    previous tool claimed, and this repository has verified none of it. Verification
    is the fact register's job, quote by quote, after import.
    """
    for prop_key, field_name in LIFTED_SCALARS.items():
        value = properties.pop(prop_key, "")
        if value:
            item[field_name] = value
    for prop_key, field_name in LIFTED_LISTS.items():
        value = properties.pop(prop_key, "")
        if value:
            item[field_name] = [part for part in (p.strip() for p in value.split(",")) if part]
    assumed = properties.pop("assumed", "") == "true"
    rationale = properties.pop("assumptionRationale", "")
    item["assumed"] = True
    item["rationale"] = (
        rationale
        if assumed and rationale
        else f"Imported from {source_name}; not yet evidenced in this repository."
    )
    if properties:
        item["properties"] = dict(sorted(properties.items()))


def read_exchange(xml: bytes, ids: str, report: ImportReport) -> dict[str, Any]:
    """Exchange XML -> the DSL document, best-effort with every omission reported."""
    parser = etree.XMLParser(resolve_entities=False, no_network=True)
    try:
        root = etree.fromstring(xml, parser=parser)
    except etree.XMLSyntaxError as exc:
        raise ImportRefusal(f"not parseable as XML: {exc}") from exc
    if etree.QName(root).localname != "model":
        raise ImportRefusal(f"root element is <{etree.QName(root).localname}>, expected <model>")
    # AD-11: a later language version is refused by name, not read best-effort. ArchiMate 4
    # removes and merges concepts this oracle knows; reading its file against the 3.2 matrix
    # would import some elements, skip others and judge every relationship by the wrong
    # table -- a plausible migration that is quietly wrong, which is worse than a refusal.
    namespace = etree.QName(root).namespace or ""
    version = re.search(r"/xsd/archimate/(\d+)", namespace)
    if version and int(version.group(1)) >= 4:
        raise ImportRefusal(
            f"the file declares the ArchiMate {version.group(1)} exchange namespace ({namespace}); this "
            f"tooling's oracle is ArchiMate {oracle.matrix_version()}, and a later language version is "
            "refused rather than misread (AD-11, docs/BLUEPRINT.md). Export the model as ArchiMate 3.x."
        )

    xsi_type = f"{{{oracle.XSI_NS}}}type"
    known_types = oracle.element_types()

    definitions: dict[str, str] = {}
    for definition in root.findall("{*}propertyDefinitions/{*}propertyDefinition"):
        definitions[definition.get("identifier", "")] = _text_of(definition, "name")

    allocator = _IdAllocator(mode=ids, report=report)
    source_name = report.source
    elements: list[dict[str, Any]] = []
    id_map: dict[str, str] = {}  # XML identifier -> DSL slug
    for node in root.findall("{*}elements/{*}element"):
        identifier = node.get("identifier", "")
        declared = node.get(xsi_type, "")
        mapped = TYPE_ALIASES.get(declared, declared)
        if mapped != declared:
            report.notes.append(f"element '{identifier}': type {declared} imported as {mapped}")
        if mapped not in known_types:
            report.skipped.append(
                {
                    "kind": "element",
                    "identifier": identifier,
                    "reason": f"'{declared}' is not an ArchiMate {oracle.matrix_version()} concept",
                }
            )
            continue
        name = _text_of(node, "name")
        slug = allocator.allocate(identifier, name)
        id_map[identifier] = slug
        item: dict[str, Any] = {"id": slug, "type": mapped, "name": name or slug}
        if not name:
            report.notes.append(f"element '{identifier}': unnamed in the export, named '{slug}'")
        documentation = _text_of(node, "documentation")
        if documentation:
            item["documentation"] = documentation
        properties = _properties_of(node, definitions)
        if declared in JUNCTION_KINDS:
            properties["junctionType"] = JUNCTION_KINDS[declared]
        _lift_governance(item, properties, source_name)
        elements.append(item)

    relationships: list[dict[str, Any]] = []
    for node in root.findall("{*}relationships/{*}relationship"):
        identifier = node.get("identifier", "")
        rel_type = node.get(xsi_type, "")
        source_ref = node.get("source", "")
        target_ref = node.get("target", "")
        if source_ref not in id_map or target_ref not in id_map:
            report.skipped.append(
                {
                    "kind": "relationship",
                    "identifier": identifier,
                    "reason": "an endpoint was not imported",
                }
            )
            continue
        name = _text_of(node, "name")
        fallback = f"{id_map[source_ref]}-{rel_type.lower()}-{id_map[target_ref]}"
        slug = allocator.allocate(identifier, name or (fallback if ids == "names" else ""))
        item = {
            "id": slug,
            "type": rel_type,
            "source": id_map[source_ref],
            "target": id_map[target_ref],
        }
        if rel_type == "Access" and node.get("accessType"):
            item["accessType"] = node.get("accessType")
        if rel_type == "Influence" and node.get("modifier"):
            item["modifier"] = node.get("modifier")
        if rel_type == "Association" and node.get("isDirected") is not None:
            raw_dir = node.get("isDirected", "").strip().lower()
            if raw_dir in ("true", "1"):
                item["isDirected"] = True
            elif raw_dir in ("false", "0"):
                item["isDirected"] = False
        if name:
            item["name"] = name
        documentation = _text_of(node, "documentation")
        if documentation:
            item["documentation"] = documentation
        _lift_governance(item, _properties_of(node, definitions), source_name)
        relationships.append(item)

    views: list[dict[str, Any]] = []
    dropped_geometry = False
    containment = {
        (r["source"], r["target"]) for r in relationships if r["type"] in ("Composition", "Aggregation")
    }
    for node in root.findall("{*}views/{*}diagrams/{*}view"):
        identifier = node.get("identifier", "")
        name = _text_of(node, "name")
        slug = allocator.allocate(identifier, name, view=True)
        include: list[str] = []
        positioned: list[tuple[float, float, str]] = []
        for visual in node.iter("{*}node"):
            ref = visual.get("elementRef", "")
            mapped_ref = id_map.get(ref)
            if mapped_ref and mapped_ref not in include:
                include.append(mapped_ref)
            if visual.get("x") is not None:
                dropped_geometry = True
                try:
                    if mapped_ref:
                        positioned.append((float(visual.get("y", "0")), float(visual.get("x", "0")), mapped_ref))
                except ValueError:
                    pass  # an unreadable coordinate orders nothing; the element is still included
            container = visual.getparent()
            outer = id_map.get(container.get("elementRef", "")) if etree.QName(container).localname == "node" else None
            if outer and mapped_ref and (outer, mapped_ref) not in containment:
                report.notes.append(
                    f"view '{slug}': '{mapped_ref}' is drawn inside '{outer}' with no composition or "
                    "aggregation between them -- nesting is derived from those relationships here, so "
                    "it is not kept"
                )
        item = {"id": slug, "name": name or slug}
        viewpoint = node.get("viewpoint", "")
        if viewpoint:
            item["viewpoint"] = viewpoint
        documentation = _text_of(node, "documentation")
        if documentation:
            item["documentation"] = documentation
        if include:
            item["include"] = include
        order = list(dict.fromkeys(ref for _y, _x, ref in sorted(positioned)))
        if len(order) > 1:
            # The diagram's reading order is content: top to bottom, left to right.
            item["layout"] = {"order": order}
        views.append(item)
    if dropped_geometry:
        report.notes.append(
            "diagram coordinates discarded: layout is computed deterministically at render time; "
            "each view's reading order is kept as its layout order"
        )

    # Lifted `appliesTo` values are the *exporting* repository's slugs; the elements
    # they bind were just renamed. Remap them through the identifier map (an exported
    # slug appears as the identifier `id-<slug>`), and leave anything unmapped as-is
    # for MOT001 to report -- rewriting a reference to nothing would hide a dangle.
    stripped_map = {_strip_export_prefix(xml_id): slug for xml_id, slug in id_map.items()}
    for item in elements:
        if "appliesTo" in item:
            item["appliesTo"] = [stripped_map.get(ref, ref) for ref in item["appliesTo"]]

    report.elements = len(elements)
    report.relationships = len(relationships)
    report.views = len(views)
    document: dict[str, Any] = {}
    if elements:
        document["elements"] = elements
    if relationships:
        document["relationships"] = relationships
    if views:
        document["views"] = views
    return document


def _header(report: ImportReport, part: str) -> str:
    return (
        f"# {part}, imported from {report.source} (sha256 {report.sha256[:16]}) by\n"
        "# `python -m easkills import`. This file is a *proposal* in staging: every\n"
        "# concept without verified evidence is marked `assumed`, diagram coordinates were\n"
        "# discarded (layout is computed at render time; reading order is kept as a layout\n"
        "# hint), and promotion still runs the gate. Identifier changes are in the report.\n"
        "#\n"
        "# Split the way this repository authors models: elements by ArchiMate layer,\n"
        "# relationships together. That is what makes a slice promotable on its own --\n"
        "# an element file has no outbound references, while relationships cross layers\n"
        "# and are promoted once both endpoints are approved.\n"
    )


class _Dumper(yaml.SafeDumper):
    """Indent sequences under their key, the way every hand-authored file here does.

    PyYAML's default puts ``- id:`` in column 0, which makes an imported file look
    foreign next to the rest of the model and turns the first hand edit into a noisy
    diff. Reviewable diffs are the reason this DSL is fragmented YAML at all.
    """

    def increase_indent(self, flow: bool = False, indentless: bool = False):  # noqa: D102
        return super().increase_indent(flow, False)


def _partition(document: dict[str, Any]) -> list[tuple[str, str, dict[str, Any]]]:
    """Split one imported document into the files this repository would have written.

    ``(filename, human role, content)``, elements by ArchiMate layer and relationships
    together. This is not cosmetic: **it is what makes a slice promotable on its own.**
    An element file has no outbound references, so a layer can be promoted as soon as
    its owners vouch for it; relationships cross layers, so a split that filed them
    with their source's layer produces slices that can never promote independently --
    every one of them dangles into a layer still sitting in staging.
    """
    by_layer: dict[str, list[dict[str, Any]]] = {}
    for element in document.get("elements") or []:
        by_layer.setdefault(oracle.layer_of(str(element.get("type", ""))).lower() or "other", []).append(element)

    parts: list[tuple[str, str, dict[str, Any]]] = []
    for layer in sorted(by_layer):
        parts.append((f"{layer}.yaml", f"{layer.capitalize()}-layer elements", {"elements": by_layer[layer]}))
    if document.get("relationships"):
        parts.append(
            (
                "relations.yaml",
                "Relationships (promote after both endpoints are approved)",
                {"relationships": document["relationships"]},
            )
        )
    if document.get("views"):
        parts.append(("views.yaml", "Views", {"views": document["views"]}))
    return parts


def import_exchange(
    root: Path, source: Path, out: Path | None = None, ids: str = "names"
) -> ImportReport:
    if not source.is_file():
        raise ImportRefusal(f"{source} does not exist")
    xml = source.read_bytes()
    staging = root / "model" / "staging"
    report = ImportReport(
        source=source.name,
        targets=[],
        ids=ids,
        sha256=hashlib.sha256(xml).hexdigest(),
    )
    # Advisory, not a refusal: the point of importing is meeting the previous tool
    # where it is, and its export quirks are findings for the report, not blockers.
    try:
        report.xsd_errors = aoef.validate_against_xsd(xml)
    except etree.XMLSyntaxError:
        pass  # unparseable XML is refused below, with the parser's own message

    document = read_exchange(xml, ids, report)
    if not document:
        raise ImportRefusal(f"{source.name} contains no importable content")

    if out is not None:
        # An explicit --out means one file, deliberately: the caller has asked for it.
        parts = [(out.name, "Imported model", document)]
        directory = out.parent
    else:
        parts = _partition(document)
        directory = staging

    approved = root / "model" / "approved"
    for name, _role, _content in parts:
        if (directory / name).exists():
            raise ImportRefusal(
                f"{directory / name} already exists -- an import never overwrites; move the "
                "file aside first"
            )
        if out is None and (approved / name).exists():
            raise ImportRefusal(
                f"{approved / name} already exists in model/approved/ -- writing {directory / name} "
                "would shadow and replace the approved layer on promotion. Pass --out "
                "model/staging/<unique-name>.yaml to stage the import beside approved content."
            )

    directory.mkdir(parents=True, exist_ok=True)
    for name, role, content in parts:
        body = yaml.dump(
            content,
            Dumper=_Dumper,
            sort_keys=False,
            allow_unicode=True,
            default_flow_style=False,
            width=98,
        )
        (directory / name).write_text(
            _header(report, role) + "\n" + body, encoding="utf-8", newline="\n"
        )
        report.targets.append(str(directory / name))
    return report
