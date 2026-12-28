# CLI reference

```
python -m easkills <command> [flags]      # from a clone (or an editable install)
easkills <command> [flags]                # with the Claude Code plugin enabled
```

The two spellings are one command: `bin/easkills` runs the plugin's own copy of this
package with the first Python 3.11+ it finds (`$EASKILLS_PYTHON`, `python3`, `python`), so
the skills can call it from inside any architecture repository. Same arguments, same exit
codes, same output.

Every command is deterministic given the repository state (and, where relevant, an
`--as-of` date). **Exit code 0** = gate passed; **1** = error-severity findings (or a
threshold breached); gates behave identically in a terminal and in CI. Output is
colorized only on interactive terminals (`NO_COLOR`/`FORCE_COLOR` respected); `--json`
outputs are always plain.

Commands that read the oracle (`validate`, `compile`, `render`, `docs`, `gen-schema`,
`oracle-info`) verify its SHA-256 pins first: drift is `ORACLE001` and the command
refuses, `--skip-validation` included. `promote` and `score` inherit the check by
running the model gate. `align` applies the same discipline to the *second* class of
pinned data — a reference pack whose `SHA256SUMS` do not verify is refused rather than
read (`ALN001`).

## Shared flags, and exactly where they apply

Flags are per-command — passing one where it does not exist is an argparse usage error
(exit 2), so this table is the map. A test
(`test_documented_flag_availability_matches_the_parser`) fails if it drifts from the
parser; `python -m easkills <command> --help` is the same information, per command.

| Flag | What it does | Commands |
|---|---|---|
| `--root <path>` | Repository root (default: cwd; on `doctor`, none -- the machine only) | all except `gen-schema`, `pin-oracle`, `oracle-info`, `init` |
| `--zone approved\|staging` | Which zone to read; governance metadata is mandatory in `approved` | `validate`, `compile`, `render`, `portal`, `impact`, `align`, `readiness`, `rtm`, `crud-matrix`, `interfaces`, `arb-pack`, `exposure`, `query`, `export` |
| `--strict` | Warnings fail too (on `conformance`: any failed clause fails; on `align`: gaps fail; on `readiness`: any open checkpoint fails) | `validate`, `validate-facts`, `validate-gov`, `conformance`, `check`, `align`, `readiness`, `dora-register`, `ai-act-register`, `gdpr-register`, `trend` (a regression since the previous snapshot fails) |
| `--as-of YYYY-MM-DD` | Evaluate date-dependent checks against a fixed date, for reproducibility | `validate-gov`, `staleness`, `kpi`, `debt`, `conformance`, `correspondences`, `roadmap`, `portal`, `context`, `arb-pack`, `check`, `impact`, `dora-register`, `ai-act-register`, `gdpr-register`, `maturity`, `propose` (**required** there), `promote` (**required** unless `--dry-run`: the approval record's date, and the gate's) |
| `--json <file>` | Write the machine-readable report alongside the rendered one. On `chunk` it takes **no argument** and prints JSON to stdout instead | `validate`, `validate-facts`, `validate-gov`, `staleness`, `kpi`, `debt`, `conformance`, `correspondences`, `delta`, `roadmap`, `portal`, `coverage`, `score`, `chunk`, `check`, `import`, `impact`, `intake-csv`, `intake-doc`, `intake-datacontract`, `intake-api`, `intake-bpmn`, `intake-redact`, `align`, `readiness`, `dora-register`, `ai-act-register`, `maturity`, `propose`, `rtm`, `crud-matrix`, `interfaces`, `arb-pack`, `glossary`, `exposure`, `gdpr-register`, `trend`, `diff`, `query` |
| `--out <path>` | Output file (or directory, for `render`, `portal`, `export`, and `dora-register --format its-csv`) instead of the default location; on `rtm`, `crud-matrix`, `interfaces` and `glossary` a `.csv` suffix writes CSV, anything else markdown | `compile`, `render`, `docs`, `portal`, `context`, `arb-pack`, `import`, `intake-csv`, `intake-doc`, `intake-datacontract`, `intake-api`, `intake-bpmn`, `intake-redact`, `review`, `dora-register`, `ai-act-register`, `gdpr-register`, `propose`, `rtm`, `crud-matrix`, `interfaces`, `glossary`, `export` (a directory) |
| `--skip-validation` | Build from a model with validation errors (not recommended) | `compile`, `docs` |
| `--scope <element-id>` | The element the command is about | `context`, `arb-pack`, `check`, `impact` |
| `--repo <path>` | The *consuming* repository being checked (`--root` stays the EA repository) | `check` |
| `--lang en\|pl` | Language of the generated document; terminal output and rule messages stay English. On `docs`, a non-English description is written beside the English one (`architecture-description.pl.md`) | `docs`, `portal`, `arb-pack`, `dora-register`, `ai-act-register`, `gdpr-register` |
| `--format <name>` | Output format: `markdown\|its-csv` on `dora-register`, `plantuml\|mermaid` on `export` (required there) | `dora-register`, `export` |
| `--reference <name>` | The reference pack under `reference/` (repeatable on `align` and `propose --from align`, where the default is every pack present; required on `pin-reference`) | `align`, `pin-reference`, `propose` |

`align` and `readiness` have **no `--as-of`**: nothing in either depends on a date, and a
flag that only decorated the report header would be exactly the decorative conformance the
0.11.0 review removed elsewhere.

## Validation gates

