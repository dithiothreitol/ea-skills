---
name: ea-roadmap
description: Model and govern target and transition architectures using ArchiMate Implementation and Migration elements - Plateaus with plateauDate and plateauOverrides, Gaps, WorkPackages and Deliverables. Use when asked for a transition architecture, architecture roadmap, baseline-to-target diff, plateau timeline SVG, ARB / HLD decision pack, or when resolving PLAT001-PLAT007 findings and unscheduled Migrate/Eliminate portfolio decisions.
argument-hint: "[plateau-id or work-package-id]"
allowed-tools:
  - Bash(easkills arb-pack *)
  - Bash(easkills diff *)
  - Bash(easkills propose *)
  - Bash(easkills render *)
  - Bash(easkills roadmap *)
  - Bash(easkills validate *)
  - Bash(python -m easkills arb-pack *)
  - Bash(python -m easkills diff *)
  - Bash(python -m easkills propose *)
  - Bash(python -m easkills render *)
  - Bash(python -m easkills roadmap *)
  - Bash(python -m easkills validate *)
---

# Target and transition architecture roadmaps

An architecture roadmap is not a slide deck -- it is the **Implementation & Migration**
layer of the model (`Plateau`, `Gap`, `WorkPackage`, `Deliverable`), gated by `PLAT001`–
`PLAT007` and rendered directly to a deterministic timeline SVG.

```bash
easkills roadmap --root <repo> --as-of <date>
easkills diff    --root <repo> --plateau <baseline-id> <target-id>
easkills render  --root <repo> --roadmap --zone staging
easkills propose --root <repo> --from time --as-of <date> --dry-run
easkills arb-pack --root <repo> --scope <work-package-or-element> --as-of <date>
easkills validate --root <repo> --zone staging
```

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

## Non-negotiables

1. **Every `Plateau` needs a real `plateauDate` (`PLAT001`, `PLAT003`).** Never invent a
   target date; if a migration is decided (`Migrate` or `Eliminate`) but unscheduled, keep
   it visible as `PLAT005` or stage a `WorkPackage` via `propose --from time` rather than
   fabricating a date.
2. **Plateaus hold architecture states via `Aggregation` or `Composition`.** Do not copy
   elements into separate folders (`baseline/`, `target/`); aggregate the existing elements
   into each `Plateau`, and record property transitions (such as `hosting: managed cloud`,
   `lifecycle: active`, `timeDisposition: Invest`) in `plateauOverrides` on the target
   `Plateau`.
3. **Every `Gap` connects to at least one `Plateau` (`PLAT004`) and is closed by a
   `WorkPackage` or `Deliverable`.**
4. **Never keep an expired horizon (`PLAT006`).** Once every plateau date is in the past,
   either close the completed transition or author the next target plateau.
5. **Write to `model/staging/` and validate.** Human sign-off via `ea-approve` moves
   changes to `approved/`.

## Method

1. **Inspect current roadmap and unscheduled intent:** run `easkills roadmap --root <repo>
   --as-of <date>` to see plateaus in date order, open gaps, and `Migrate`/`Eliminate`
   applications no plateau carries (`PLAT005`).
2. **Turn unscheduled portfolio decisions into work packages:** run `easkills propose
   --root <repo> --from time --as-of <date> --dry-run` to draft `WorkPackage` skeletons
   ordered by blast radius, then supply the human prose, owner, review date and
   realization edges.
3. **Model Baseline, Transition and Target `Plateau` elements** in `model/staging/roadmap.yaml`
   (or the repository's migration file):
   * Connect plateaus in sequence with `Triggering` (never colliding on the same date,
     `PLAT002`).
   * Aggregate the elements present in each state (`Plateau --Aggregation--> Element`), and
     add `plateauOverrides` where an element's properties (`hosting`, `lifecycle`,
     `timeDisposition`, `sixRDisposition`) evolve in the target state.
   * Model `Gap` elements associated with the plateaus they span and `WorkPackage` /
     `Deliverable` elements realizing the target plateau or closing the gap.
4. **Verify state deltas and render the timeline:** run `easkills diff --root <repo>
   --plateau <from> <to>` (checks enters/leaves/stays, `propertyChanges` from
   `plateauOverrides`, and gaps) and `easkills render --root <repo> --roadmap --zone
   staging` to inspect `roadmap.svg`.
5. **Prepare an ARB / HLD decision pack** for any `WorkPackage` or key component heading
   to governance review: `easkills arb-pack --root <repo> --scope <id> --zone staging
   --as-of <date>`.
6. **Run the model gate** (`easkills validate --root <repo> --zone staging`, three-repair
   cap).

## Reporting back

Report the sequence of plateaus with dates, what enters/leaves/changes properties between
baseline and target, the gaps and the work packages closing them, any remaining `PLAT005`
unscheduled intent, and the path to the generated `roadmap.svg` or ARB pack.
