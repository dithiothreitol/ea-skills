---
name: ea-data
description: Model and govern enterprise data architecture - map conceptual BusinessObjects to logical DataObjects, assign Systems of Record and Data Stewards, declare Access accessType (Read, Write, ReadWrite), derive CRUD matrices, ingest ODCS/dbt/JSON Schema/SQL DDL data contracts, and close data readiness checkpoints (RDY013-RDY015). Use when asked for a data model, CRUD matrix, System of Record / master-data ownership, data lineage, data contracts, split-brain master data, or data governance.
argument-hint: "[data-object-id or contract-file]"
allowed-tools:
  - Bash(easkills check *)
  - Bash(easkills crud-matrix *)
  - Bash(easkills gdpr-register *)
  - Bash(easkills intake-datacontract *)
  - Bash(easkills readiness *)
  - Bash(easkills validate *)
  - Bash(python -m easkills check *)
  - Bash(python -m easkills crud-matrix *)
  - Bash(python -m easkills gdpr-register *)
  - Bash(python -m easkills intake-datacontract *)
  - Bash(python -m easkills readiness *)
  - Bash(python -m easkills validate *)
---

# Data architecture and master-data governance

Data architecture fails when nobody knows which system is the authoritative **System of
Record**, which applications write to which master records, or how logical data objects
connect to business concepts and privacy obligations. ArchiMate 3.2 already provides the
concepts (`BusinessObject`, `DataObject`, `Access` with `accessType`, `Realization`,
`Flow`); this skill enforces the discipline that makes them checkable.

```bash
easkills intake-datacontract --root <repo> --file contracts/orders.odcs.yaml
easkills crud-matrix --root <repo> --zone staging
easkills crud-matrix --root <repo> --out docs/crud-matrix.csv
easkills readiness --root <repo> --zone staging
easkills validate --root <repo> --zone staging
easkills gdpr-register --root <repo> --as-of <date>
easkills check --root <ea-repo> --repo <service-repo> --scope <id> --datacontract contracts/orders.odcs.yaml
```

**One command per call, written out in full.** Each skill pre-approves the `easkills`
commands its own text prescribes, matched by their literal text -- so run each command
as its own Bash call, alone on its line: no `&&` chain, no pipe or redirect, no subshell
`( ... )`, no loop over subcommands, no shell variable (`$TMPDIR`, `$?`), no command
substitution. A line the permission check cannot read is put to the person, and refused
outright where nobody can answer -- which leaves the command unrun. A command the person
declined stays declined. You never need `echo $?`: the Bash tool reports a non-zero exit
code beside the output.

## Non-negotiables

1. **Conceptual and logical stay separate.** A `BusinessObject` is the business concept
   ("Purchase Order", "Customer"); a `DataObject` is its automated representation in
   systems (`data-order-record`). Link them with `DataObject --Realization-->
   BusinessObject`.
2. **Always declare `accessType` on `Access` edges.** An untyped `Access` edge cannot tell
   a reader from a writer, hides split-brain master data, and leaves change impact blind to
   writers. Use `Read`, `Write`, or `ReadWrite` (and optionally `properties.crud: CR|U|D`
   for fine-grained CRUD matrices) strictly from evidence.
3. **Every master `DataObject` has one System of Record and one steward.** Record
   `properties.systemOfRecord` (element id of the authoritative component),
   `properties.dataSteward` (accountable person or team), and `properties.dataClassification`
   (`public|internal|confidential|restricted`). Never guess a classification or steward.
4. **Data contracts enter as evidence first.** Run `easkills intake-datacontract` on ODCS
   YAML/JSON, dbt `schema.yml`, JSON Schema or SQL DDL files to produce a SHA-256-pinned
   markdown document in `facts/sources/`, then extract facts and cite them — never paste
   column definitions into the model without provenance.
5. **Write to `model/staging/` and validate.** Promotion to `approved/` stays human-signed
   via `ea-approve`.

## Method

1. **Ingest data contracts** (if present) with `easkills intake-datacontract --root <repo>
   --file <contract>` and commit the original alongside the generated markdown.
2. **Model conceptual `BusinessObject`s** in `model/staging/business.yaml` and logical
   `DataObject`s in `model/staging/application.yaml` (or the repository's existing data
   file), linked by `DataObject --Realization--> BusinessObject`.
3. **Model `Access` edges** with explicit `accessType: Read | Write | ReadWrite` from
   `ApplicationComponent` / `ApplicationService` / `BusinessProcess` to `DataObject`, plus
   `Flow` edges where data moves between components.
4. **Derive the CRUD matrix** with `easkills crud-matrix --root <repo> --zone staging`.
   Investigate every flagged item:
   * **`split-brain-master-data`** — two or more `ApplicationComponent`s write to the same
     `DataObject` with no declared `systemOfRecord`. Either declare the authoritative
     `systemOfRecord` (and verify why the other writer exists), or raise an ADR (`ea-adr`)
     and board item (`ea-board`).
   * **`unwritten-data-object`** — typed read accesses exist, but no element writes to the
     object. Either the writing component/ETL was missed from the sources, or the object is
     sourced externally (model the upstream provider/feed).
5. **Check data readiness and privacy:** run `easkills readiness --root <repo> --zone
   staging` to inspect `RDY013` (DataObject realizing no BusinessObject), `RDY014` (missing
   `dataClassification`) and `RDY015` (missing `dataSteward`/`owner`). If any `DataObject`
   carries `personalData: personal | special-category`, ensure `gdpr` is in
   `regulatoryScope` (`SEC003`) and review `easkills gdpr-register`.
6. **Verify product repositories** (when a SIB standard declares `detect: [{manifest:
   datacontract, dependency: ...}]`) with `easkills check --datacontract <file>`.
7. **Run the model gate** (`easkills validate --root <repo> --zone staging`, three-repair
   cap). Note that `REL006` flags `accessType` placed on non-`Access` relationships.

## Reporting back

Report the DataObjects added or updated, the derived CRUD matrix summary (System of Record
per object, any `split-brain-master-data` or `unwritten-data-object` findings), open
`RDY013`–`RDY015` checkpoints, and any missing stewards or classifications that need a
human owner to confirm.