| Command | Checks | Rules |
|---|---|---|
| `validate [--zone approved\|staging] [--strict] [--json]` | The model: schema, identifiers, references, provenance (quotes located in sources; fact references re-verified), governance metadata, approval seal, ArchiMate 3.2 relationship matrix, structural cycles, motivation bindings, standards lifecycle, ISO 42010 loop, roadmap plateaus, security hygiene, view layout hints, naming, smells. `staging` validates as an overlay on `approved`. | `ORACLE* SCHEMA* ID* REF* PROV* GOV* APR* REL* MOT* STD* ISO* PLAT* SEC* VIEW* NAME* SMELL*` |
| `validate-facts [--strict] [--json]` | The fact register: schema, duplicate ids/statements, quotes located in sources, entity references and alias uniqueness, uncited sources -- and the clarification questions in `facts/questions/`: quote located, answers pointing at real facts, real dates. | `FACT* ENT* SRC* QST*` |
| `validate-gov [--strict] [--as-of] [--json]` | Standards base, decisions, dispensations (expiry is loud), compliance assessments, service catalog, demand ledger (SLA hygiene), and §6.9 correspondences. | `SIB* DEC* DISP* COMP* SVC* REQ* CORR*` |

Full catalogue with severities and rationale: [RULES.md](RULES.md).

Quotes are located in the matcher's normal form, one definition for every reader
(`easkills/textfold.py`): whitespace, case and *encoding* are folded -- Unicode
compatibility forms, typographic quotation marks and dashes, soft hyphens and zero-width
characters -- so a quote typed with `"` matches a source with `„…”`, and a decomposed
export matches a composed quote. Words are never folded: a changed word stays `PROV004`.

**At scale (measured 2026-11-11, Python 3.14, Windows, `tools/synth_repo.py`):** on a
synthetic repository of 3000 application components and 6000 relationships, all
quote-verified against one inventory, `validate` takes 5.4 s (66.9 s before 0.22.0, when
the source was normalized once per quote instead of once per run), `compile` 6.0 s (70.5)
and `docs` 6.6 s (64.6). A quote that is *not* in its source costs one linear pass of
quarter-step windows over it: 0.3–1.9 s per missing quote against a 1 MB source. These are
dated measurements, not promises; the tests assert the operation counts behind them
(`tests/test_scale.py`), never the seconds.

With the plugin installed, the owning gate also runs on its own after every write into a
governed directory -- `facts/` (`validate-facts`), `model/staging/` (`validate --zone
staging`), `standards/`, `governance-log/`, `services/` (`validate-gov`) -- and again
before a turn ends on uncommitted governed changes, its verdict handed back to the model
as hook feedback. After a write, the person sees the verdict too, as one line --
`ea-skills gate (validate-facts) after writing facts/register/a.yaml: 0 error(s), 0
warning(s) -- PASS`, or why the gate did not run -- which is also the only form in which
a host's session trace records it (0.23.0). Same commands, same exit codes; nothing a hook
reports is a finding a manual run would not.

## Build & publish

| Command | Does |
|---|---|
| `import --file <export>.xml [--out] [--ids names\|identifiers] [--json]` | ArchiMate Open Exchange XML → staging YAML proposals, written the way this repository authors models: elements per ArchiMate layer, relationships in `relations.yaml`, views in `views.yaml`. That split is what makes a slice promotable on its own — `--out` collapses it to one file, which cannot be. (Brownfield adoption.) Everything arrives `assumed` (claims, not evidence), owner/review metadata is lifted from exported properties, geometry is discarded, every rename/skip/mapping is in the report, and an existing file is never overwritten. The import does not judge the model — matrix-illegal content is left for `validate` to report. |
| `compile [--zone] [--out] [--skip-validation]` | DSL → ArchiMate Open Exchange XML (`build/model.xml`), XSD-validated offline, byte-stable. Refuses a model with errors. |
| `promote [--file <staging-file>]... [--dry-run] --approved-by WHO --as-of DATE` / `promote --seal-existing --approved-by WHO --as-of DATE` | **The only write path into `approved/`.** Validates the *post-move* result by approved-zone standards — a staging file replaces the approved file of the same name, so the gate sees exactly what the move produces; on a clean gate moves the files, naming any approved concepts the replacement removes, and writes the **approval record** (`governance-log/approvals/approval-<date>-<NN>.yaml`): who signed (`--approved-by`), when (`--as-of`, never the clock), the SHA-256 of every moved file, and the concepts added, changed, removed and accepted on assumption. Both flags are required unless `--dry-run`. `--seal-existing` writes the one initial record for what an adopting repository's approved zone already holds -- it moves nothing, refuses an invalid zone, and refuses to run twice. Partial promotion supported. The commit carrying the moved files and the record is who signed; the record is what `validate` checks from then on (`APR001`-`APR003`). |
| `review [--file <staging-file>]... [--out file.md]` | The **review sheet** a signer reads before `promote`: every staged claim beside its evidence -- each quote with its file and line, through which fact, with the fact's confidence -- grouped weakest first (no evidence, disputed, implied, approximate, verbatim), opened by what the promotion changes on disk, replaced files and deleted concepts included. Decides nothing, writes only the sheet; deterministic. Nothing staged is a refusal (exit 1), not an empty sheet. |
| `render [--zone] [--out] [--heatmap PROPERTY] [--roadmap]` | Views → deterministic SVG (`docs/views/`), no external toolchain. A name too long for its box wraps onto a second line, and only the second line is ever cut. `--heatmap` colours every box by one property instead of by layer, written beside the views as `<view>.heatmap-<property>.svg`. `--roadmap` renders the Implementation & Migration plateau timeline (plateaus, `plateauOverrides`, gaps, work packages and unscheduled intent) to `<out>/roadmap.svg`. |
| `export --format plantuml\|mermaid [--view ID] [--zone] [--out DIR]` | Views as diagram text for the tools architects already paste into. PlantUML uses the ArchiMate library in PlantUML's standard library (`!include <archimate/Archimate>`), one procedure per element and relationship type, checked against that library; Mermaid has no ArchiMate notation, so a view becomes a flowchart with the layer colours `render` uses and dashed Realization/Specialization. Byte-stable; layout is left to the receiving tool. One `--view` without `--out` prints to stdout; otherwise one file per view under `--out` (default `build/diagrams/`). |
| `docs [--out] [--skip-validation] [--lang]` | Renders views and generates the architecture description (ISO 42010 Clause 6 shape, TIME portfolio, capability support, open assumptions) from `approved/` only. Deterministic; commit the output — CI checks freshness. |
| `portal [--zone] [--out] [--as-of] [--lang] [--json]` | Builds a self-contained, zero-CDN offline interactive HTML portal (`build/portal/index.html`, `style.css`, `app.js`, `data.json`, interactive `views/*.svg`): clickable diagram nodes with provenance quotes, impact & exposure path highlighting, live faceted explorer, capability heatmap switcher, TIME 2×2 grid, ICD interfaces, CRUD matrix, RTM, roadmap, EA debt and glossary. Works both over HTTP and directly via `file:///`. |

