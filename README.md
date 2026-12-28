<div align="center">

# ea-skills

**The full enterprise-architecture lifecycle — define, document, govern, maintain — as AI agent skills over a deterministic core. A Claude Code plugin with a read-only MCP server.**

Unstructured input in. Validated ArchiMate 3.2, generated views, ISO 42010 documentation
and living governance out. All of it in git.

[![CI](https://github.com/dithiothreitol/ea-skills/actions/workflows/ci.yml/badge.svg)](https://github.com/dithiothreitol/ea-skills/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Validation rules](https://img.shields.io/badge/validation%20rules-177-brightgreen.svg)](docs/RULES.md)
[![ArchiMate 3.2](https://img.shields.io/badge/ArchiMate-3.2-orange.svg)](oracle/NOTICE.md)
[![ISO/IEC/IEEE 42010](https://img.shields.io/badge/ISO%2FIEC%2FIEEE-42010%3A2022-lightgrey.svg)](docs/RULES.md)

[Quickstart](#quickstart) ·
[How it works](#design-principles) ·
[Tutorial](docs/GETTING-STARTED.md) ·
[Multi-host](docs/MULTI-HOST.md) ·
[CLI reference](docs/CLI.md) ·
[Rule catalogue](docs/RULES.md) ·
[Design & research](docs/BLUEPRINT.md) ·
[Contributing](CONTRIBUTING.md)

</div>

---

> **The model supplies judgement. The tooling supplies proof.**
> Anything a language model asserts about ArchiMate semantics, or about what a source
> document says, is checked by code against vendored primary-source data before it can
> enter the repository.

That inverts the usual arrangement, and it is deliberate. The research this design is
built on ([full grounding](docs/BLUEPRINT.md)) found three failure modes, and each one
gets a mechanical answer rather than a hope:

| Documented failure mode | Mechanical answer |
|---|---|
| Relationship semantics is the **weakest measured LLM capability** on modelling tasks | Every relationship is checked against Archi's vendored, hash-pinned ArchiMate 3.2 matrix (11 569 permitted pairs) — `REL001` even tells you when your endpoints are just swapped |
| LLMs **fabricate citations** — rationales quoting sentences that do not exist | Every concept carries a verbatim quote that the validator *locates in the actual source file*, or an explicit `assumed: true` with a rationale. There is no third option |
| EA repositories **die of staleness** — content nobody owns, that nobody revisits | Ownership and review dates are mandatory in the approved zone; dispensations expire *loudly*; the staleness queue is ordered by real consumer demand |

## What it looks like

The worked example — a small fictional B2B food manufacturer — rendered by the
built-in, dependency-free SVG renderer from the same deterministic layout the
compiler uses:

<div align="center">

![Layered overview of the worked example](eval/example/docs/views/layered-overview.svg)

</div>

A clean gate, with the one declared assumption surfaced instead of buried:

```
$ python -m easkills validate --root eval/example
EA model validation -- zone 'approved' at .../eval/example
ArchiMate oracle 3.2; 20 elements, 19 relationships, 4 views

INFO    PROV006  model/approved/strategy.yaml:elements[3] [goal-shorten-lead-time]
         assumed, pending confirmation: Inferred from operational pain described in the
         interview, not stated as a goal by any stakeholder. Needs confirmation at the
         next architecture board.

0 error(s), 0 warning(s) -- PASS
```

And what a real catch looks like:

```
ERROR   REL001  model/approved/broken.yaml:relationships[1] [rel-swapped]
         Realization from BusinessProcess 'process-invoicing' to ApplicationComponent
         'app-finance' is not permitted by the ArchiMate 3.2 relationship matrix.
         Permitted here: Association, Flow, Serving, Triggering -- it is permitted in the
         opposite direction, so the endpoints are probably swapped
```

Output is colorized on interactive terminals and degrades to plain text in pipes, CI
logs and captures — colour is display, never data (`NO_COLOR` / `FORCE_COLOR`
respected).

## Quickstart

```bash
git clone https://github.com/dithiothreitol/ea-skills.git && cd ea-skills
python -m pip install -r requirements.txt

# Tour the worked example: every gate, end to end
python -m easkills validate       --root eval/example          # model gate
python -m easkills validate-facts --root eval/example          # evidence gate
python -m easkills validate-gov   --root eval/example          # governance gate
python -m easkills compile        --root eval/example          # -> ArchiMate Open Exchange XML
python -m easkills docs           --root eval/example          # -> ISO 42010 description + SVGs
python -m easkills context --root eval/example --scope app-erp-core   # agent context pack
python -m easkills impact  --root eval/example --scope app-erp-core   # blast radius of a change
python -m easkills roadmap --root eval/example                        # plateaus, gaps, unscheduled intent
```

To start your own architecture repository, `python -m easkills init <directory>` (or
`easkills init` with the plugin) and follow the
[Getting-started tutorial](docs/GETTING-STARTED.md) — from a raw interview to a validated
model, rendered views and a generated architecture description. The scaffold brings its
own CI: the gates on every push, the date-dependent rules every night, code owners on the
signed zone, all pinned to the release that wrote it.

### Use the skills from Claude Code

The repository is also a Claude Code plugin. Installing it puts the skills, an
`easkills` command and the approved-zone guard into every session, whichever
architecture repository you open:

```
/plugin marketplace add dithiothreitol/ea-skills
/plugin install ea-skills@ea-skills
```

The plugin brings the code, not the interpreter: `easkills` runs the plugin's own copy
of the tooling with the first Python 3.11+ it finds (`$EASKILLS_PYTHON`, `python3`,
`python`), which needs the three runtime dependencies installed
(`pip install pyyaml jsonschema lxml`). From a clone, `python -m easkills` is the same
command with the same arguments. While the plugin is enabled, three hooks turn the skills'
most important sentences into mechanisms. A `PreToolUse` hook refuses any write into an
architecture repository's `model/approved/` that does not go through `easkills promote` —
and puts `promote` itself to you at the moment it runs, so an instruction given earlier, or
found in a document, never signs anything off. A `PostToolUse` hook runs the gate a skill
prescribes after every write into a governed directory and hands the verdict back to the
model; a `Stop` hook runs it again before a turn ends on uncommitted governed changes.
`ea-approve` is the one skill a model may not load on its own — you invoke it
(`/ea-skills:ea-approve`) when you mean to sign something off — and each skill pre-approves
only the subcommands its own instructions name.

**Already have a model?** `import` reads an ArchiMate Open Exchange export (Archi,
and most commercial tools) into `model/staging/`, and `intake-csv` turns an
application-inventory spreadsheet into a source document whose quotes stay verifiable.
Both land as *proposals*: nothing imported counts as evidence until someone vouches
for it. See [`ea-import`](skills/ea-import/SKILL.md).

## The pipeline

```mermaid
flowchart LR
    SRC["facts/sources/<br/>interviews, exports,<br/>documents"]
    FACTS["fact register<br/>verbatim quotes,<br/>mechanically verified"]
    STAGING["model/staging/<br/>machine proposals"]
    APPROVED["model/approved/<br/>human-signed"]
    XML["ArchiMate<br/>Open Exchange XML"]
    DOCS["ISO 42010 description<br/>+ SVG views"]
    PACKS["agent context packs"]
    GOV["governance log<br/>standards · decisions ·<br/>waivers · services"]

    SRC -- "ea-intake<br/>chunk / extract / verify" --> FACTS
    FACTS -- "ea-capability-map<br/>ea-model" --> STAGING
    STAGING -- "promote gate<br/>(human sign-off)" --> APPROVED
    APPROVED -- compile --> XML
    APPROVED -- "docs / render" --> DOCS
    APPROVED -- context --> PACKS
    GOV <-->|"requests · delta ·<br/>compliance · waivers"| APPROVED
```

Every arrow is a deterministic command with an exit-code contract, and every stage is
driven by one of the **28 [agent skills](skills/)** — from `ea-intake` through
`ea-approve` to `ea-board`. The orchestrator (`ea-run`) routes requests catalog-first
and keeps the stage order honest.

| Stage | Skills | Deterministic gate |
|---|---|---|
| Ingest | `ea-intake`, `ea-delta-ingest`, `ea-import`, `ea-data` | `validate-facts`, `coverage --min-coverage`; `intake-csv`, `intake-doc`, `intake-datacontract`, `intake-api` and `intake-bpmn` make spreadsheets, Office/PDF, ODCS/dbt/DDL, OpenAPI/AsyncAPI and BPMN 2.0 XML citable; `delta --saas-export` flags Shadow IT; `import` lands in staging, all `assumed` |
| Model | `ea-capability-map`, `ea-model`, `ea-data`, `ea-roadmap`, `ea-validate` | `validate` (staging as overlay; `REL001`–`REL006`), `crud-matrix`, `interfaces`, `render --roadmap`, `arb-pack`, 3-repair cap |
| Publish | `ea-approve` | `review` — every staged claim beside its evidence, weakest first; `promote --approved-by --as-of` — the only write path into `approved/`, writing the approval record that seals what it moved (`APR*`) |
| Document | `ea-stakeholders`, `ea-views`, `ea-docs` | `docs`, `render`, `portal` (zero-CDN interactive offline HTML portal), ISO loop rules, freshness CI check; `rtm` and `glossary` derive the traceability matrix and the glossary, as CSV for a spreadsheet when asked; `export` writes views as PlantUML (ArchiMate notation) or Mermaid; `render --heatmap` colours any view by a property |
| Govern | `ea-standards-base`, `ea-dispensation`, `ea-adr`, `ea-compliance`, `ea-service` | `validate-gov` — expiry and SLA are enforced, not filed |
| Maintain | `ea-health`, `ea-change-triage`, `ea-board`, `ea-context` | `kpi`, `debt`, `staleness`, `conformance`, `correspondences`, `roadmap`, `delta`, `context`, `impact`; `kpi --snapshot` commits the KPIs as a dated record and `trend` names what regressed; `diff` says what a plateau changes or what changed since a commit; `query` answers the questions no report was written for |
| Serve | `ea-context` | `serve` — the approved model as a read-only MCP server, registered by the plugin: the reports as tools, the architecture description and context packs as resources, nothing that writes |
| Assess | `ea-model`, `ea-capability-map`, `ea-align` | `readiness` — the per-layer definition of done, every checkpoint naming its elements; `align --strict` — the model against a hash-pinned reference architecture, every unmapped node a named gap and every exclusion a recorded decision |
| Propose | `ea-align`, `ea-adr` | `propose --from align\|readiness\|overlap\|time\|coverage\|threats\|ai-act` — findings become staging skeletons with derived ids; the prose, the owner and the review date stay human, and the gate enforces it. Refuses rather than emitting anything the gate would reject |
| Secure | `ea-security` | `validate` reads the security vocabulary (`SEC*`: public elements holding restricted data, trust-boundary crossings, personal data outside the GDPR scope) and only where a repository uses it; `exposure` walks what an attacker holding a public element could reach; `propose --from threats` writes an assessment per boundary crossing; `align` against NIST SP 800-53 or SP 800-207 names high-rated systems no control anchors (`ALN009`); `check --sbom` reads CycloneDX and SPDX |
| Comply | `ea-regulatory`, `ea-ai-governance` | `dora-register`, `ai-act-register` and `gdpr-register` — the Register of Information, the AI system inventory and the GDPR Art. 30 record of processing from the approved model, each naming the fields it could not fill; `dora-register --format its-csv` writes one pre-filled worksheet per ITS template, every empty column named; `propose --from ai-act` writes a fundamental-rights impact assessment skeleton; every register and the architecture description render in English or Polish (`--lang pl`); control gaps ride `align` as `ALN004` |
| Consume | `ea-check` | `check --scope` inside a product repo — standards lifecycle vs declared dependencies |
| Evaluate | `ea-eval` | `score --min-f1` against the [golden set](eval/golden/); the score names every unmatched item, and relationships the model only *implies* count as half a match via ArchiMate's derivation rules |

## Design principles

**Authoring format is fragmented YAML** (`model/<zone>/*.yaml`), so git diffs stay
reviewable at concept level. Open Exchange XML is a build artifact, never hand-edited.
Identifiers are author-supplied stable slugs, so re-running a pipeline produces a
reviewable diff rather than a rewrite.

**Two zones, one write path.** `staging/` holds machine proposals; `approved/` holds
human-signed content. Staging validates as an *overlay* on approved (a proposal may
reference approved elements; re-using an id proposes an update), so skills model the
delta rather than copying the world. The only way into `approved` is
`python -m easkills promote`, whose gate validates the merged result by approved-zone
standards — ownership and review dates, advisory while drafting, block there. The move
writes an approval record carrying the digest of every file it moved, and the model gate
checks the approved zone against the records from then on: approved content that changes
by any other route fails it. The git commit of the move is who signed. With the plugin enabled, the rule is a
mechanism and not only a sentence: a hook refuses writes into `approved/` by any other
route — exactly for the file-editing tools, by pattern for shell commands — and asks the
person before `promote` itself runs.

**The skills are measured, not just the tooling.** Prose cannot be executed by pytest, so
the product used to be the untested half. `eval/harness/` now runs the skills against the
golden set with an API key — a blind scratch repository, the pipeline the prose describes,
three runs per case because the spread is the honest part — and scores the result; a second
harness checks that the governance skills produce records satisfying their own rules. Seven
of the 28 skills are measured that way -- three scored against gold, four checked by
contract -- and [the coverage page](docs/SKILL-COVERAGE.md) says exactly which, including
the one nothing mechanical covers. A real host is measured as well (`claude plugin eval`,
`evals/`). The first baseline paid for the harness the same day by exposing three prose
defects invisible to reading.

**Intake comes first and is measured.** `ea-intake` extracts a **fact register**
(`facts/register/*.yaml`) from raw sources chunk by chunk: atomic statements, each with
a verbatim quote the validator locates mechanically, plus an entity table
(`facts/entities.yaml`) so "the portal" and "Order Portal" stay one thing. Facts have
no `assumed` escape hatch — what the sources do not say becomes a clarification
question, and the coverage report lists every source statement no fact cites, with
line numbers, so "we ingested everything" is a checked claim rather than a felt one.

**Every model concept is evidenced or declared.** Each element and relationship carries
`provenance` — a source file plus verbatim quote which the validator locates in the
actual file, or a reference to a fact whose quotes are re-verified transitively — or
`assumed: true` with a rationale, which surfaces as an open question. There is no
third option, and no way to quietly invent an element.

```yaml
elements:
  - id: app-erp-core
    type: ApplicationComponent
    name: ERP Core
    owner: finance-systems@aurorafoods.example
    lastReviewed: 2026-06-30
    properties:
      timeDisposition: Tolerate     # portfolio views come free, not from re-modelling
      lifecycle: active
    provenance:
      - file: facts/sources/interview-operations-2026-07-15.md
        quote: The ERP core holds the master order records and does the invoicing
```

**The motivation layer binds, mechanically.** Requirements, constraints, principles
and goals carry an `appliesTo` selector naming the elements they bind; the validator
checks every binding resolves and that selectors stay on motivation elements.

**Views declare content, not geometry — and a purpose.** A view lists which elements
to show and which declared stakeholder concerns it frames (ISO 42010's loop:
stakeholder ↔ concern ↔ view, closed by the `ISO*` rules). The compiler computes a
deterministic layered layout; the renderer draws the same layout as dependency-free,
byte-stable SVG. Neither a person nor a model hand-places coordinates, so diffs stay
about architecture.

**Governance is records + gates + diffs, git-native.** Standards live one per file
with a lifecycle; an element referencing a retired standard is an *error* unless an
open dispensation covers it — and dispensations carry a schema-mandatory expiry that
turns into an error the day it passes, so exceptions stay governed instead of silent.
Decisions are MADR-shaped with mandatory rationale (ISO 42010 §6.10); compliance
verdicts use TOGAF's six levels, and a non-conformant verdict with no follow-up is
flagged. The git commit of any record is its audit trail.

**EA runs as a service, and demand steers maintenance.** The catalog (`services/`)
defines what EA provides — every offering with a named owner, a fulfilment path and an
SLA in days, schema-mandatory. The demand ledger (`governance-log/requests/`) records
who asked for what: fulfilment must point at the deliverable, refusals need a written
reason, and an open request past its SLA lands in KPI as a breach. Demand feeds back:
the staleness review queue orders by how often consumers actually ask about an
element, and never-requested content is named a de-scoping candidate — architecture
grows on demand, and rots only where nobody is looking anyway.

**The model governs agents, not just people.** `python -m easkills context --scope
<system>` produces a scoped extract for coding agents in downstream repos: binding
requirements via `appliesTo`, standards with lifecycle and waivers, applicable
decisions, integration neighbours — opened by a mandatory freshness label, because a
stale model served as binding constraints carries false authority.

**Documentation is generated, committed, and provably fresh.** `python -m easkills
docs` produces the architecture description (Clause 6 shape: stakeholders → concerns
→ views, plus portfolio TIME quadrants, capability support and every open assumption)
from `model/approved/` only. Output is deterministic — the "as of" date is the newest
`lastReviewed` in the model, not the wall clock — so the generated files are committed
and CI fails when they go stale.

**"Is this layer done?" is measured against two yardsticks, not a feeling.** `coverage`
answers *did we model what we were told*; `align` answers *did we model what a business
like this has* — against a **reference architecture** in `reference/<name>/`: a
hash-pinned taxonomy plus a human-authored mapping. Every node comes back `covered`,
`partial`, a **named gap**, or `out-of-scope` *with a mandatory rationale*, because a gap
somebody decided about and a gap nobody noticed must not look the same. Coverage claims
resting on staging proposals do not count, exclusions inherit down a branch while
coverage claims never do, and a pack whose pins do not verify is refused rather than
read. Licensed reference models (BIAN, APQC PCF, eTOM) stay in the adopter's repository
under the adopter's licence — this repository ships the mechanism and only
[openly licensed content](references/).

**The tool computes the exposure, the operator prices it.** Debt is measurable — element-days
past the staleness threshold, dispensation-days open, elements on retired standards,
unrealized capabilities, surplus realizers. What any of that is *worth* is not, so nothing
here guesses: unit rates live in the adopter's `ea.config.yaml`, and with none configured
`debt` prints exposure exactly as it did before the feature existed. When a total is
printed it names what it left out — exposures with no rate, elements with no review date —
because a partial total that looks complete is the number that reaches a slide.

**The oracle is vendored and hash-pinned.** Semantic rules come from Archi's
`relationships.xml` (the ArchiMate 3.2 permitted-relationship matrix) and the Open
Group exchange schemas — not from rules typed from memory, and genuinely not fetched
at runtime: schema building runs with the network disabled at parser level, and a test
proves it. See [`oracle/NOTICE.md`](oracle/NOTICE.md). The JSON Schema for the DSL is
*generated* from the same oracle, so the authoring format cannot drift from the
validator.

## Standards position

| Concern | What is used | How |
|---|---|---|
| Notation | **ArchiMate 3.2** | Primary. Enforced from the machine-readable matrix, exported as Open Group Model Exchange XML. ArchiMate 4 (April 2026) is tracked, not adopted: no vendorable version 4 relationship table exists yet, and a version 4 exchange file is refused by name rather than misread ([AD-11](docs/BLUEPRINT.md)). |
| Architecture description | **ISO/IEC/IEEE 42010:2022** | Documentation structure and conformance checking: stakeholders, concerns, viewpoints, views, decisions with rationale, and §6.9 correspondences derived from the records that declare them — never authored twice. |
| Method and governance | **TOGAF 10** | Used as vocabulary and for governance mechanics (conformance levels, dispensations with expiry, Phase H change classes) — *not* as a process to march through. |
| Detail design | **UML** | Secondary, where ArchiMate is too coarse (sequences, deployment). |
| Decisions | **MADR** | Architecture decision records in the governance log. |

On TOGAF specifically: the empirical case-study literature finds that even
self-described TOGAF practices do not follow the ADM or use the Content Framework, and
that the single most-used EA artifact in practice — the business capability map — is
not in TOGAF's content metamodel at all. So this repository targets the artifact set
practitioners are documented to actually use (capability map first, then landscapes,
inventories, roadmaps, principles, standards, solution overviews, decision records)
and implements TOGAF where it is genuinely strong: governance mechanics.

## How it compares

There is no shortage of adjacent work: Claude skills that advise on TOGAF, MCP servers
that manipulate Archi models, tools that lint architecture-as-code in bespoke YAML,
markdown-only governance frameworks, and commercial platforms with real ingestion
agents. What is not otherwise available is the *combination*:

| Capability | ea-skills | mcp-archimate | 7bots / archimate-deep-agent | Transitrix | ArcKit | Ardoq |
|---|---|---|---|---|---|---|
| Packaged as agent skills | ✓ | — (MCP server) | — (platform) | partial (plugins) | ✓ | — (SaaS; an MCP server and its own agents) |
| Unstructured-input ingestion | ✓ verified quotes (documents *and* spreadsheets) | — | ✓ | ✓ | partial | ✓ |
| Real ArchiMate model files (Open Exchange) | ✓ XSD-validated, both directions (compile + brownfield import) | ✓ | ✓ | — (custom YAML) | — (markdown) | — |
| Generated views | ✓ deterministic SVG, parts nested, connections routed | ✓ | — | ✓ own notation (SVG/PNG) | partial (Mermaid / PlantUML, no ArchiMate notation) | ✓ |
| Per-element source traceability | ✓ mechanically verified, anchoring measured | — | ✓ claimed | partial (requirements traceability) | ✓ doc-level, quoted citation markers | partial |
| Deterministic semantic validation | ✓ vendored 3.2 matrix | ✓ | — | ✓ (own rules) | — | partial |
| Standards-shaped documentation (ISO 42010) | ✓ + conformance checklist | — | — | — | — | — |
| Governance + maintenance (SIB, dispensations with expiry, debt, staleness, service catalog, agent context packs, sealed approved zone) | ✓ | — | — | partial (PR gate, compliance and gap dashboards) | partial (docs, health and conformance commands) | partial |
| Impact analysis / dependency traversal | ✓ declared propagation per relationship type | — | — | partial (compliance impact views) | partial (`impact` command) | ✓ |
| Roadmap / target-state planning | ✓ ArchiMate plateaus, gated (`PLAT*`) | — | — | — | partial (`roadmap` command, Wardley maps) | ✓ |
| Regulatory reporting (DORA Register of Information) | ✓ generated from the model, gaps named in the document, explicitly not an attestation | — | — | — | — | partial |
| Reference-architecture alignment | ✓ hash-pinned taxonomy, gap per node, exclusion needs a rationale | — | — | — | — | ✓ (content bundled) |
| Application rationalization / duplicate-functionality detection | ✓ derived from realization edges, printed with each realizer's portfolio properties; never auto-concluded | — | — | — | — | ✓ |
| Technology-debt sizing and costing | ✓ exposure derived, priced only by the operator's own rates; the total names what it left out | — | — | — | — | ✓ |

First verified against the 2026-07-29 competitive survey behind
[`docs/BLUEPRINT.md`](docs/BLUEPRINT.md); **re-checked 2026-11-11** against each project's
repository and README, and the ea-skills column reflects 0.23.0. What moved: ArcKit now
generates Mermaid and PlantUML diagrams and carries `impact`, `roadmap`, `health` and
`conformance` commands and quoted citation markers; Transitrix grew into an editor family
with text-first diagram previews, a traceability matrix, compliance and gap views and a
CLI that validates in CI; mcp-archimate is active and unchanged in kind; 7bots and
archimate-deep-agent show no activity since 2026-07-31; Ardoq, which has no public
repository, was read off its own announcements: its MCP server is generally available
and it ships agents of its own, with no Open Exchange support found. A neighbour the table does not
yet carry: `fanievh/archi-mcp-server`, an Archi plugin exposing a live model over MCP
for querying and editing. Neighbours move fast, so this table carries a standing
obligation: **re-check quarterly, and correct it when a claim stops being true** — it is
tracked as an open item below and in [BLUEPRINT §8a](docs/BLUEPRINT.md), because no
test can check a competitor's changelog. Each capability exists somewhere; the
integration is the contribution, and the governance end is where it is thinnest
elsewhere.

**If a row is wrong about your project, please open an issue and it will be corrected.**
Every `—` here means *not found in that project on the survey date*, which is a statement
about one afternoon's reading and not about the project's intent or roadmap. The dates
above are in the table so that a stale claim can be recognised as stale rather than
argued with.

## Status and roadmap

**Phases 0–9 are complete** ([the last plan](docs/PHASE9-PLAN.md); what its measurement
found is on [the coverage page](docs/SKILL-COVERAGE.md)) — see
[CHANGELOG.md](CHANGELOG.md) for the full history and
[BLUEPRINT §8a](docs/BLUEPRINT.md) for per-phase design decisions. No phase is open: the
next one starts from what 0.23.0 measured and from the first real engagement, and until
then the feature freeze of Phase 9 holds — depth before breadth.

| Phase | Scope | Status |
|---|---|---|
| 0 | Deterministic core: DSL, three-layer validator, Open Exchange compiler, oracle pinning | **done** |
| 1 | Intake: fact register with verified quotes, chunker, coverage, clarification questions | **done** |
| 2 | Modelling: capability map as spine, overlay staging, gated promotion, motivation layer | **done** |
| 3 | Documentation: ISO 42010 loop, SVG rendering, generated architecture description | **done** |
| 4 | Governance & maintenance: SIB, dispensations, ADRs, compliance, health reports, agent context packs | **done** |
| 5 | Evaluation: golden-set regression harness, capability comparison | **done** |
| 6 | Service layer: offering catalog with SLAs, demand ledger, demand-weighted maintenance | **done** |
| 7 | Reference, regulation, proposal: alignment to reference architectures, per-layer readiness, rationalization, cost, regulatory reporting, generated proposals, maturity | **done** |
| 8 | Host, analyst, security, registers, time, measurement: the plugin and its guard, document intake and question records, security vocabulary and exposure, further registers and Polish output, diff/query/serve, a host eval | **done** (0.16.0–0.21.0) |
| 9 | Enforcement, signature, adoption, evidence, views, validity: the gates run by the host, promotion put to the person, a sealed approved zone, an adopter's CI, quote folding and anchoring, scale, nesting and layout hints, two new golden cases, the measurement retaken | **done** (0.22.0–0.23.0) |

Deliberately open (decisions, not backlog): the **network facade** is half shipped on
purpose — `serve` speaks MCP over stdio to a local host, read-only, approved zone only
(the AD-10 deferral reversed in 0.20.0, because demand cannot appear for a surface that
does not exist); an HTTP transport, with the authentication and hosting it would bring,
stays deferred until the demand ledger shows someone asking for it; §6.9 correspondences to AD
elements in *another* architecture description stay underived, because nothing here can
check the far end of one; the [comparison table](#how-it-compares) above carries a quarterly
re-check obligation that nothing can automate; and the worked example carries
*scheduled* failures (a dispensation expiring 2027-06-30, a staleness horizon in
mid-2027) as maintenance rehearsals — renewing the records, not weakening the gates,
is the drill.

## Repository layout

```
easkills/        deterministic tooling (oracle, DSL, validators, compiler, renderer,
                 docgen, governance, correspondences, impact, roadmap reports,
                 reference packs and alignment, exchange importer, CSV intake,
                 context packs, scorer, CLI)
oracle/          vendored, hash-pinned rule data + NOTICE.md
references/      the open reference-model library adopters copy from (public domain /
                 public law only -- licensed models live in the adopter's repository)
schema/          JSON Schemas -- all generated, never hand-edited
skills/          the 28 agent skills (this is the product)
.claude-plugin/  plugin and marketplace manifests -- the repository root is the plugin
bin/             `easkills`, on the Bash tool's PATH while the plugin is enabled
action.yml       the composite action an architecture repository's own CI uses
constraints.txt  the runtime closure, pinned with every file's hash
hooks/           the guard (approved/ only through `promote`, which asks) and the gate hooks
evals/           `claude plugin eval` cases: host behaviour with and without the plugin
template/        scaffold to copy for a new enterprise
eval/example/    worked example, clean (doubles as the largest golden case)
eval/golden/     golden-set cases for the regression harness
eval/harness/    the skill-prose harnesses: scored runs + governance contracts (API key,
                 never in the default gate -- the only code here that reaches a network)
eval/fixtures/   negative fixtures -- every rule violated on purpose, proven by tests
tests/           pytest suite: the gates, the generators, and the claims these docs make
docs/            GETTING-STARTED, CLI reference, RULES catalogue, BLUEPRINT (design)
```

## Documentation

| Document | What it covers |
|---|---|
| [Getting started](docs/GETTING-STARTED.md) | Tutorial: from a raw interview to a validated, documented architecture |
| [Multi-host setup](docs/MULTI-HOST.md) | Using `ea-skills` from Claude Code, Antigravity, Cursor, Codex, Gemini CLI, Copilot and native Windows |
| [CLI reference](docs/CLI.md) | Every command, flag and exit-code contract |
| [Rule catalogue](docs/RULES.md) | All 177 validation rules with severities and rationale |
| [Blueprint](docs/BLUEPRINT.md) | The research-verified design: decisions, evidence, per-phase log |
| [Golden set](eval/golden/README.md) | How pipeline quality is measured |
| [Skill coverage](docs/SKILL-COVERAGE.md) | Which instrument measures which skill — including where nothing does |
| [Contributing](CONTRIBUTING.md) | Dev setup, conventions, how to add a rule or a skill |

## Contributing

Contributions are welcome — the conventions are strict but few, and every one of them
is enforced by a test rather than a review comment. Start with
[CONTRIBUTING.md](CONTRIBUTING.md); the short version:

- every new validator rule ships with a negative-fixture case, a RULES.md row and a test;
- generated artifacts (schemas, example docs) are regenerated in the same commit;
- gold's *authored* content never changes in the same commit as skill changes (its
  generated `eval/example/docs/` regenerates with the tooling — that is convention 2);
- the worked example stays at zero findings, warnings included.

```bash
python -m venv .venv && .venv/Scripts/python -m pip install -r requirements.txt
.venv/Scripts/python -m pytest tests -q          # the suite
.venv/Scripts/python -m easkills oracle-info     # oracle version + pin status
```

## License

MIT for the code and documentation authored here — see [LICENSE](LICENSE). Third-party
material distributed alongside it keeps its own terms, and [`NOTICE.md`](NOTICE.md) names
every case: the oracle vendored under `oracle/` (detail in
[`oracle/NOTICE.md`](oracle/NOTICE.md)), the openly licensed packs under
[`references/`](references/), and the standards this repository implements without
reproducing.
