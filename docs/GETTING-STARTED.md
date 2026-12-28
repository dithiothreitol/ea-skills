# Getting started: from a raw interview to a governed architecture

This tutorial walks the whole pipeline once, by hand, so you know what the agent
skills automate and what the gates enforce. It takes about twenty minutes. You need
Python ≥ 3.11 and a clone of this repository:

```bash
python -m pip install -e .
```

Throughout, `python -m easkills <cmd> --help` shows every flag, and
[CLI.md](CLI.md) is the full reference. Exit code 0 means the gate passed; 1 means
error-severity findings — the same commands are your CI.

If you work with Claude Code, install the plugin as well (`/plugin marketplace add
dithiothreitol/ea-skills`, then `/plugin install ea-skills@ea-skills`). It gives every
session the skills, an `easkills` command — the same CLI as `python -m easkills`, usable
from inside your architecture repository rather than from the clone — and three hooks: one
refuses writes into `model/approved/` by any route but `promote` and asks you before
`promote` itself runs (step 3); one runs the gate a skill prescribes after every write into
`facts/`, `model/staging/`, `standards/`, `governance-log/` or `services/`, and hands the
verdict to the agent; one runs those gates again before a turn ends on uncommitted changes
there. The last one compares the working tree with `HEAD`, which is one more reason the
repository is a git repository from its first minute.

## 0. Scaffold a repository

`init` writes a new repository from the tooling's own template, pinned to the release
that wrote it -- with the plugin installed it is `easkills init`, from a clone `python -m
easkills init`, and `cp -r template` still works:

```bash
python -m easkills init ~/my-ea && cd ~/my-ea
git init && git add -A && git commit -m "Scaffold the architecture repository"
python -m easkills install-git-hooks --root .  # enforce the seal and gates on every commit, on any host
python -m easkills doctor --root .             # one line per thing that would make a gate wrong
```

Edit `ea.config.yaml` — set the `name` and a one-paragraph `documentation` stating
what this model exists to decide. A model with no stated audience goes unused; the
ISO 42010 conformance check (6.2) will hold you to it. `toolingVersion` there is the
oldest ea-skills release that may read the repository; an older tool refuses it by name,
and `doctor` says when a newer one has changed what the gates check.

The scaffold is also the CI. `.github/workflows/ea-gates.yml` runs the model, evidence
and governance gates and the documentation freshness check on every push and pull request
(with the model diff of a pull request in its summary), and every night runs the
date-dependent rules against today, opening one issue when they fail -- so a dispensation
that expired yesterday is an issue this morning, not a surprise at the next board. It uses
the composite action from this repository at a pinned release, which installs the runtime
dependencies with their hashes (`constraints.txt`). `.github/CODEOWNERS` names who must
review a change to `model/approved/`, `governance-log/approvals/` and `standards/`: put your
board's team there and require code-owner review on `main`, and the pull request that
carries a promotion becomes its signature.

The scaffold also brings `.github/ISSUE_TEMPLATE/change_request.md`: in your repository
the issue *is* the change-request record (step 6), which is why the form asks for ids
from `model/approved/`, `standards/` and `governance-log/decisions/`.

## 1. Drop in a source and extract facts

Put raw material into `facts/sources/` — an interview transcript, a systems-inventory
export, meeting notes. **Never edit sources**; they are the evidence everything else
points into.