`--zone staging` means the same overlay everywhere (`validate`, `compile`, `render`): a
delta is read against the approved model it proposes to change.

## Intake

| Command | Does |
|---|---|
| `intake-csv --file <export>.csv [--out] [--overwrite] [--json]` | Converts a tabular export (CSV, and therefore Excel) into a citable source document in `facts/sources/`: a markdown table whose header records the original file's SHA-256, encoding and delimiter, so a verified quote stays traceable to the bytes it came from. Delimiter is chosen by consistent column count, not frequency; cells keep their pipes (escaped) and lose their line breaks (reported); ragged rows are padded and named. Nothing is interpreted — no column is mapped to a model field. |
| `intake-doc --file <doc> [--out] [--overwrite] [--json]` | The same for a PDF, Word document, PowerPoint deck or Excel workbook: markdown in `facts/sources/` whose header records the original's SHA-256 and the library and version that read it. Body order is kept (a table stays between the paragraphs about it), headings stay headings, every sheet and every slide is converted, speaker notes included. What cannot be read is said, not skipped: a PDF page with no text layer (no OCR is done) and a formula with no cached value are named in the header. The libraries are an optional extras group (`pip install -r requirements-intake.txt`); without them the command refuses and names the install line. Nothing is interpreted. |
| `intake-datacontract --file <contract> [--out] [--overwrite] [--json]` | Converts an ODCS / Data Contract Specification (YAML/JSON), dbt `schema.yml`, JSON Schema, or SQL DDL (`.sql`) file into a citable markdown document in `facts/sources/` recording the original bytes' SHA-256, format, datasets and columns. Pure standard library + PyYAML; nothing is interpreted into model elements. |
| `intake-api --file <spec> [--out] [--overwrite] [--json]` | Converts an OpenAPI 3.x / Swagger 2.0 or AsyncAPI 2.x–3.x specification (YAML/JSON) into a citable markdown document in `facts/sources/` recording SHA-256, security schemes, HTTP endpoints or event channels. Pure standard library + PyYAML. |
| `intake-bpmn --file <diagram.bpmn> [--out] [--overwrite] [--stage] [--json]` | Converts a BPMN 2.0 XML diagram (`<definitions>`) into a SHA-256-pinned citable markdown source in `facts/sources/` preserving participants, lanes, activities, events, gateways, sequence flows and message flows. With `--stage`, also writes a skeletal ArchiMate staging proposal under `model/staging/proposed-bpmn-<slug>.yaml` citing verbatim rows in the generated markdown. |
| `intake-redact --file <source> --map <map.yaml> [--out] [--overwrite] [--json]` | The committable copy of a sensitive text source (`.md`/`.txt`, kept outside git -- the scaffold ignores `facts/sources-private/`): applies a human-written replacement map (`replacements: [{find, replace}]`, in order, case-sensitive, nothing detected or inferred) and writes the copy into `facts/sources/` with a header recording the original's SHA-256 and how many replacements were made -- never the map, which names what was removed. A rule that matched nothing is reported (a name spelled differently is a name left in); a map that would put back what it removes is refused. |
| `chunk [--file <source>] [--max-chars N] [--json]` | Splits sources into deterministic extraction chunks with exact line ranges and stable ids. |
| `coverage [--min-coverage PCT] [--json]` | Which substantive source statements no fact cites, with line numbers — candidate clarification questions. Advisory unless the threshold gate is used. |

## The analyst's tables

