"""Compile the YAML DSL into The Open Group ArchiMate Model Exchange File Format.

The exchange file is a build artifact, never edited by hand. It is validated against
the vendored Open Group XSDs on every build, so a model that cannot be opened by a
conforming tool fails the pipeline instead of reaching a reviewer.

Views declare *content* (which elements to show); geometry is computed here by a
deterministic layered grid. Authors and language models never hand-place
coordinates -- that keeps diffs meaningful and layout reproducible.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from lxml import etree

from . import dsl, oracle
from . import layout as layout_mod

NS = oracle.AOEF_NS
XSI = oracle.XSI_NS
NSMAP = {None: NS, "xsi": XSI}
SCHEMA_LOCATION = (
    "http://www.opengroup.org/xsd/archimate/3.0/ "
    "http://www.opengroup.org/xsd/archimate/3.1/archimate3_Diagram.xsd"
)

# Deterministic layout parameters, defined once in layout.py and re-exported here for
# the callers that read them from the compiler.
NODE_WIDTH = layout_mod.NODE_WIDTH
NODE_HEIGHT = layout_mod.NODE_HEIGHT
GAP_X = layout_mod.GAP_X
GAP_Y = layout_mod.GAP_Y
MARGIN = layout_mod.MARGIN
COLUMNS = layout_mod.COLUMNS


class CompileError(RuntimeError):
    pass


@dataclass
class CompileResult:
    path: Path
    xml: bytes
    elements: int
    relationships: int
    views: int
    schema_errors: list[str]

    @property
    def ok(self) -> bool:
        return not self.schema_errors


def _qn(tag: str) -> str:
    return f"{{{NS}}}{tag}"


def concept_id(slug: str) -> str:
    """DSL slugs become xsd:ID values; the prefix guarantees a valid NCName."""
    return f"id-{slug}"


def _property_definition_id(key: str) -> str:
    safe = "".join(ch if ch.isalnum() else "-" for ch in key).strip("-").lower()
    return f"propid-{safe or 'prop'}"


def _append_text(parent: etree._Element, tag: str, text: str) -> None:
    if not text:
        return
    node = etree.SubElement(parent, _qn(tag))
    node.text = text


def _append_properties(parent: etree._Element, properties: dict[str, str], definitions: dict[str, str]) -> None:
    if not properties:
        return
    container = etree.SubElement(parent, _qn("properties"))
    for key in sorted(properties):
        prop = etree.SubElement(container, _qn("property"))
        prop.set("propertyDefinitionRef", definitions[key])
        value = etree.SubElement(prop, _qn("value"))
        value.text = properties[key]


def _governance_properties(concept: dsl.Concept) -> dict[str, str]:
    """Surface governance and traceability metadata as model properties.

    They must survive into any ArchiMate tool, otherwise ownership and provenance
    exist only in the source YAML and are invisible to the people reviewing views.
    """
    props = dict(concept.properties)
    if concept.owner:
        props.setdefault("owner", concept.owner)
    if concept.last_reviewed:
        props.setdefault("lastReviewed", concept.last_reviewed)
    if concept.assumed:
        props.setdefault("assumed", "true")
        if concept.rationale:
            props.setdefault("assumptionRationale", concept.rationale)
    if concept.provenance:
        props.setdefault(
            "provenance",
            "; ".join(f"fact:{p.fact}" if p.fact else p.file for p in concept.provenance),
        )
    applies_to = getattr(concept, "applies_to", None)
    if applies_to:
        props.setdefault("appliesTo", ", ".join(applies_to))
    standards = getattr(concept, "standards", None)
    if standards:
        props.setdefault("standards", ", ".join(standards))
    return props


def exchange_type(element: dsl.Element) -> str:
    """The exchange format's type for an element: a Junction is AndJunction or OrJunction there."""
    if element.type == "Junction":
        return "OrJunction" if element.properties.get("junctionType") == "or" else "AndJunction"
    return element.type


def _append_node(parent: etree._Element, view_id: str, element_id: str, plan: layout_mod.Layout, node_ids: dict[str, str]) -> None:
    box = plan.boxes[element_id]
    node_identifier = concept_id(f"node-{view_id}-{element_id}")
    node_ids[element_id] = node_identifier
    visual = etree.SubElement(parent, _qn("node"))
    visual.set("identifier", node_identifier)
    visual.set(f"{{{XSI}}}type", "Element")
    visual.set("elementRef", concept_id(element_id))
    # Absolute coordinates for nested nodes too, as the exchange format and Archi use them.
    visual.set("x", str(box.x))
    visual.set("y", str(box.y))
    visual.set("w", str(box.w))
    visual.set("h", str(box.h))
    for child_id in sorted(box.children):
        _append_node(visual, view_id, child_id, plan, node_ids)


