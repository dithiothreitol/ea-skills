---
name: ea-health
description: Run and interpret the model-health reports - EA debt register, staleness report, KPIs and their trend over committed snapshots, maturity assessment, roadmap, ISO 42010 conformance and correspondences, and plateau/git diffs. Use when asked how healthy, current or trustworthy the model is, whether it is getting better or worse, for an EA debt review, application rationalization, portfolio metrics, obsolescence exposure, maturity level, or a periodic (e.g. quarterly) model health check.
argument-hint: "[as-of YYYY-MM-DD]"
allowed-tools:
  - Bash(easkills conformance *)
  - Bash(easkills correspondences *)
  - Bash(easkills debt *)
  - Bash(easkills diff *)
  - Bash(easkills kpi *)
  - Bash(easkills maturity *)
  - Bash(easkills propose *)
  - Bash(easkills roadmap *)
  - Bash(easkills staleness *)
  - Bash(easkills trend *)
  - Bash(python -m easkills conformance *)
  - Bash(python -m easkills correspondences *)
  - Bash(python -m easkills debt *)
  - Bash(python -m easkills diff *)
  - Bash(python -m easkills kpi *)
  - Bash(python -m easkills maturity *)
  - Bash(python -m easkills propose *)
  - Bash(python -m easkills roadmap *)
  - Bash(python -m easkills staleness *)
  - Bash(python -m easkills trend *)
---

# Model health: debt, staleness, KPIs

```bash
easkills debt            --root <repo>   # EA-smell queries -> debt register
easkills staleness       --root <repo>   # review-age per element
easkills kpi             --root <repo>   # one-screen metrics
easkills roadmap         --root <repo>   # plateaus, gaps, and decided-but-unscheduled
easkills conformance     --root <repo>   # ISO 42010 Clause 6 checklist
easkills correspondences --root <repo>   # §6.9 cross-artifact correspondences
easkills maturity        --root <repo>   # level 1-5 per dimension, and what blocks the next
easkills diff            --root <repo> --plateau <from> <to>   # what a transition changes
easkills kpi --root <repo> --as-of <date> --snapshot           # keep today's KPIs as a dated record
easkills trend           --root <repo>   # the committed snapshots, and what regressed
easkills propose --root <repo> --from overlap --as-of <date> --dry-run  # or --from time
# each takes --json for machine-readable output and --as-of for reproducible runs
```

All of these reports read the approved zone and are deterministic given a date. None of
them gates by default (`conformance --strict` and `trend --strict` are opt-in): their job
is to make rot visible early, because repository staleness is the canonical way EA
initiatives die.

If `propose` reports that it could not write its file (a shell that may not write, as in
a sandbox), run the same command again with `--print`: it writes nothing and prints
exactly that file, in full -- do not pipe it through `head` or `tail`. Write that
output, unchanged, to the path the error named, with your file tool. Edited on the way,
it would be your text, not the generator's.

**One command per call, written out in full.** Each skill pre-approves the `easkills`
commands its own text prescribes, matched by their literal text -- so run each command
as its own Bash call, alone on its line: no `&&` chain, no pipe or redirect, no subshell
`( ... )`, no loop over subcommands, no shell variable (`$TMPDIR`, `$?`), no command
substitution. A line the permission check cannot read is put to the person, and refused
outright where nobody can answer -- which leaves the command unrun. A command the person
declined stays declined. You never need `echo $?`: the Bash tool reports a non-zero exit
code beside the output.

## Reading the debt register

Each item is a deterministic graph query, and each kind has a characteristic honest
response:

* `isolated-element` -- retire it, capture its missing relationships from sources,
  or accept that it was speculative and remove it.