| Command | Does |
|---|---|
| `rtm [--zone] [--json] [--out file.csv\|file.md]` | Requirement traceability, derived: for every `Requirement`, `Constraint`, `Principle` and `Goal`, what it binds (`appliesTo`), what realizes it, the facts and sources evidencing it, and the decisions and compliance assessments about it or what it binds. Each row carries the flags `unbound`, `unrealized`, `assumed` where they hold -- facts about the row, not findings. |
| `crud-matrix [--zone] [--json] [--out file.csv\|file.md]` | Data architecture CRUD matrix, derived from ArchiMate 3.2 `Access` relationships and their `accessType` (`Read`, `Write`, `ReadWrite`, `Access`, plus optional `properties.crud`): maps every accessor against every `DataObject`, names each declared `systemOfRecord`, and flags `split-brain-master-data` (multiple writing `ApplicationComponent`s with no `systemOfRecord`) and `unwritten-data-object` (typed reads with no writer). |
| `interfaces [--zone] [--json] [--out file.csv\|file.md]` | Integration Control Document (ICD) catalog: derives integration edges (`Flow`, `Serving`, `Triggering`, plus `shared-db` `Access`), naming source/target owners, integration pattern (`sync-api`, `async-event`, `batch-file`, `shared-db`), trust-zone crossings, data objects, SLA/RTO and contract specs, and surfaces `shared-database-integration`. |
| `arb-pack --scope <id> [--zone] [--as-of] [--out] [--lang] [--json]` | Architecture Review Board (ARB / HLD) decision pack for one `WorkPackage` or element: scope, affected capabilities, Baseline→Target plateaus (with `plateauOverrides`), integration changes, change impact, security exposure, governing obligations (including ABB→SBB inheritance), standards, standing ADRs, open dispensations and open assumptions. |
| `glossary [--json] [--out file.csv\|file.md]` | The entity table as a glossary: each term with its aliases and documentation, the facts that mention it, and the model elements that answer to it -- by name or alias first, by citing one of its facts only when no element carries the name. |

Neither is a gate and both exit 0. Edit the records they are derived from, never the table.

## Is it done?

| Command | Does |
|---|---|
| `readiness [--zone] [--strict] [--json]` | The per-layer definition of done: one checkpoint list per ArchiMate layer (Strategy, Business, Application, Technology, Motivation), each finding **naming the elements** that fail it — unsupported *and unexamined* capabilities, value streams nothing enables, goals and outcomes nothing realizes, processes attached to neither a capability nor a service, components with no `lifecycle`/`timeDisposition`, services with no consumer, infrastructure serving nothing, obligations binding nothing, and layers the fact register covers while the model does not. **Nothing here is an error**: an unfinished layer is not a wrong model, and an empty layer is shown rather than flagged. `--strict` is how a repository that claims completeness gates on it. Rules: `RDY*`. |

## Reference alignment

| Command | Does |
|---|---|
| `align [--reference NAME]... [--zone] [--strict] [--min-coverage PCT] [--json]` | Two-way coverage against the reference architectures in `reference/<name>/` — a hash-pinned taxonomy plus a human-authored `mappings.yaml`. Per node: `covered`, `partial`, **gap**, or `out-of-scope` *with a recorded rationale*; per branch: a rolled-up percentage; plus the local elements the reference does not anchor, as information rather than findings. Only leaf nodes are scored (`partial` counts ½), an out-of-scope decision inherits down the tree while a coverage claim does not, and every ambiguity resolves towards *gap*. A pack whose pins do not verify is **refused, not read** (`ALN001`). Rules: `ALN*`. |
| `pin-reference (--reference NAME \| --dir PATH)` | Rewrites one pack's `SHA256SUMS` over `model.yaml` and `NOTICE.md` — the drop-in step after copying a reference model in, and the upgrade step after a reviewed change to one. Never a way to silence `ALN001`. `--dir` is for a pack that does not sit under a repository's `reference/`, such as the open library in [`references/`](../references/). |

## Maintenance & reporting