**Before you commit a source, decide whether it may be in git at all.** Git history is
permanent: a file committed once is in every clone, even after it is deleted. An interview
that names people, quotes opinions about colleagues or holds detail a supplier must not
see belongs in `facts/sources-private/` (the scaffold's `.gitignore` keeps it out), and
what is committed is a redacted copy made by code -- a replacement map you write, applied
mechanically, the original's digest recorded and the map not:

```bash
python -m easkills intake-redact --root . --file facts/sources-private/interview.md --map facts/sources-private/redact.yaml
```

The map is a list of `{find, replace}` pairs, applied in order; a rule that matched nothing
is reported, because a name spelled differently in the source is a name left in. Quotes are
then verified against the redacted copy like any other source.

Then split the sources into extraction chunks:

```bash
python -m easkills chunk --root .
```

Now extract facts — atomic statements, each with a **verbatim quote** — into
`facts/register/<source>.yaml`, and canonical names with aliases into
`facts/entities.yaml` (this is what the `ea-intake` skill does chunk by chunk, with a
gleaning pass):

```yaml
# facts/register/interview.yaml
facts:
  - id: fact-erp-role
    statement: The ERP core holds the master order records and performs invoicing.
    provenance:
      - file: facts/sources/interview.md
        quote: The ERP core holds the master order records and does the invoicing.
    entities: [erp-core]
```

Gate it, then measure what you missed:

```bash
python -m easkills validate-facts --root .    # every quote located in its source
python -m easkills coverage --root .          # uncited statements, with line numbers
```

A fabricated quote is an **error** (`FACT004`), not a nitpick — this stage is the
quality ceiling of everything downstream. Uncited source statements are candidate
clarification questions, not defects — and questions are records, so they do not get lost
between one report and the next:

```bash
python -m easkills propose --root . --from coverage --as-of 2026-08-04   # a skeleton per uncited statement
```

Each skeleton lands in `facts/questions/proposed-questions.yaml`, pointing at the file, the
lines and the statement's own text. Write the question and say who should answer it
(`addressedTo`), or extract the fact you missed and delete the entry. When the answer
comes, it becomes a fact like any other, and the question is closed by naming it:

```yaml
# facts/questions/interview.yaml
questions:
  - id: q-erp-release-mechanism
    question: What carries released orders from the ERP to the warehouse system?
    source:
      file: facts/sources/interview.md
      quote: It receives released orders from the ERP every few minutes.
    addressedTo: logistics-it@yourco.example
    status: answered            # open | answered | withdrawn
    raised: 2026-08-04
    answered: 2026-08-11
    answeredBy: [fact-erp-wms-interface]
```

`validate-facts` holds questions to the same discipline as facts (`QST*`): the quote is
located in its source, an answer names a real fact, a withdrawal gives a reason. `kpi`
counts what is still open and how old it is, and the architecture description lists open
questions as known unknowns.

## 2. Model — capability map first, everything as a delta

Model into `model/staging/` (never directly into `approved/`), citing facts:

```yaml
# model/staging/strategy.yaml
elements:
  - id: cap-order-management
    type: Capability
    name: Order Management
    owner: ea@yourco.example
    lastReviewed: 2026-08-04
    provenance:
      - fact: fact-erp-role
```

One concept per authored file group, so diffs stay reviewable — the applications that
realize the capability go in their own file:

```yaml
# model/staging/application.yaml
elements:
  - id: app-erp-core
    type: ApplicationComponent
    name: ERP Core
    owner: finance-systems@yourco.example
    lastReviewed: 2026-08-04
    provenance:
      - fact: fact-erp-role
relationships:
  - id: rel-erp-realizes-order-management
    type: Realization
    source: app-erp-core
    target: cap-order-management
    provenance:
      - fact: fact-erp-role
```

Build the capability map first (6–12 noun-phrase capabilities), then attach the
applications that realize them (as above), then the rest. When you believe something
the sources do not say, declare it: `assumed: true` plus a `rationale` — it will
surface as an open question instead of masquerading as fact.

```bash
python -m easkills validate --root . --zone staging
```

Staging validates as an *overlay* on approved: proposals may reference approved
elements, and re-using an id proposes an update. If `REL001` fires, read the
message — it lists what ArchiMate 3.2 permits between those two types and tells you
when your endpoints are simply swapped. Cap yourself at three fix-and-revalidate
rounds; unresolved findings are review questions, not grinding material.

## 3. Promote — the human gate

Read before you sign. The review sheet puts every staged claim beside its evidence --
each quote with its file and line, through which fact -- weakest first, opened by what the
promotion changes on disk:

```bash
python -m easkills review --root . --out review.md   # what you are about to sign
python -m easkills promote --root . --dry-run        # the gate + the plan
python -m easkills promote --root . --approved-by architecture-board@example.test --as-of 2026-08-04
git add -A && git commit -m "Approve initial capability map and application layer"
```

A promotion writes an **approval record** into `governance-log/approvals/`: who signed,
when, and the SHA-256 of every file it moved. From then on the approved zone is sealed --
`validate` checks every approved file against the records, so content that changes by any
other route (an editor, a script, a merge resolved by hand) fails the gate (`APR001`), and a
file deleted outside `promote` too (`APR003`). A repository that already has approved
content seals it once with `promote --seal-existing --approved-by <who> --as-of <date>`;
until then `validate` only says, as information, that the zone is not sealed.

With the plugin enabled, this is also the only route the host allows: its hook refuses
an agent's direct edit of an approved file, asks *you* before an agent's `promote` runs —
an instruction you gave earlier in the conversation, or a sentence in a source document,
is not you confirming now — and the `ea-approve` skill runs only when you invoke it. In a
run where nobody can answer (a headless session, CI), the promotion is refused.

The gate judges approved+staging merged **by approved-zone standards**: missing
owners or review dates block here. The commit is the approval record — promotion is
a decision a human signs, which is why the `ea-approve` skill refuses to run
unprompted.

## 4. Document — stakeholders, views, the description

Declare who the architecture is for and what they ask (`model/approved/…` via the
same staging→promote flow):

```yaml
stakeholders:
  - id: stakeholder-cio
    name: CIO
    concerns: [concern-portfolio]
concerns:
  - id: concern-portfolio
    statement: Which applications support which capability, and where is investment due?
views:
  - id: capability-realization
    name: Capability Realization
    viewpoint: Capability Map
    concerns: [concern-portfolio]
    include: [cap-order-management, app-erp-core]
```

The `ISO*` rules keep the loop closed: every concern held by someone, framed by some
view; every view answering a declared question.

A view never holds coordinates. The layout is computed -- a part is drawn inside its whole
wherever the model has the `Composition` or `Aggregation` for it, and connections run along
the gutters between rows instead of through boxes -- and three hints are yours to give:

```yaml
    layout:
      groupBy: timeDisposition   # one band per value; default: one per ArchiMate layer
      columns: 4                 # where a band wraps; default 6
      order: [app-erp-core, app-wms]   # reading order of the elements named
```

`VIEW001` reports an `order` entry the view does not include, and `VIEW002` says, as
information, when a view is past the thirty elements a reader takes in at once. Then
generate everything:

```bash
python -m easkills docs --root .      # ISO 42010 description + SVG views into docs/
python -m easkills portal --root .    # offline interactive HTML portal into build/portal/
python -m easkills compile --root .   # ArchiMate Open Exchange XML into build/
```

Open `build/model.xml` in [Archi](https://www.archimatetool.com/) (File → Import →
Model Exchange File) — the model is real interchange, not a lookalike.

## 5. Govern — standards, exceptions, decisions

```yaml
# standards/std-postgres-16.yaml
id: std-postgres-16
name: PostgreSQL 16 for relational storage
type: organisation
lifecycle: active
owner: infra@yourco.example
```

Reference it from elements (`standards: [std-postgres-16]`). Retire a standard and
every element still on it becomes an error — the honest exits are migration or a
**dispensation** with a mandatory expiry that will error the day it passes. Record
decisions as MADR files (rationale is schema-required), assessments with TOGAF's
six-level verdict, and your service catalog with SLAs:

```bash
python -m easkills validate-gov --root .
```

## 5a. Already have a model? Import it

```bash
python -m easkills intake-csv --root . --file inventory.csv   # a spreadsheet becomes a citable source
python -m easkills intake-doc --root . --file policy.pdf      # so do PDF, Word, PowerPoint and Excel files
python -m easkills intake-datacontract --root . --file orders.odcs.yaml  # ODCS, dbt, JSON Schema or SQL DDL
python -m easkills intake-api --root . --file orders-openapi.yaml        # OpenAPI 3.x / AsyncAPI 2.x-3.x
python -m easkills intake-bpmn --root . --file process.bpmn --stage      # BPMN 2.0 XML -> source + staging skeleton
python -m easkills crud-matrix --root . --zone staging        # Accessor x DataObject CRUD matrix & Systems of Record
python -m easkills interfaces --root . --zone staging         # Integration Control Document (ICD) catalog
python -m easkills arb-pack --root . --scope app-erp-core --as-of 2026-08-04  # ARB / HLD decision pack
python -m easkills import --root . --file legacy-export.xml   # Archi: File > Export > Model To Open Exchange File
python -m easkills validate --root . --zone staging           # the findings ARE the adoption backlog
```

`intake-doc` needs the optional converters (`pip install -r requirements-intake.txt`). It
keeps the document's order, headings and tables, converts every page, slide and sheet, and
says in the header what it could not read — a scanned page with no text layer, a formula
with no cached value — rather than leaving it out. Like `intake-csv`, it interprets
nothing: a slide titled "Target state" is a sentence to quote, not a plateau.

Everything lands in `model/staging/` marked `assumed` — the old tool's content is a
claim, not evidence. Owners and review dates are lifted where the export carried
them; what the 3.2 matrix forbids is reported by the gate, not silently kept.
Promote in slices (`ea-import` explains the discipline), evidence what matters
through intake, and let the rest sit visibly in staging.

## 5b. Ask whether a layer is done

Two yardsticks, and the first one is inside the model already:

```bash
python -m easkills readiness --root .                    # the approved model
python -m easkills readiness --root . --zone staging     # including what you are proposing
```

One checkpoint list per layer, each finding naming the elements that fail it: capabilities
nothing realizes *and* nothing has assessed, processes attached to neither a capability nor
a service, applications with no `lifecycle`/`timeDisposition` (invisible to every portfolio
report until they have one), services with no consumer, infrastructure serving nothing,
obligations binding nothing, and layers your fact register covers while your model does not.

**Nothing there is an error.** An unfinished layer is not a wrong model, and a layer you
have not started is printed as `empty` rather than flagged. Read it as a worklist — and
never close a checkpoint with an edge you cannot evidence, because a fabricated Realization
satisfies the report and corrupts the model. The honest way to close an unsupported
capability is to record the weakness (`properties: {assessment: weak}`, or a `Gap`
element): the gap stops being *unexamined*, which is what the checkpoint actually asks.

```bash
python -m easkills readiness --root . --strict    # a completeness claim, for CI
```

Add that gate when the report is one you would defend, not on day one.

## 5c. Measure against a reference architecture

`coverage` (step 1) answers *did we model what we were told*. It cannot answer *is this
layer done*, because the sources are not a yardstick — they are one conversation. A
**reference model** is the second yardstick: an industry blueprint's list of what a
business like yours has.

Drop one into `reference/<name>/` — a taxonomy (`model.yaml`), a `NOTICE.md` saying where
it came from and under what licence, and the pins:

```bash
mkdir -p reference/wholesale-core
$EDITOR reference/wholesale-core/model.yaml reference/wholesale-core/NOTICE.md
python -m easkills pin-reference --root . --reference wholesale-core
python -m easkills align --root .
```

Every node comes back as a **gap** at first, which is the honest starting point. You close
them by authoring `reference/<name>/mappings.yaml`: one entry per node, either naming the
local elements that answer it (`covered`, or `partial` with a note saying what is missing)
or recording that it is `out-of-scope` **with a rationale** — without one the node stays a
gap, because a silent exclusion excludes nothing (`ALN005`). That asymmetry is the whole
feature: a gap you decided about looks different from a gap nobody noticed.

```bash
python -m easkills align --root . --zone staging       # what promotion would close
python -m easkills align --root . --strict             # gaps fail: for a repo claiming completeness
python -m easkills align --root . --min-coverage 80    # or a floor, while you fill in
```

The tooling ships only openly licensed packs (`references/` in this repository — NIST CSF
2.0 and NIST AI RMF 1.0 are public domain, KNF Rekomendacja D is public law; check each
pack's NOTICE for its verification status before leaning on it). BIAN, APQC PCF, eTOM and
the rest are **licensed**: export them
from the copy your organisation holds. Never let a person or an agent type a licensed
taxonomy from memory — it is a licence problem and a fabrication problem at once, and
nobody can tell an accurate transcription from a plausible one. Judgement calls (which
reference, how coarse a mapping may be, when a gap is a business choice) are the
[`ea-align`](../skills/ea-align/SKILL.md) skill's subject.

## 5d. If you are regulated: the DORA register

Skip this if you are not. If you are an EU financial entity, tag every ICT element DORA
puts in scope — on the element, not in a list somewhere:

```yaml
properties:
  regulatoryScope: dora
  doraCriticality: critical        # critical | important | standard
  provider: PaySwitch AG
  contractRef: ctr-2023-payswitch
```

```bash
python -m easkills dora-register --root . --as-of 2026-07-30
python -m easkills dora-register --root . --as-of 2026-07-30 --out docs/dora-register.md
```

The register tabulates providers, contracts, in-scope services, the business functions
depending on them, and the open dispensations covering any of it. **It is a generator,
not an attestation** — the structure follows the shape the ESAs' technical standards ask
for, the content comes from your model, and the legal judgement belongs to whoever signs
the filing. The generated document says exactly that in its own header.

Read its **last section first**: it lists every field the register wanted and the model
did not carry, with element ids. With nothing tagged, no document is produced at all —
correct for an organisation DORA does not apply to (the worked example is a food
wholesaler, deliberately out of scope), and a warning sign for one that has simply not
tagged its estate yet. Control-framework gaps ride the reference mechanism from §5c
instead: a pack of `kind: control` nodes, an unmapped control is `ALN004`. Both are
[`ea-regulatory`](../skills/ea-regulatory/SKILL.md)'s subject.

The EU AI Act works the same way, one register over. Tag AI systems with
`regulatoryScope: ai-act` plus `aiRiskClass`, `aiRole` and (for high-risk)
`aiOversight`, then:

```bash
python -m easkills ai-act-register --root . --as-of 2026-07-30
python -m easkills ai-act-register --root . --as-of 2026-07-30 --out docs/ai-act-register.md
```

The GDPR's record of processing activities (Art. 30) works the same way. Tag each
processing activity with `gdpr` in its scope and say what the record asks:

```yaml
properties:
  regulatoryScope: dora gdpr      # alphabetical, space-joined, for more than one
  personalData: personal
  gdprPurpose: Customer due diligence at onboarding
  gdprLawfulBasis: legal-obligation     # the six Art. 6(1) bases
  gdprDataSubjects: Prospective and existing customers
  gdprRecipients: Sentinel Screening Ltd as processor
  gdprTransfer: none
  gdprRetention: Five years after the relationship ends
```

```bash
python -m easkills gdpr-register --root . --as-of 2026-07-30 --out docs/ropa.md
python -m easkills dora-register --root . --as-of 2026-07-30 --format its-csv --out build/dora-its/
python -m easkills dora-register --root . --as-of 2026-07-30 --out docs/dora-register.pl.md --lang pl
```

The record's security-measures column is derived — the requirements binding each element
and the standards it claims — so an activity nothing governs is named (`GDR004`). The ITS
export writes one pre-filled worksheet per template with every unfilled column named, for
whoever prepares the filing. Every register, and the architecture description
(`docs --lang pl`), renders in Polish; the model's own text stays in the language its
authors wrote it in.

An element in both scopes declares `regulatoryScope: ai-act dora` — the space-joined
combination in alphabetical order, still a closed enum — and appears in both registers.
AI-risk gaps ride `align --reference nist-ai-rmf-1.0`; all of it is
[`ea-ai-governance`](../skills/ea-ai-governance/SKILL.md)'s subject.

## 5e. Security architecture, in the model you already have

There is no security layer to add. Record what a security architect needs on the
elements that already exist — from evidence, never by guess:

```yaml
properties:
  exposure: public              # internal | partner | public
  trustZone: dmz                # your own label; zones are compared, never interpreted
  dataClassification: restricted   # public | internal | confidential | restricted
  personalData: personal        # none | personal | special-category
  secConfidentiality: high      # low | moderate | high (FIPS 199), also secIntegrity, secAvailability
```

`validate` then asks three questions, each silent until you use the property it reads:
is a public element holding confidential or restricted data — its own, or data it
accesses — with nothing governing it (`SEC001`); does a relationship cross trust zones
with neither end governed (`SEC002`); is personal data outside the GDPR scope (`SEC003`).
"Governed" means a requirement, constraint or principle binds the element, or it claims a
standard.

```bash
python -m easkills exposure --root .                                   # what an attacker at each public element could reach
python -m easkills propose --root . --from threats --as-of 2026-08-07  # an assessment skeleton per boundary crossing
python -m easkills align --root . --reference nist-sp-800-53-r5        # control gaps, and high-rated systems no control anchors
```

`exposure` walks a declared reach table — a consumer reaches the service it uses, an
accessor its data — and names the sensitive data, high-rated and ungoverned elements on
each path. Copy `nist-sp-800-53-r5` or `nist-sp-800-207` from `references/` to measure
control coverage; check each pack's NOTICE for its verification status first.
[`ea-security`](../skills/ea-security/SKILL.md) is the discipline.

## 5f. Turn the findings into work

Every report above ends in a list somebody has to act on. `propose` writes the *shape* of
the action into staging — and nothing else:

```bash
python -m easkills propose --root . --from align     --as-of 2026-08-07 --dry-run
python -m easkills propose --root . --from readiness --as-of 2026-08-07
python -m easkills propose --root . --from overlap   --as-of 2026-08-07
python -m easkills propose --root . --from time      --as-of 2026-08-07
python -m easkills propose --root . --from ai-act    --as-of 2026-08-07   # FRIA skeletons, Art. 27
```

A reference gap becomes a `Requirement`, an open checkpoint a `Constraint` bound to its
element, a rationalization candidate a `WorkPackage` naming its realizers, and a TIME
disposition no plateau carries a `WorkPackage` for scheduling it — ordered by blast
radius, so the change that reaches furthest is proposed first. Everything
lands `assumed: true` in `model/staging/proposed-*.yaml`, and **every documentation field
starts with `PROPOSED --`**: the tool writes ids, types and bindings, never prose. Text
that reads as authored and is not is the same defect as a fabricated quote.

Then do the human half — write the words ([`ea-align`](../skills/ea-align/SKILL.md) says
what a good requirement contains), add an owner and a review date, and promote. Until you
do, the gate keeps the stubs in staging, which is the point: generating is cheap,
vouching is not. The honest dispositions are **complete it or delete it**; leaving a stub
untouched is neither, and the next reader cannot tell that from work in progress.

Re-running is safe — ids are derived from the finding, so a second run after fixing some
of them shows the remainder and skips the rest by name. `--as-of` is required here, alone
among the commands, because this one writes a date into a file you will commit.

## 6. Operate — the loops that keep it alive

```bash
python -m easkills kpi --root .          # incl. the service/demand line
python -m easkills staleness --root .    # review queue, ordered by consumer demand
python -m easkills debt --root .         # EA-smell register, incl. rationalization candidates
python -m easkills conformance --root .  # ISO 42010 Clause 6 checklist
python -m easkills correspondences --root .   # §6.9: what relates to what, and the rule it is held to
python -m easkills roadmap --root .      # plateaus, gaps, and intent nothing schedules
python -m easkills delta --root .        # what the facts know that the model doesn't
python -m easkills maturity --root .     # level 1-5 per dimension, and what blocks the next
python -m easkills context --root . --scope <element-id>   # pack for a dev team/agent
python -m easkills rtm --root . --out rtm.csv     # requirement traceability, for a spreadsheet
python -m easkills glossary --root . --out glossary.md     # the entity table as a glossary
```

`rtm` and `glossary` are the two tables an analyst used to keep by hand. Both are joins over
what the repository already records — `appliesTo`, `Realization` edges, provenance, the
governance log, the entity table — so they are as current as the model, and the flags a
traceability row carries (`unbound`, `unrealized`, `assumed`) show a gap without anyone
having to notice an empty cell. Edit the records, never the table.

`debt` will also cost its own findings, but only once you tell it what things are worth.
Add a `costModel` block to `ea.config.yaml` (the scaffold ships it commented out) with a
currency and whichever unit rates your organisation can defend — per stale element-day,
per open dispensation-day, per element on a dead standard, per unrealized capability, per
surplus realizer. **The tool computes the exposure; you priced it.** Set only the rates
you can source: an exposure with no rate is printed as *not priced* beside the total,
which is a true statement, and a plausible guess is not. With no `costModel` the register
prints exactly what it printed before — the feature is invisible until you opt in.

When a change request arrives, do not eyeball its blast radius:

```bash
python -m easkills impact --root . --scope <element-id>              # the approved model
python -m easkills impact --root . --scope <element-id> --zone staging   # including proposals
python -m easkills render --root .                                   # views to SVG, without the full docs run
```

`impact` counts the stakeholder groups the change touches — the number TOGAF Phase H
triage turns on — and lists the decisions, obligations, waivers and consumer requests
inside the radius. It answers the arithmetic half and says so; the classification
stays a recorded judgement (`ea-change-triage`).

### Over time: snapshots, trends and what changed

`kpi` answers how the model is today. Keep the answer, and the next one has something to
be compared with:

```bash
python -m easkills kpi --root . --as-of 2026-07-30 --snapshot   # -> governance-log/metrics/2026-07-30.json
python -m easkills trend --root .                               # every committed snapshot, and what regressed
python -m easkills trend --root . --strict                      # ...as a gate: a regression fails
```

A snapshot is a record: commit it with the model it measured. Taking it again on the same
date is a no-op while the model is unchanged and a refusal once it has changed, because
the record of a past date is not rewritten. `trend` marks only metrics with a better
direction as regressions — evidence share, ownership, staleness, orphans, unheld concerns —
and leaves growth and open dispensations neutral, so nobody is rewarded for deleting
records to clear a line.

Before a board, ask what the plan changes and what changed since the last one:

```bash
python -m easkills diff --root . --plateau plateau-2026-baseline plateau-2028-wms-cloud
python -m easkills diff --root . --ref v1.4                       # the approved zone then and now
```

`--plateau` lists what enters, leaves and stays between two states of the roadmap, and the
gaps at either end. `--ref` reads the approved zone as git holds it at a commit and names
every change by field — `properties.lifecycle`, `owner`, `appliesTo` — without checking
anything out; moving a concept between files is not a change.

### Questions nobody wrote a report for

```bash
python -m easkills query --root . --type ApplicationComponent --show lifecycle --show timeDisposition
python -m easkills query --root . --where exposure=public --where dataClassification=restricted
python -m easkills query --root . --where regulatoryScope~dora      # membership: matches "dora gdpr" too
python -m easkills query --root . --from app-wms --rel appliesTo --direction in   # what binds the WMS
python -m easkills query --root . --from app-core-ledger --hops 2 --rel Serving --json q.json
```

`~` is membership in a space-joined value, which is how a combined regulatory scope must
be read; `key=` with nothing after it finds elements that lack the property.

### Diagrams elsewhere, and colour by property

```bash
python -m easkills export --root . --format mermaid --out docs/diagrams/      # GitHub renders these inline
python -m easkills export --root . --format plantuml --view layered-overview  # ArchiMate notation, to stdout
python -m easkills render --root . --heatmap lifecycle    # <view>.heatmap-lifecycle.svg beside each view
```

The export is generated from the same view definitions as the SVGs, so a diagram pasted
into a wiki or a pull request cannot drift from the model by being redrawn. A heatmap
colours each box by one property — lifecycle, TIME disposition, criticality, owner — with
a legend that counts each value and draws the elements carrying none dashed.

### The model as an MCP server

```bash
python -m easkills serve --root .     # read-only MCP server over stdio
```

With the Claude Code plugin enabled this is already registered, as `easkills`: an agent
can call `kpi`, `query`, `impact`, `diff_plateaus` or the registers as tools, and read the
architecture description or any element's context pack as a resource, without a shell.
Any other MCP host can run the same command. It reads the approved zone only and has no
tool that writes — changes still go through staging and `promote`.

Product repositories can gate on this too: `python -m easkills check --root <this repo>
--repo . --scope <element-id>` fails a team's CI when a dependency implements a retired
standard with no dispensation (`ea-check`).

New information arrives → back to step 1, scoped to what changed (`ea-delta-ingest`);
someone asks EA for something → record it in `governance-log/requests/`
(`ea-service`) and let demand steer the maintenance queue.

## Working with the agent skills

Everything above is what the 28 [agent skills](../skills/) instruct an agent to do —
with the judgement calls (what is a capability, which concern a view frames, when to
decline a request) spelled out per skill. Point your agent at this repository, start
with `ea-run` (it checks repo state and routes), and keep one rule in view: **the
gates decide, the agent proposes.** If a gate blocks, the fix is better evidence or
better modelling — never a bypass flag.

## Where to go next

- [CLI reference](CLI.md) — every command and flag
- [Rule catalogue](RULES.md) — every finding you can encounter, with rationale
- [Blueprint](BLUEPRINT.md) — why the design is the way it is, with the research
- [Golden set](../eval/golden/README.md) — how pipeline quality is measured