* `unsupported-capability` -- either a real gap (an investment conversation, like
  the worked example's customer service) or missing modelling. Decide which; both
  are useful, but only if named.
* `hub-element` -- concentration risk; a candidate for a decision record about its
  availability and change control, not necessarily for decomposition.
* `stale-content` / `dead-standard-reference` -- feed the review queue below.
* `duplicate-name` -- merge or rename; duplicate names silently corrupt every view
  and conversation downstream.
* `split-brain-master-data` -- a `DataObject` written (`Write`/`ReadWrite`) by two or
  more `ApplicationComponent`s with no declared `systemOfRecord`; name the authoritative
  System of Record or open an ADR/board item via `ea-data`.
* `unwritten-data-object` -- a `DataObject` with typed `Read` accesses but no writing
  element; capture the missing producer/ETL or external feed via `ea-data`.
* `apm-disposition-mismatch` -- an application's TIME disposition contradicts its fit or
  lifecycle (for instance `Invest` with both `functionalFit: poor` and `technicalFit:
  poor`, or `end-of-life` with `Invest`/`Tolerate`); review and correct with the owner.
* `shared-database-integration` -- applications coupled through a shared database
  (`integrationPattern: shared-db` or `sharedDatabase: true`); record as technical debt,
  review in `interfaces`, and plan decoupling via an ADR or roadmap work package.

Three of the kinds are about the portfolio doing one job twice, and they read
differently from the rest: none of them is a defect on its face.

* `rationalization-candidate` -- a capability realized by two or more application
  components, printed with each realizer's `timeDisposition`, `lifecycle` and any
  other property the portfolio records against it.
* `overlapping-applications` -- an application pair realizing the same capabilities
  more than once. The pair is the merge conversation; the candidates above are its
  symptoms.
* `duplicate-service` -- one service name offered by *different* providers. (A
  service realizing an identically named service one layer up is idiomatic and is
  not reported; so is one component publishing two same-named services, which is a
  naming slip for `duplicate-name`.)

Redundancy is often deliberate -- resilience, data residency, a strangler running
beside what it replaces. The tooling cannot tell that from drift, so the honest
response is to record which one it is: **deliberate redundancy gets an ADR**, and
undecided overlap goes to the board (`ea-board`) or through triage
(`ea-change-triage`) as a re-architecting item. An overlap that survives two health
reviews without a record is the finding.

Debt items are worked through `ea-delta-ingest` (model corrections, as staged
proposals) or accepted explicitly in the report -- never fixed by deleting the
evidence of the problem.

## Reading the cost section

It only appears when `ea.config.yaml` carries a `costModel`. **The tool computed the
exposure, the operator priced it** -- the register prints that sentence because it is
the only honest thing to say about the number underneath it. Never present a total
without it, and never present one as an estimate the tooling produced.

* **Read the total as a floor, not a figure.** The section lists every exposure it
  could not price and every element it could not measure; both are underneath the
  total, and both mean the real number is larger. If the list is long, the useful
  output of this run is *the list*, not the sum.
* **The rates are the organisation's, and they are arguable.** When a total is
  challenged, the argument is about a rate, not about the tool -- which is the point
  of the split. Bring the rate line, not the arithmetic.
* **Movement beats level.** One total means little; the same rates run monthly show
  whether exposure is accruing or being worked off. Keep the `--json` alongside the
  KPI history.
* **Never set a rate to make a number look right.** A rate exists to be defended in
  the meeting where someone asks where it came from. If nobody can source one, leave
  it unset -- "not priced" is a true statement and a plausible guess is not.
* **`--as-of` is not optional for anything quoted.** Two of the exposures accrue
  daily; a figure without the date it was computed for cannot be reproduced or
  compared.

## Reading staleness

The report lists every element past `stalenessDays` or never reviewed, with owners
-- and each element's **demand** (how many service requests named it in scope).
The output is a *review queue grouped by owner, ordered by demand*: review what
consumers actually ask about first. Elements with zero demand and long staleness
are de-scoping candidates, not just review debt. Record outcomes by updating
`lastReviewed` (a real review, not a bump; bumping the date without looking is
worse than staleness because it forges freshness).

## Reading KPIs

Trends matter more than snapshots, so keep the snapshot: `kpi --as-of <date>
--snapshot` writes `governance-log/metrics/<date>.json`, and `trend` reads every one
committed. Take one per health check, on the check's date, and commit it with the
review -- a snapshot is a record of that day, so a second run on the same date is a
no-op and a run after the model changed is refused rather than rewriting history.
`trend` marks a metric **regressed** only where a direction is better; growth and open
dispensations are neutral on purpose. `trend --strict` turns a regression into exit 1
for a repository that wants the gate. The regressions that predict trouble:

* **evidenced share falling** -- assumptions accumulating faster than confirmation;
* **stale share rising** -- the review habit is decaying;
* **obsolescence exposure growing** -- retirements outpacing migrations (check the
  matching dispensations exist and have credible expiry dates);
* **unframed/unheld concerns** -- the documentation loop is reopening;
* **open questions ageing** (the `Questions` line, present once `facts/questions/` holds
  records) -- the oldest open question's age is how long the repository has known it does
  not know something, and an open question nobody is named to answer is never asked.

## Reading the roadmap

`roadmap` reads the Implementation & Migration layer as a plan. Three things on it
are worth a human every time:

* **Intent with no plan** -- an element decided `Migrate` or `Eliminate` that no
  plateau carries (`PLAT005`). This is the most common finding and the most
  actionable: either schedule it or stop claiming the disposition, because a
  portfolio decision nobody scheduled quietly becomes a portfolio decision nobody
  made.
* **A horizon in the past** (`PLAT006`) -- every plateau already reached. The plan
  has expired; close it or extend it, and do not let the reports keep reporting it.
* **A gap with no funding decision behind it.** The tooling cannot see budgets, but
  it can show you the gap next to the constraint or dispensation that explains why
  it is still open. If nothing explains it, that is the finding.

Use `easkills diff --root <repo> --plateau <from> <to>` to inspect exactly what enters
and leaves between two plateaus, and `easkills propose --root <repo> --from time --as-of
<date>` (or `--from overlap` for rationalization candidates) to stage `WorkPackage`
skeletons for unscheduled portfolio decisions. Use `easkills conformance` and
`easkills correspondences` to check the ISO 42010 Clause 6 loop and §6.9 cross-artifact
rules alongside the health metrics.

## Reading maturity

Five dimensions — Evidence, Governance, Documentation, Coverage, Operations — each 1–5
against thresholds written down in [`docs/CLI.md`](../../docs/CLI.md) and pinned by a
test. Read it as a description, never as a target:

* **There is no composite, and do not compute one.** Averaging the five hides which
  dimension moved, and the average is movable by whichever is cheapest — which is how a
  maturity programme ends up optimising the number instead of the practice. If somebody
  asks for one number, give them the weakest dimension and its blockers.
* **The blockers are the deliverable.** "Evidence 4/5, blocked by two assumptions" is
  work; "Evidence 4/5" is a slide. Report the named items every time.
* **Level 1 means measured, not broken.** A repository three weeks old scores 1 across
  the board and is failing nothing. Saying so protects the report from being read as an
  indictment and switched off.
* **`not measurable` is not a bad score and not a good one.** Reference coverage with no
  reference pack, ownership with no elements: the gate stays shut and the blocker says
  which apparatus is missing. Getting to the next level means *acquiring the yardstick*,
  not improving a number.
* **Compare against your own last run, not against another organisation.** The thresholds
  are this repository's, chosen to be arguable; a level here means nothing about anyone
  else's practice.
* **A level that rises without a report agreeing is a bug, not progress.** Every metric
  is read from `kpi`, `conformance`, `staleness`, `coverage`, `align` or the governance
  log. If maturity improved and none of them did, look at the maturity code.

## Reporting back

One paragraph of verdict, then the four lists that need a human: debt items with a
proposed disposition each, the review queue by owner, the KPI movements since the
last run, and anything decided but unscheduled on the roadmap. A health report that ends without owners and dates is a weather
forecast, not maintenance.