| Command | Does |
|---|---|
| `staleness [--as-of] [--json]` | Review-age per element, with per-element consumer **demand** and a `neverRequested` count; the queue orders by demand. |
| `kpi [--as-of] [--json] [--snapshot]` | One screen: size, evidence share, governance health, TIME portfolio and obsolescence exposure, capability support, ISO loop state, and the service line (offerings, dispositions, SLA breaches, average fulfilment). `--snapshot` also writes the same JSON to `governance-log/metrics/<as-of>.json` (schema `metrics.schema.json`) as a record to commit; it **requires `--as-of`**, because the file name is the date. Re-running on the same date with an unchanged model is a no-op; with a changed model it is refused — a past date's record is not rewritten. |
| `trend [--last N] [--strict] [--json]` | The KPI series from the committed snapshots: one row per metric, one column per date, and what **improved** and **regressed** since the previous snapshot. Only metrics with a better direction can regress — growth, open requests and open dispensations are neutral, since calling a rise in either a regression would reward deleting records. Reads only what was committed and never recomputes a past value. An unreadable snapshot, or one whose name disagrees with its `asOf`, is named and exits 1; `--strict` also exits 1 on any regression. |
| `diff (--plateau FROM TO \| --ref GIT-REF) [--json]` | What changes. `--plateau` lists what enters, leaves and stays between two plateaus — by the same Aggregation/Composition membership `roadmap` reads — and the gaps associated with either. `--ref` compares the approved zone with the approved zone at a commit, read through `git ls-tree` and `git show`: elements, relationships and views added, removed and changed, each change named by field (`properties.lifecycle`, `owner`, `appliesTo`); moving a concept between files is not a change. Never checks anything out or writes the index. Exit 1 on an unknown id or ref, or outside a git repository. |
| `query [--type T]... [--where COND]... [--from ID [--hops N] [--rel TYPE]... [--direction out\|in\|both]] [--show KEY]... [--zone] [--json]` | Find elements without writing a script. `--where` takes `key=value`, `key!=value`, `key~token` (membership in a space-joined value: `regulatoryScope~dora` matches `dora gdpr`) and `key=` (absent); a key is a property or one of `id`, `type`, `name`, `owner`, `lastReviewed`, `layer`, `assumed`. `--from` walks relationships — and `appliesTo`, the motivation binding, by name — breadth-first up to `--hops`, and each result says the hop and the link it came by. Read-only; exit 1 on a question it cannot read (an unknown type, id or relationship). |
| `debt [--as-of] [--json]` | EA-debt register from deterministic smell queries: isolated elements, hubs, unsupported capabilities, duplicate names, stale content, dead-standard references — plus the three overlap queries below. |
| `conformance [--strict] [--as-of] [--json]` | ISO/IEC/IEEE 42010:2022 Clause 6 checklist — `pass`/`fail` where checkable, explicit `gap` where not (never silent conformance). `--strict` exits 1 on any fail. |
| `correspondences [--as-of] [--json]` | ISO 42010 §6.9: every relation that crosses out of the model — into the governance log, into the fact register — with the rule it is held to and the code that enforces it. Derived from the records that already declare them, so the table cannot drift from the records. |
| `roadmap [--as-of] [--json]` | The Implementation & Migration layer read as a plan: plateaus in `plateauDate` order with what each holds, the gaps between them, and every Migrate/Eliminate disposition no plateau carries — a portfolio decision nothing schedules. |
| `delta [--saas-export <csv>] [--json]` | Continuous-ingestion input: entities with no model counterpart, facts no concept cites, plus optional `--saas-export <csv>` comparing an IdP/SSO or spend CSV export against approved applications and entity aliases to surface Shadow IT candidates. Candidates, not defects. |
| `impact --scope <element-id> [--zone] [--depth N] [--as-of] [--json]` | Blast radius of a change: transitive affected elements (nearest first, each with the relationship it travelled), the stakeholder groups reached through views and concerns, plus decisions, obligations, waivers, consumer requests and unowned elements inside it. Propagation direction is declared per relationship type; `Association` is reported as adjacency and never traversed. Computes the arithmetic half of the TOGAF Phase H test — the classification stays a recorded judgement. Unlike `docs`, it accepts `--zone staging`: the dangerous error here is a radius that looks *small*. |
| `context --scope <element-id> [--out] [--as-of]` | Agent context pack (AD-09): binding requirements via `appliesTo`, standards with waivers, applicable decisions, integration neighbours — approved-only, scope-filtered, opened by a mandatory freshness label. A Capability scope expands to its realizers. |

### Overlap and rationalization (`debt`)

Three queries answer "does this portfolio do one job twice?". They report; they never
conclude — redundancy is as often bought on purpose (resilience, data residency, a
strangler running beside what it replaces) as it is drift, and nothing in the model
distinguishes the two. What the register can do is print the data the decision needs.

| Item kind | Fires when | Extra JSON fields |
|---|---|---|
| `rationalization-candidate` | A `Capability` is realized by ≥2 **application components**. A business role realizing the same capability is division of labour, not duplication, and is not counted. | `realizers[]` — id, name and the full property map of each, rendered as `timeDisposition` and `lifecycle` first (stated as `not recorded` when unset) then every other property the operator keeps. |
| `overlapping-applications` | Two application components realize **≥2** of the same capabilities. One shared capability is already a candidate above; the *pair* is only a merge conversation once the overlap repeats. | `pair` (id-ordered, reported once) and `shared`. |
| `duplicate-service` | Two services share a name (whitespace- and case-insensitive) and are offered by **disjoint** providers. Unlike `duplicate-name` this crosses service types. Excluded: pairs already joined by a relationship — an application service realizing the identically named business service is idiomatic layering — and same-provider pairs, which are a naming slip, not portfolio duplication. | `duplicateOf`, `providers`, `otherProviders`. |

No new rule codes and no gate: these are report items, not findings, because "two systems
realize this" is a question for a human and a gate that answered it would be wrong half
the time. Routing lives in skill prose — `ea-health` for reading them, `ea-change-triage`
for classifying the change that lands on one, `ea-board` for the decision, and `ea-adr`
for the record that makes deliberate redundancy legible to the next reader.

### Costing the exposure (`costModel` in `ea.config.yaml`)

**The tool computes the exposure, the operator priced it.** That sentence is the feature.
Nothing in this repository knows what a stale element or an open waiver is worth, and
nothing here will guess: exposure is derived from the model and the governance log, and
turning it into money requires unit rates the operator writes down and can defend.

```yaml
costModel:
  currency: EUR            # required — an unlabelled amount is read in whatever
                           # currency the reader assumes
  staleElementDay: 1.5     # per element, per day past `stalenessDays`
  openDispensationDay: 12  # per open dispensation, per day since it was granted
  eolElement: 4000         # per element on a deprecated or retired standard
  unsupportedCapability: 8000   # per capability nothing realizes
  duplicateRealization: 15000   # per realizer beyond the first on one capability
```

Every rate is optional; the block as a whole is optional. **With no `costModel`, `debt`
output is byte-identical to a release without this feature** — no section, no key in the
`--json`, not one character. Amounts use decimal arithmetic, and every quantity is
measured against `--as-of`, never the wall clock, so a figure pasted into a board pack
reproduces a month later.

The section states what it left out, next to the total, because a partial total that
looks complete is the number that reaches a slide:

- **Not priced** — an exposure with a real quantity and no configured rate. Set the rate
  or read the total as a floor.
- **Not measurable** — elements with no review date contribute no element-days. They are
  named rather than counted as zero: "we cannot tell" and "it costs nothing" are
  different answers.