def build_tree(model: dsl.Model) -> etree._ElementTree:
    root = etree.Element(_qn("model"), nsmap=NSMAP)
    root.set(f"{{{XSI}}}schemaLocation", SCHEMA_LOCATION)
    root.set("identifier", "id-model")

    _append_text(root, "name", model.name)
    _append_text(root, "documentation", model.documentation)

    # Collect every property key up front: definitions are declared once per model, with
    # injective xs:ID values so keys like `foo_bar` and `foo-bar` never collide in XSD.
    definitions: dict[str, str] = {}
    used_prop_ids: set[str] = set()
    all_keys = sorted(
        {
            key
            for concept in list(model.elements.values()) + list(model.relationships.values())
            for key in _governance_properties(concept)
        }
    )
    for key in all_keys:
        base = _property_definition_id(key)
        candidate = base
        suffix = 2
        while candidate in used_prop_ids:
            candidate = f"{base}-{suffix}"
            suffix += 1
        used_prop_ids.add(candidate)
        definitions[key] = candidate

    element_ids = sorted(model.elements)
    if element_ids:
        container = etree.SubElement(root, _qn("elements"))
        for element_id in element_ids:
            element = model.elements[element_id]
            node = etree.SubElement(container, _qn("element"))
            node.set("identifier", concept_id(element.id))
            node.set(f"{{{XSI}}}type", exchange_type(element))
            _append_text(node, "name", element.name)
            _append_text(node, "documentation", element.documentation)
            _append_properties(node, _governance_properties(element), definitions)

    relationship_ids = sorted(model.relationships)
    if relationship_ids:
        container = etree.SubElement(root, _qn("relationships"))
        for relationship_id in relationship_ids:
            relationship = model.relationships[relationship_id]
            if relationship.source not in model.elements or relationship.target not in model.elements:
                raise CompileError(
                    f"relationship '{relationship.id}' has an unresolved endpoint; validate before compiling"
                )
            node = etree.SubElement(container, _qn("relationship"))
            node.set("identifier", concept_id(relationship.id))
            node.set("source", concept_id(relationship.source))
            node.set("target", concept_id(relationship.target))
            node.set(f"{{{XSI}}}type", relationship.type)
            if relationship.type == "Access" and relationship.access_type:
                node.set("accessType", relationship.access_type)
            if relationship.type == "Influence" and relationship.modifier:
                node.set("modifier", relationship.modifier)
            if relationship.type == "Association" and relationship.is_directed is not None:
                node.set("isDirected", "true" if relationship.is_directed else "false")
            _append_text(node, "name", relationship.name)
            _append_text(node, "documentation", relationship.documentation)
            _append_properties(node, _governance_properties(relationship), definitions)

    # Organizations mirror the ArchiMate layers so the model tree is navigable.
    by_layer: dict[str, list[str]] = {}
    for element_id in element_ids:
        by_layer.setdefault(oracle.layer_of(model.elements[element_id].type), []).append(element_id)
    if by_layer or relationship_ids:
        organizations = etree.SubElement(root, _qn("organizations"))
        for layer in oracle.LAYER_ORDER:
            members = by_layer.get(layer)
            if not members:
                continue
            item = etree.SubElement(organizations, _qn("item"))
            _append_text(item, "label", layer)
            for element_id in sorted(members):
                child = etree.SubElement(item, _qn("item"))
                child.set("identifierRef", concept_id(element_id))
        if relationship_ids:
            item = etree.SubElement(organizations, _qn("item"))
            _append_text(item, "label", "Relations")
            for relationship_id in relationship_ids:
                child = etree.SubElement(item, _qn("item"))
                child.set("identifierRef", concept_id(relationship_id))

    if definitions:
        container = etree.SubElement(root, _qn("propertyDefinitions"))
        for key in sorted(definitions):
            node = etree.SubElement(container, _qn("propertyDefinition"))
            node.set("identifier", definitions[key])
            node.set("type", "string")
            _append_text(node, "name", key)

    view_ids = sorted(model.views)
    if view_ids:
        views = etree.SubElement(root, _qn("views"))
        diagrams = etree.SubElement(views, _qn("diagrams"))
        for view_id in view_ids:
            view = model.views[view_id]
            included = [e for e in view.include if e in model.elements]
            node = etree.SubElement(diagrams, _qn("view"))
            node.set("identifier", concept_id(f"view-{view.id}"))
            node.set(f"{{{XSI}}}type", "Diagram")
            if view.viewpoint:
                node.set("viewpoint", view.viewpoint)
            _append_text(node, "name", view.name)
            _append_text(node, "documentation", view.documentation)

            plan = layout_mod.compute(model, view)
            node_ids: dict[str, str] = {}
            for element_id in sorted(e for e, box in plan.boxes.items() if box.parent is None):
                _append_node(node, view.id, element_id, plan, node_ids)

            shown = set(included)
            for relationship_id in relationship_ids:
                relationship = model.relationships[relationship_id]
                if relationship.source not in shown or relationship.target not in shown:
                    continue
                if relationship.id in plan.nested:
                    continue  # drawn as nesting: the part sits inside its whole
                connection = etree.SubElement(node, _qn("connection"))
                connection.set("identifier", concept_id(f"conn-{view.id}-{relationship.id}"))
                connection.set(f"{{{XSI}}}type", "Relationship")
                connection.set("relationshipRef", concept_id(relationship.id))
                connection.set("source", node_ids[relationship.source])
                connection.set("target", node_ids[relationship.target])
                for x, y in plan.route(relationship.source, relationship.target)[1:-1]:
                    bend = etree.SubElement(connection, _qn("bendpoint"))
                    bend.set("x", str(int(round(x))))
                    bend.set("y", str(int(round(y))))

    return etree.ElementTree(root)


def validate_against_xsd(xml: bytes) -> list[str]:
    schema = oracle.exchange_schema()
    parser = etree.XMLParser(resolve_entities=False, no_network=True)
    document = etree.fromstring(xml, parser=parser)
    if schema.validate(document):
        return []
    return [f"line {e.line}: {e.message}" for e in schema.error_log]


def compile_model(root: Path, zone: str = "approved", out: Path | None = None) -> CompileResult:
    # load_zone, not load: compiling 'staging' must mean the same overlay validate means.
    model, _documents, _config = dsl.load_zone(root, zone)
    tree = build_tree(model)
    xml = etree.tostring(tree, xml_declaration=True, encoding="UTF-8", pretty_print=True)
    target = out or (root / "build" / "model.xml")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(xml)
    return CompileResult(
        path=target,
        xml=xml,
        elements=len(model.elements),
        relationships=len(model.relationships),
        views=len(model.views),
        schema_errors=validate_against_xsd(xml),
    )
