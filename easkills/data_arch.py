"""Data architecture tooling (Phase 10A): CRUD matrix and data-contract intake.

Two deterministic capabilities over the existing model and source discipline:

* **CRUD matrix** (`crud-matrix`) — derives the *Accessor x DataObject* matrix from
  ArchiMate 3.2 `Access` relationships and their `accessType` (`Read`, `Write`,
  `ReadWrite`, `Access`, plus optional `properties.crud` for fine-grained `C/R/U/D`),
  naming each DataObject's declared `systemOfRecord`, `split-brain-master-data`
  (multiple writing ApplicationComponents without a declared `systemOfRecord`), and
  `unwritten-data-object` (typed accesses with no writer).
* **Data-contract intake** (`intake-datacontract`) — converts an ODCS / Data Contract
  Specification YAML/JSON, dbt `schema.yml`, JSON Schema, or SQL DDL file into a
  citable markdown source document recording the original bytes' SHA-256. Nothing is
  interpreted into model elements; `ea-intake` and `ea-data` stay the judgement step.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import dsl, ui


class DataContractError(RuntimeError):
    pass


# ---------------------------------------------------------------------- CRUD matrix

_WRITE_ACCESS = frozenset({"Write", "ReadWrite"})
_CODE_MAP = {
    "Read": "R",
    "Write": "W",
    "ReadWrite": "RW",
    "Access": "A",
    "": "A",
}


def _access_code(rel: dsl.Relationship) -> str:
    explicit_crud = rel.properties.get("crud", "").strip().upper()
    if explicit_crud and set(explicit_crud) <= set("CRUD"):
        return "".join(ch for ch in "CRUD" if ch in explicit_crud)
    return _CODE_MAP.get(rel.access_type, "A")


def _is_writer(rel: dsl.Relationship) -> bool:
    explicit_crud = rel.properties.get("crud", "").strip().upper()
    if explicit_crud and set(explicit_crud) <= set("CRUD"):
        return bool(set(explicit_crud) & {"C", "U", "D"})
    return rel.access_type in _WRITE_ACCESS


def _merge_codes(codes: list[str]) -> str:
    tokens: set[str] = set()
    for code in codes:
        if code == "RW":
            tokens.update({"R", "W"})
        else:
            tokens.update(code)
    if tokens <= set("CRUD"):
        return "".join(ch for ch in "CRUD" if ch in tokens)
    if "R" in tokens and "W" in tokens:
        return "RW"
    for ch in ("C", "R", "U", "D", "W", "A"):
        if ch in tokens:
            ordered = [c for c in ("C", "R", "U", "D", "W", "A") if c in tokens]
            if ordered == ["R", "W"]:
                return "RW"
            return "".join(ordered)
    return "A"


@dataclass
class DataObjectSummary:
    id: str
    name: str
    owner: str
    data_steward: str
    classification: str
    system_of_record: str
    writers: list[str] = field(default_factory=list)
    readers: list[str] = field(default_factory=list)
    unspecified: list[str] = field(default_factory=list)
    split_brain: bool = False
    unwritten: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "owner": self.owner,
            "dataSteward": self.data_steward,
            "dataClassification": self.classification,
            "systemOfRecord": self.system_of_record,
            "writers": list(self.writers),
            "readers": list(self.readers),
            "unspecified": list(self.unspecified),
            "splitBrain": self.split_brain,
            "unwritten": self.unwritten,
        }


@dataclass
class CrudMatrix:
    root: Path
    zone: str
    data_objects: list[DataObjectSummary] = field(default_factory=list)
    accessors: list[dict[str, str]] = field(default_factory=list)
    cells: dict[str, dict[str, str]] = field(default_factory=dict)  # accessor_id -> {data_id -> code}

    @property
    def split_brain(self) -> list[DataObjectSummary]:
        return [d for d in self.data_objects if d.split_brain]

    @property
    def unwritten(self) -> list[DataObjectSummary]:
        return [d for d in self.data_objects if d.unwritten]

    def as_dict(self) -> dict[str, Any]:
        return {
            "root": str(self.root),
            "zone": self.zone,
            "counts": {
                "dataObjects": len(self.data_objects),
                "accessors": len(self.accessors),
                "splitBrain": len(self.split_brain),
                "unwritten": len(self.unwritten),
            },
            "dataObjects": [d.as_dict() for d in self.data_objects],
            "accessors": list(self.accessors),
            "matrix": {
                accessor_id: dict(sorted(cols.items()))
                for accessor_id, cols in sorted(self.cells.items())
            },
        }


def crud_matrix(root: Path, zone: str = "approved") -> CrudMatrix:
    """Derive the Accessor x DataObject CRUD matrix from ArchiMate `Access` edges."""
    if zone not in dsl.ZONES:
        raise ValueError(f"unknown zone '{zone}'; expected one of {', '.join(dsl.ZONES)}")
    model, _docs, _config = dsl.load_zone(root, zone)

    data_elements = sorted(
        (e for e in model.elements.values() if e.type == "DataObject"),
        key=lambda e: e.id,
    )
    data_ids = {e.id for e in data_elements}
    # Collect Access relationships targeting any DataObject.
    rels_by_data: dict[str, list[dsl.Relationship]] = {d_id: [] for d_id in data_ids}
    pair_codes: dict[tuple[str, str], list[str]] = {}
    accessor_ids: set[str] = set()

    for rel in sorted(model.relationships.values(), key=lambda r: r.id):
        if rel.type != "Access":
            continue
        if rel.target not in data_ids or rel.source not in model.elements:
            continue
        rels_by_data[rel.target].append(rel)
        accessor_ids.add(rel.source)
        pair_codes.setdefault((rel.source, rel.target), []).append(_access_code(rel))

    summaries: list[DataObjectSummary] = []
    for data_el in data_elements:
        rels = rels_by_data[data_el.id]
        writers = sorted({r.source for r in rels if _is_writer(r)})
        app_writers = sorted(
            {
                r.source
                for r in rels
                if _is_writer(r) and model.elements[r.source].type == "ApplicationComponent"
            }
        )
        readers = sorted(
            {
                r.source
                for r in rels
                if r.access_type in {"Read", "ReadWrite"} or "R" in _access_code(r)
            }
        )
        unspecified = sorted(
            {
                r.source
                for r in rels
                if not r.access_type and not r.properties.get("crud", "").strip()
            }
        )
        sor = data_el.properties.get("systemOfRecord", "").strip()
        has_typed_access = any(
            r.access_type in {"Read", "Write", "ReadWrite"} or r.properties.get("crud", "").strip()
            for r in rels
        )
        summaries.append(
            DataObjectSummary(
                id=data_el.id,
                name=data_el.name,
                owner=data_el.owner,
                data_steward=data_el.properties.get("dataSteward", "").strip(),
                classification=data_el.properties.get("dataClassification", "").strip(),
                system_of_record=sor,
                writers=writers,
                readers=readers,
                unspecified=unspecified,
                split_brain=(len(app_writers) >= 2 and not sor),
                unwritten=(has_typed_access and not writers),
            )
        )

    accessors = [
        {
            "id": el.id,
            "name": el.name,
            "type": el.type,
            "owner": el.owner,
        }
        for el in (model.elements[aid] for aid in sorted(accessor_ids))
    ]
    cells: dict[str, dict[str, str]] = {}
    for (src, tgt), codes in sorted(pair_codes.items()):
        cells.setdefault(src, {})[tgt] = _merge_codes(codes)

    return CrudMatrix(
        root=root,
        zone=zone,
        data_objects=summaries,
        accessors=accessors,
        cells=cells,
    )


def crud_matrix_table(matrix: CrudMatrix) -> tuple[list[str], list[list[str]]]:
    """(headers, rows) for CSV/Markdown table export."""
    data_headers = [f"{d.name} ({d.id})" for d in matrix.data_objects]
    headers = ["Accessor", "Type", "Owner", *data_headers]
    rows: list[list[str]] = []
    for accessor in matrix.accessors:
        row_cells = matrix.cells.get(accessor["id"], {})
        rows.append(
            [
                f"{accessor['name']} ({accessor['id']})",
                accessor["type"],
                accessor["owner"],
                *[row_cells.get(d.id, "") for d in matrix.data_objects],
            ]
        )
    if matrix.data_objects:
        rows.append(
            [
                "System of Record",
                "—",
                "—",
                *[d.system_of_record or "not recorded" for d in matrix.data_objects],
            ]
        )
    return headers, rows


def render_crud_matrix(matrix: CrudMatrix) -> str:
    lines = [
        ui.bold(f"Data CRUD matrix -- zone '{matrix.zone}' at {matrix.root}"),
        ui.dim(
            f"{len(matrix.data_objects)} DataObject(s), {len(matrix.accessors)} accessor(s); "
            f"{len(matrix.split_brain)} split-brain, {len(matrix.unwritten)} unwritten"
        ),
        "",
    ]
    if not matrix.data_objects:
        lines.append(ui.dim("No DataObject elements in this zone."))
        return "\n".join(lines)
    for item in matrix.data_objects:
        flags: list[str] = []
        if item.split_brain:
            flags.append(ui.yellow("split-brain-master-data"))
        if item.unwritten:
            flags.append(ui.yellow("unwritten-data-object"))
        flag_str = f"  [{', '.join(flags)}]" if flags else ""
        sor = item.system_of_record or "not recorded"
        lines.append(f"{ui.bold(item.name)} ({ui.cyan(item.id)}){flag_str}")
        lines.append(
            ui.dim(
                f"  systemOfRecord: {sor} · classification: {item.classification or '—'} · "
                f"steward: {item.data_steward or item.owner or '—'}"
            )
        )
        access_parts = []
        for accessor in matrix.accessors:
            code = matrix.cells.get(accessor["id"], {}).get(item.id)
            if code:
                access_parts.append(f"{accessor['id']}:{code}")
        lines.append("  access: " + (", ".join(access_parts) if access_parts else "none"))
    return "\n".join(lines)


# --------------------------------------------------------------- Data contract intake


@dataclass
class DataContractReport:
    source: str
    target: str
    sha256: str
    kind: str  # odcs | dbt | json-schema | sql-ddl
    datasets: int = 0
    fields: int = 0
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "sourceSha256": self.sha256,
            "target": self.target,
            "kind": self.kind,
            "datasets": self.datasets,
            "fields": self.fields,
            "notes": list(self.notes),
        }


def _md_cell(value: Any) -> str:
    text = "" if value is None else str(value)
    return text.replace("|", "\\|").replace("\r\n", " ").replace("\n", " ").replace("\r", " ").strip()


_CREATE_TABLE_RE = re.compile(
    r"CREATE\s+(?:OR\s+REPLACE\s+)?(?:(?:GLOBAL|LOCAL)\s+)?(?:TEMP(?:ORARY)?\s+)?TABLE\s+"
    r"(?:IF\s+NOT\s+EXISTS\s+)?([`\"\[\]\w.]+)\s*\(",
    re.IGNORECASE,
)


def _split_sql_columns(body: str) -> list[str]:
    parts: list[str] = []
    depth = 0
    in_single = False
    in_double = False
    buf: list[str] = []
    for ch in body:
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif not in_single and not in_double:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth = max(0, depth - 1)
            elif ch == "," and depth == 0:
                piece = "".join(buf).strip()
                if piece:
                    parts.append(piece)
                buf = []
                continue
        buf.append(ch)
    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return parts


def _parse_sql_ddl(text: str) -> list[dict[str, Any]]:
    # Strip -- line comments and /* ... */ block comments deterministically.
    cleaned = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
    cleaned = re.sub(r"--[^\n]*", "", cleaned)
    datasets: list[dict[str, Any]] = []
    for match in _CREATE_TABLE_RE.finditer(cleaned):
        raw_name = match.group(1).strip('`"[]')
        pos = match.end()
        depth = 1
        in_single = False
        in_double = False
        end = pos
        while end < len(cleaned) and depth > 0:
            ch = cleaned[end]
            if ch == "'" and not in_double:
                in_single = not in_single
            elif ch == '"' and not in_single:
                in_double = not in_double
            elif not in_single and not in_double:
                if ch == "(":
                    depth += 1
                elif ch == ")":
                    depth -= 1
            end += 1
        if depth != 0:
            continue
        body = cleaned[pos : end - 1]
        cols: list[dict[str, str]] = []
        for entry in _split_sql_columns(body):
            upper = entry.lstrip().upper()
            if upper.startswith(("PRIMARY KEY", "FOREIGN KEY", "UNIQUE", "CHECK", "CONSTRAINT", "INDEX", "KEY ")):
                continue
            tokens = entry.strip().split()
            if len(tokens) < 2:
                continue
            col_name = tokens[0].strip('`"[]')
            col_type = tokens[1]
            rest = " ".join(tokens[2:])
            constraints: list[str] = []
            if re.search(r"\bPRIMARY\s+KEY\b", rest, re.IGNORECASE):
                constraints.append("PRIMARY KEY")
            if re.search(r"\bNOT\s+NULL\b", rest, re.IGNORECASE):
                constraints.append("NOT NULL")
            ref_match = re.search(r"\bREFERENCES\s+([`\"\[\]\w.]+)", rest, re.IGNORECASE)
            if ref_match:
                constraints.append(f"REFERENCES {ref_match.group(1).strip('`\"[]')}")
            cols.append(
                {
                    "name": col_name,
                    "type": col_type,
                    "constraints": ", ".join(constraints),
                    "description": "",
                }
            )
        datasets.append({"name": raw_name, "description": "", "fields": cols, "meta": {}})
    return datasets


def _parse_structured_contract(path: Path, raw_text: str) -> tuple[str, list[dict[str, Any]], dict[str, str]]:
    if path.suffix.lower() == ".sql":
        datasets = _parse_sql_ddl(raw_text)
        if not datasets:
            raise DataContractError(f"{path.name}: no CREATE TABLE definitions found")
        return "sql-ddl", datasets, {}

    try:
        if path.suffix.lower() == ".json":
            data = json.loads(raw_text)
        else:
            data = dsl.load_yaml(raw_text)
    except Exception as exc:
        raise DataContractError(f"{path.name}: cannot parse data contract: {exc}") from exc

    if not isinstance(data, dict):
        raise DataContractError(f"{path.name}: top level must be a mapping/object")

    meta: dict[str, str] = {}
    datasets: list[dict[str, Any]] = []

    # 1. ODCS / Data Contract Specification
    if any(k in data for k in ("dataContractSpecification", "apiVersion", "dataset", "schema")) and not "$schema" in data:
        kind = "odcs"
        for k in ("id", "name", "version", "apiVersion", "dataContractSpecification", "domain", "status", "owner"):
            if data.get(k):
                meta[k] = str(data[k])
        if isinstance(data.get("info"), dict):
            for k in ("title", "version", "owner", "description"):
                if data["info"].get(k):
                    meta[f"info.{k}"] = str(data["info"][k])
        # ODCS v3 uses `schema: [...]`; ODCS v2 uses `dataset: [...]`; DataContract CLI uses `models: {...}`.
        raw_schema = data.get("schema") or data.get("dataset")
        if isinstance(raw_schema, list):
            for entry in raw_schema:
                if not isinstance(entry, dict):
                    continue
                ds_name = str(entry.get("name") or entry.get("table") or entry.get("physicalName") or "unnamed")
                fields_out: list[dict[str, str]] = []
                props = entry.get("properties") or entry.get("columns") or []
                if isinstance(props, list):
                    for col in props:
                        if not isinstance(col, dict):
                            continue
                        flags = []
                        if col.get("primaryKey"):
                            flags.append("PK")
                        if col.get("required"):
                            flags.append("required")
                        if col.get("classification"):
                            flags.append(f"classification:{col['classification']}")
                        fields_out.append(
                            {
                                "name": str(col.get("name") or col.get("column") or ""),
                                "type": str(col.get("logicalType") or col.get("physicalType") or col.get("type") or ""),
                                "constraints": ", ".join(flags),
                                "description": str(col.get("description") or ""),
                            }
                        )
                datasets.append(
                    {
                        "name": ds_name,
                        "description": str(entry.get("description") or ""),
                        "fields": fields_out,
                        "meta": {k: str(entry[k]) for k in ("physicalType", "dataGranularityDescription") if entry.get(k)},
                    }
                )
        elif isinstance(data.get("models"), dict):
            for ds_name, entry in sorted(data["models"].items()):
                if not isinstance(entry, dict):
                    continue
                fields_out = []
                raw_fields = entry.get("fields") or {}
                if isinstance(raw_fields, dict):
                    for col_name, col in sorted(raw_fields.items()):
                        col = col if isinstance(col, dict) else {}
                        flags = []
                        if col.get("primary"):
                            flags.append("PK")
                        if col.get("required"):
                            flags.append("required")
                        if col.get("pii"):
                            flags.append("PII")
                        if col.get("classification"):
                            flags.append(f"classification:{col['classification']}")
                        fields_out.append(
                            {
                                "name": str(col_name),
                                "type": str(col.get("type") or ""),
                                "constraints": ", ".join(flags),
                                "description": str(col.get("description") or ""),
                            }
                        )
                datasets.append(
                    {
                        "name": str(ds_name),
                        "description": str(entry.get("description") or ""),
                        "fields": fields_out,
                        "meta": {},
                    }
                )
        if datasets:
            return kind, datasets, meta

    # 2. dbt schema.yml (`models: [...]` or `sources: [...]`)
    if isinstance(data.get("models"), list) or isinstance(data.get("sources"), list):
        kind = "dbt"
        if data.get("version"):
            meta["dbtSchemaVersion"] = str(data["version"])
        for model_entry in data.get("models") or []:
            if not isinstance(model_entry, dict) or not model_entry.get("name"):
                continue
            fields_out = []
            for col in model_entry.get("columns") or []:
                if not isinstance(col, dict):
                    continue
                tests = col.get("data_tests") or col.get("tests") or []
                test_labels = [t if isinstance(t, str) else ",".join(t.keys()) for t in tests if isinstance(t, (str, dict))]
                fields_out.append(
                    {
                        "name": str(col.get("name") or ""),
                        "type": str(col.get("data_type") or ""),
                        "constraints": ", ".join(test_labels),
                        "description": str(col.get("description") or ""),
                    }
                )
            datasets.append(
                {
                    "name": str(model_entry["name"]),
                    "description": str(model_entry.get("description") or ""),
                    "fields": fields_out,
                    "meta": {},
                }
            )
        for source_entry in data.get("sources") or []:
            if not isinstance(source_entry, dict):
                continue
            src_name = str(source_entry.get("name") or "")
            for table in source_entry.get("tables") or []:
                if not isinstance(table, dict) or not table.get("name"):
                    continue
                fields_out = [
                    {
                        "name": str(col.get("name") or ""),
                        "type": str(col.get("data_type") or ""),
                        "constraints": "",
                        "description": str(col.get("description") or ""),
                    }
                    for col in (table.get("columns") or [])
                    if isinstance(col, dict)
                ]
                datasets.append(
                    {
                        "name": f"{src_name}.{table['name']}" if src_name else str(table["name"]),
                        "description": str(table.get("description") or ""),
                        "fields": fields_out,
                        "meta": {},
                    }
                )
        if datasets:
            return kind, datasets, meta

    # 3. JSON Schema (`$schema` or `properties`)
    if "$schema" in data or isinstance(data.get("properties"), dict):
        kind = "json-schema"
        for k in ("$schema", "$id", "title"):
            if data.get(k):
                meta[k] = str(data[k])
        required = set(data.get("required") or []) if isinstance(data.get("required"), list) else set()
        props = data.get("properties") or {}
        fields_out = []
        if isinstance(props, dict):
            for prop_name, spec in sorted(props.items()):
                spec = spec if isinstance(spec, dict) else {}
                ptype = spec.get("type", "")
                if isinstance(ptype, list):
                    ptype = "|".join(str(x) for x in ptype)
                flags = []
                if prop_name in required:
                    flags.append("required")
                if spec.get("format"):
                    flags.append(f"format:{spec['format']}")
                fields_out.append(
                    {
                        "name": str(prop_name),
                        "type": str(ptype),
                        "constraints": ", ".join(flags),
                        "description": str(spec.get("description") or ""),
                    }
                )
        datasets.append(
            {
                "name": str(data.get("title") or path.stem),
                "description": str(data.get("description") or ""),
                "fields": fields_out,
                "meta": {},
            }
        )
        return kind, datasets, meta

    raise DataContractError(
        f"{path.name}: unrecognised data contract format -- expected ODCS/Data Contract YAML/JSON, "
        "dbt schema.yml, JSON Schema, or SQL DDL (.sql)"
    )


def intake_datacontract(source: Path, out: Path, overwrite: bool = False) -> DataContractReport:
    """Convert an ODCS, dbt, JSON Schema or SQL DDL contract into a citable source document."""
    if not source.is_file():
        raise DataContractError(f"{source} does not exist")
    if out.exists() and not overwrite:
        raise DataContractError(
            f"{out} already exists -- re-run with --overwrite once you have checked the diff"
        )
    raw = source.read_bytes()
    if not raw.strip():
        raise DataContractError(f"{source.name} is empty")
    text = raw.decode("utf-8-sig", errors="replace")
    kind, datasets, meta = _parse_structured_contract(source, text)
    total_fields = sum(len(ds["fields"]) for ds in datasets)
    report = DataContractReport(
        source=source.name,
        target=str(out),
        sha256=hashlib.sha256(raw).hexdigest(),
        kind=kind,
        datasets=len(datasets),
        fields=total_fields,
    )

    lines: list[str] = [
        f"# {report.source}",
        "",
        "> Converted from a data contract by `python -m easkills intake-datacontract`. Do not edit: "
        "re-run the conversion instead, so quotes stay traceable to the original bytes.",
        "",
        f"- **Source file:** `{report.source}`",
        f"- **SHA-256:** `{report.sha256}`",
        f"- **Contract format:** `{report.kind}`",
        f"- **Shape:** {report.datasets} dataset(s), {report.fields} field(s)",
    ]
    for key, value in sorted(meta.items()):
        lines.append(f"- **{key}:** {_md_cell(value)}")
    lines.append("")

    for ds in datasets:
        lines.append(f"## Dataset: {_md_cell(ds['name'])}")
        lines.append("")
        if ds["description"]:
            lines.append(_md_cell(ds["description"]))
            lines.append("")
        if ds["fields"]:
            lines += [
                "| Field | Type | Constraints | Description |",
                "|---|---|---|---|",
            ]
            for col in ds["fields"]:
                lines.append(
                    f"| {_md_cell(col['name'])} | {_md_cell(col['type'])} | "
                    f"{_md_cell(col['constraints'])} | {_md_cell(col['description'])} |"
                )
            lines.append("")
        else:
            lines.append("*No fields declared in this dataset.*")
            lines.append("")

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    return report


def extract_datacontract_tokens(path: Path) -> tuple[list[tuple[str, str]], str]:
    """Return ``([(token, version), ...], error)`` for ``check --datacontract``.

    Emits deterministic contract identifiers so SIB entries with
    ``detect: [{manifest: datacontract, dependency: ...}]`` can govern contract formats
    (e.g. ``format:odcs``, ``format:dbt``, ``format:json-schema``, ``format:sql-ddl``) and
    named datasets (``dataset:<name>``).
    """
    try:
        raw = path.read_bytes()
        text = raw.decode("utf-8-sig", errors="replace")
        kind, datasets, meta = _parse_structured_contract(path, text)
    except (OSError, DataContractError) as exc:
        return [], str(exc)
    version = meta.get("dataContractSpecification") or meta.get("apiVersion") or meta.get("version") or meta.get("dbtSchemaVersion") or ""
    tokens: list[tuple[str, str]] = [(f"format:{kind}", version)]
    for ds in datasets:
        name = ds["name"].strip().lower()
        if name:
            tokens.append((f"dataset:{name}", version))
    return sorted(set(tokens)), ""