Rate keys are a closed vocabulary in `ea-config.schema.json`; a misspelled one is
`SCHEMA002`, not a silent zero. Unknown *top-level* config keys are errors too — unlike
an element's deliberately open `properties` map, a tooling key this tooling does not read
is always a typo, and `stalenessDay` leaves the 365-day default in place while the
repository looks fresh.

## Maturity

| Command | Does |
|---|---|
| `maturity [--as-of] [--json]` | Level **1–5 per dimension** across Evidence, Governance, Documentation, Coverage and Operations, each from signals the rest of the tooling already computes — plus the **named items** blocking the next level. |

**No composite number.** A single "we are a 3.4" is how maturity becomes theatre: it can
be moved by the cheapest dimension and it hides which one moved. There is no aggregate in
the rendered output and none in the `--json`, and a test asserts the absence.

Two more properties worth knowing before quoting a level:

- **Level 1 is "measured", not "bad".** The gates start at level 2, so a young repository
  scores 1 and is failing nothing. Nothing in this report is an error and it never gates.
- **Unmeasurable is not satisfied.** Reference coverage with no reference pack is `None`,
  and the gate it guards stays shut with *"no reference pack, so there is no second
  yardstick"* as the blocker. Handing out level 5 for owning no yardstick is the
  vacuous-100% trap `--min-coverage` refuses — and it matters more here, because a
  maturity level is the number that travels into a slide.

The thresholds, which are the whole argument — they live in `maturity.DIMENSIONS` and a
test compares the two tables, so a threshold cannot move in code without this one moving:

<!-- maturity-thresholds -->

| Dimension | Level | Metric | Threshold |
|---|---|---|---|
| evidence | 2 | `evidencedShare` | >= 0.5 |
| evidence | 3 | `evidencedShare` | >= 0.75 |
| evidence | 4 | `evidencedShare` | >= 0.9 |
| evidence | 5 | `evidencedShare` | >= 0.98 |
| governance | 2 | `expiredDispensations` | <= 0 |
| governance | 3 | `uncoveredDeadStandardRefs` | <= 0 |
| governance | 4 | `decisionsRecorded` | >= 1 |
| governance | 5 | `assessmentsWithoutFollowUp` | <= 0 |
| documentation | 2 | `isoClausesPassed` | >= 4 |
| documentation | 3 | `isoClausesFailed` | <= 0 |
| documentation | 4 | `openIsoLoopItems` | <= 0 |
| documentation | 5 | `isoClauseGaps` | <= 0 |
| coverage | 2 | `sourceCoverage` | >= 0.5 |
| coverage | 3 | `sourceCoverage` | >= 0.8 |
| coverage | 4 | `sourceCoverage` | >= 1 |
| coverage | 5 | `referenceCoverage` | >= 0.8 |
| operations | 2 | `ownedShare` | >= 0.5 |
| operations | 3 | `ownedShare` | >= 1 |
| operations | 4 | `staleShare` | <= 0.2 |
| operations | 5 | `staleShare` | <= 0 |

<!-- /maturity-thresholds -->

Every metric is read from the report that already owns it — `kpi`, `conformance`,
`staleness`, `coverage`, `align`, the governance log — so a level cannot rise without
something the rest of the tooling also agrees improved.

## Findings into proposals

| Command | Does |
|---|---|
| `propose --from align\|readiness\|overlap\|time\|coverage\|threats\|ai-act --as-of <date> [--reference NAME] [--out] [--json] [--dry-run] [--print]` | Turns one report's findings into **staging skeletons**: a reference gap becomes a `Requirement` (a `Constraint` for a `kind: control` node), an open readiness checkpoint (warning severity — what `readiness --strict` gates on) becomes a `Constraint` bound to its element via `appliesTo`, a rationalization candidate becomes a `WorkPackage` *naming* its realizers, and a TIME disposition no plateau carries (`PLAT005`) becomes a `WorkPackage` for scheduling it — ordered by blast radius, then id. Writes `model/staging/proposed-*.yaml`. `--from coverage` is the one source that writes outside the model: every source statement no fact cites becomes a clarification-question skeleton in `facts/questions/proposed-questions.yaml`, pointing at the file, the lines and the statement's own text (so it validates under `QST002`), with the question itself left to a human. `--from threats` proposes one `Assessment` per relationship that crosses a trust boundary (two different `trustZone` values), bound to both ends, with STRIDE's six categories in the placeholder; an assessment does not govern, so `SEC002` keeps asking until a requirement or standard does. `--from ai-act` proposes a fundamental-rights impact assessment skeleton (Art. 27) for each high-risk system the organisation deploys with no `Assessment` bound to it, asking first whether Art. 27 reaches the organisation at all. `--print` writes nothing and prints exactly the file it would write (UTF-8, LF), for a shell that may not write: a target it cannot write is reported by name, with that way out, instead of a traceback (0.23.2). |

Everything it writes is `assumed: true` with a rationale naming the finding and the date
it came from, and **every documentation field opens with `PROPOSED --`** — a loud,
greppable marker so a half-finished stub cannot pass for something an architect wrote.
The generator supplies ids, types and bindings; it supplies **no prose**, because text
that reads as authored and is not is the same failure as a fabricated quote one layer up.
What a good requirement says lives in [`ea-align`](../skills/ea-align/SKILL.md).

The importer's discipline, borrowed whole:

- **Never overwrites.** An existing target file is a refusal, not a merge.
- **Ids are derived, never counted** — `req-<pack>-<node>`, `con-<element>-<code>`,
  `wp-rationalize-<capability>`. Re-running after fixing three of ten findings proposes
  the same seven ids, so the diff is the news. An id already in either zone is skipped
  **by name**: somebody already acted on that finding, and saying so beats both silence
  and failing the whole run.
- **Output is byte-stable** for identical inputs, which is what makes re-run-and-diff a
  safe habit.
- **Promotion still blocks.** A stub validates in `staging` and cannot leave it: an owner
  and a review date are a human's to supply. Generation is cheap, vouching is not, and
  the gate is where that asymmetry is enforced.
- **It refuses rather than guessing.** A source report with errors (an unreadable
  `mappings.yaml` makes every leaf look like a gap), an id that would break the schema,
  or two findings deriving one id — each is a refusal naming the finding, never a staging
  file the gate would reject and a re-run would reproduce.

Only the `WorkPackage` differs on binding, and the reason is worth knowing: `appliesTo`
is the **Motivation layer's** applicability selector, so `MOT002` makes it an error on an
Implementation & Migration element. The realizers go in `properties.rationalizes` and in
the placeholder instead. The rule is also right on the substance — *which* relationship a
work package has to a component is the decision the package exists to take, and a
generator picking one would be answering the question it was asked to raise.

`--from time` proposes a `WorkPackage`, **not a `Plateau`**, for the same family of
reason: `PLAT001` makes a plateau without a `plateauDate` an error, and supplying the
date would put a schedule nobody agreed into the model. The generator produces the work
of scheduling; the human creates the plateau once the date is decided.

`--as-of` is **required** here (as well as on `promote` unless `--dry-run`, and on
`kpi --snapshot`). Every other command *reports* a date; these commands write it into a
file that gets committed, and a wall-clock stamp would make the same repository produce a
different file tomorrow.

## Regulatory reporting

| Command | Does |
|---|---|
| `dora-register [--as-of] [--out] [--json] [--strict] [--format markdown\|its-csv] [--lang]` | Generates the DORA **Register of Information** from the approved model: ICT third-party providers, contractual arrangements, the services in scope with their criticality, the business functions depending on them, and the open dispensations covering any of it. Scope is `properties.regulatoryScope: dora` on the element — declared, never inferred from a type. `--format its-csv --out <dir>` writes one CSV per ITS template the model can feed (B_02.01, B_02.02, B_05.01, B_06.01), every template column present and headed by its code and name, only the fields the model carries filled (`providerLei` fills the provider-code columns), and a `README.md` naming every column left empty and every template not exported. Values stay in this repository's vocabulary, not the ITS code lists; the column codes were taken from a rendering of Annex I because EUR-Lex refused automated retrieval, and the README says to check them against the Official Journal. Rules: `REG*`. |
| `ai-act-register [--as-of] [--out] [--json] [--strict] [--lang]` | Generates the EU AI Act **system inventory** from the approved model: the AI systems in scope with their risk class (`aiRiskClass`), the operator role held for each (`aiRole`), the human-oversight arrangement (`aiOversight`), third-party AI providers, the business functions the systems serve, and the open dispensations covering any of it. Scope is `properties.regulatoryScope: ai-act` — and an element can be in both registers at once (`regulatoryScope: ai-act dora`, a closed enum of alphabetical combinations; neither register drops it). Rules: `AIR*`. |
| `gdpr-register [--as-of] [--out] [--json] [--strict] [--lang]` | Generates the GDPR **Art. 30 record of processing activities** from the approved model: per processing activity the purpose, lawful basis (Art. 6, a closed vocabulary), data subjects, personal data, recipients, transfers outside the EEA and retention, from `gdpr*` properties; the security measures (Art. 30(1)(g)) derived from the obligations binding each element and the standards it claims; special-category processing listed with the Art. 9(2) condition named as a gap on every row, because the model never carries it; and the open dispensations. Scope is `regulatoryScope` including `gdpr`. Rules: `GDR*`. |

**Generators, not attestations.** Each document's structure follows what its regulation
asks about — the ESAs' implementing technical standards for DORA, the Act's risk classes,
operator roles and oversight for AI, and Art. 30(1) for GDPR; its content comes from the
model and nowhere else;
no legal review has happened and no completeness against the official templates or duties
is claimed. The generated file carries that paragraph in its own header, *above* the
tables.

The last section is the reason each of the three documents is safe to hand over: **the
register names its own gaps** — every field the template wants that the model does not
carry, with the element ids missing it. A register that quietly omitted what it could not
fill would be indistinguishable from a complete one.

With **nothing in scope, no document is produced at all** and the command reports why.
That is the right answer for an organisation the regulation does not apply to (the worked
example is a food wholesaler, and is deliberately left out of all three scopes) and the
wrong one for an organisation that has simply not tagged its ICT services, AI systems or
processing activities yet —
the message says which question you are looking at. `--out` refuses rather than writing
an empty page.

Control-framework gaps are not part of this command. A control framework is a taxonomy,
so it rides the reference mechanism: a pack with `kind: control` nodes, and an unmapped
control is `ALN004`. See [`ea-regulatory`](../skills/ea-regulatory/SKILL.md).

## Security

| Command | Does |
|---|---|
| `exposure [--zone] [--depth N] [--json]` | From every element with `exposure: public`, what an attacker holding it could reach: each element with its hop count and the relationship it was reached by, then the sensitive data (`dataClassification` confidential or restricted), the elements rated high, the personal data, the trust boundaries crossed and the **ungoverned** elements on the way. Reach follows a declared table (`security.REACH`), not change impact: a consumer reaches the service it uses, an accessor its data, a flow its destination, wholes and parts each other; `Association` is never walked. A report, never a gate. |

The security vocabulary (`dataClassification`, `personalData`, `secConfidentiality`,
`secIntegrity`, `secAvailability`, `exposure`, `trustZone`) is read by `validate`
(`SEC001`–`SEC003`), by `align` (`ALN009`) and by `propose --from threats`. Every rule is
silent until a repository uses the property it reads.

## Consuming repositories

| Command | Does |
|---|---|
| `check --scope <element-id> [--repo <path>] [--sbom <file>]... [--datacontract <file>]... [--openapi <file>]... [--strict] [--as-of] [--json]` | Runs in a *product* repository's CI: reads its dependency manifests (`package.json`, `pom.xml`, `requirements.txt`, `pyproject.toml` — PEP 621 and Poetry), any SBOM passed with `--sbom` (CycloneDX or SPDX JSON), any data contract passed with `--datacontract` (`manifest: datacontract`), and any OpenAPI/AsyncAPI spec passed with `--openapi` (`manifest: openapi`), and reports them against the standards its EA element claims. |

## Serving the model

| Command | Does |
|---|---|
| `serve [--root]` | The approved model as a **read-only MCP server** over stdio (standard library only; MCP handshake revisions 2024-11-05 to 2025-11-25, gating `annotations`, `structuredContent` and `title` to the negotiated version). Its 30 read-only tools — `validate`, `validate_facts`, `validate_gov`, `align`, `conformance`, `correspondences`, `coverage`, `delta`, `maturity`, `doctor`, `kpi`, `trend`, `staleness`, `debt`, `roadmap`, `readiness`, `impact`, `exposure`, `query`, `diff_plateaus`, `diff_since`, `context`, `rtm`, `crud_matrix`, `interfaces`, `arb_pack`, `glossary` and the three registers — each run a report function and write nothing; the architecture description and paginated context packs for application components and capabilities are exposed as resources, plus a template for any element. Staging is never read, and every call reads the files again. The repository is the nearest directory at or above `--root` (default `$EASKILLS_ROOT`, else `$CLAUDE_PROJECT_DIR`, else cwd) holding `ea.config.yaml`. Any MCP host can run `easkills serve` (see [MULTI-HOST.md](MULTI-HOST.md)). Exits 0 when stdin closes. |

## Evaluation

| Command | Does |
|---|---|
| `score --gold <repo> [--min-f1 PCT] [--json]` | Candidate vs golden repository: precision/recall/F1 for entities, facts, elements and relationships, plus the candidate's own gates — matching gold while failing provenance verification counts as failure. Names resolve through both entity alias tables, facts are matched on the source ground they cover, a type disagreement inside one layer is half a match, an edge the candidate does not draw but its model *implies* under ArchiMate's derivation rules (DR1–DR8) is half a match, and a label-independent relationship count is reported as an ungated diagnostic. Every category also **names its items**: what gold had and the candidate missed, what the candidate has and gold does not support, and which credits were half (with the derivation rule cited) — eight per line in the terminal, all of them under `--json`. It measures **agreement with one gold repository** — a regression signal, not an absolute grade ([what that means](../eval/golden/README.md)). |

## Housekeeping

| Command | Does |
|---|---|
| `gen-schema` | Regenerates every JSON Schema under `schema/` — all sixteen, from one registry, each freshness-tested against its committed copy (the model schema derives from the oracle, so a stale one would accept what the validator rejects). |
| `oracle-info` | Oracle version, concept coverage, checksum pin status. |
| `pin-oracle` | Rewrites the SHA-256 pins — only for deliberate, reviewed oracle upgrades; never to silence `ORACLE001`. |
| `init <directory>` | Scaffolds a new architecture repository from the tooling's own `template/` -- so a plugin user, who has no clone, can start -- with `toolingVersion` in `ea.config.yaml` and the composite action in `.github/workflows/ea-gates.yml` pinned to the running release. Also writes `CODEOWNERS` for the signed zone, the approval records and the standards base, `.gitattributes` keeping sources byte-exact, and `.gitignore` keeping `facts/sources-private/` out of history. Refuses a directory that is not empty. |
| `doctor [--root]` | One line per thing that can make a gate wrong or slow: the interpreter, the runtime dependencies against `constraints.txt`, the oracle pins, the plugin's hooks, git; with `--root` also the repository's `toolingVersion` (older than required fails; newer points at the CHANGELOG's *Upgrading* sections) and its seal. Exit 1 on a failure, never on a warning. Runs whatever `toolingVersion` says -- it is how a mismatch is diagnosed. |
| `install-git-hooks [--root] [--force]` | Installs a host-agnostic git `pre-commit` hook in `<root>/.git/hooks/pre-commit` that enforces the approved-zone seal (`APR001`–`APR003`) and runs the owning gates (`validate-facts`, `validate --zone staging`, `validate-gov`) on staged changes regardless of which editor or AI agent host made them. Never overwrites a foreign hook without `--force`. |

## Exit-code contract, in one table

| Code | Meaning |
|---|---|
| 0 | Gate passed (warnings allowed unless `--strict`). |
| 1 | Error-severity findings; a repository whose `toolingVersion` is newer than the running release (every command except `doctor`, `init` and the housekeeping ones refuses it by name); a `doctor` failure; `review` with nothing staged; a threshold gate breached (`--min-coverage`, `--min-f1`, `--strict` on `conformance`); a refusal (`compile`/`docs` on an invalid model, `promote` blocked, `kpi --snapshot` over a different record of the same date); an unknown scope/path/ref; an unreadable KPI snapshot, or a regression under `trend --strict`. |
| 2 | CLI usage error (argparse). |
