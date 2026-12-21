---
name: wbs-manager
description: Manages a work breakdown structure stored as a JSON register and generates an interactive HTML dashboard from it. Use whenever the user mentions "WBS", "work breakdown", "backlog", "roadmap items", or "deliverables", or asks to create or refresh a WBS dashboard, add or edit work items, or wants analytics on deliverables, backlog health, effort estimates or sprint allocation.
---

# WBS Manager

Manages Work Breakdown Structure registers — one JSON file per project, holding the full roadmap/backlog — and generates interactive HTML dashboards on top of them.

## Requirements

Python 3. **No dependencies** — standard library only.

Examples below write `python`, which is correct on Windows; on macOS/Linux use `python3`.

## Architecture

```
TSP.1 WBS Register/
  TD.1 - WBS Register.md      <- Governance: purpose, conventions, history
  wbs-manager/                <- The skill. Source of truth for all edits
    SKILL.md                  <- This file
    requirements.txt
    scripts/
      registry.py             <- The shared JSON register format (load/save/hash)
      dates.py                <- Variable-precision schedule dates; the only place
                                 precision and variance are decided
      wbs.py                  <- The operations with rules attached
      refresh_wbs.py          <- Generates the HTML dashboard from a register
      create_wbs.py           <- Builds an empty register for a new project

Project folder/
  WBS <Project>.json                <- The register (data, source of truth)
  WBS Dashboard.html                <- Generated view, regenerated on demand
  1. Execution/WP.<ID> <Title>/     <- Support material (see below)
```

The skill lives with its tool, at `TSP.1 WBS Register/wbs-manager/` — that is the source of truth, and all edits happen there. Wherever your agent loads skills from, that location is a link into this folder, not a copy, so the two cannot drift. See TD.1 for the full lifecycle model.

## Support Material — Execution Folder

A row's support material (discovery, specification, plan, notes, inputs) lives in the project's Execution folder, one folder per piece of work keyed off the row's stable `ID`, never its `Code`. **Its conventions are Work Management's** (`work-manager`, TSP.17), the team's tool: the folder and file names, the document types, the header line, `Inputs/` and `Deliverables/`, and what each stage of the work needs by its size. Install it beside this one where a team works the rows.

This skill reads two things from them: a row's specification, found by the `ID <n>` in a document's first lines (`refined`), and where the Execution folder is.

**A project's own layout.** Where a project's folders differ from these names, its register declares the difference once, in `meta.execution`:

```json
"execution": {"folder": "../../01. Work", "inputs": "Client input", "deliverables": "Sent to client"}
```

`folder` is relative to the register's own folder. Declare only what differs; anything left out follows the standard. **Read `meta.execution` before filing anything.** The dashboard header shows the declared differences, and nothing when a project follows the standard. With `folder` declared, `refined` checks specs without being given `--execution`. The project's top level is the Artifact Register's (TSP.5) to record where the project has one, and the register takes precedence there.

## Register Schema

A register is one JSON file: a `meta` envelope plus named collections of rows. `registry.py` owns the envelope and is shared with the other register tools here: **every tool keeps a copy, and the copies are one file**, so a change to it is made here and copied to each (`project-portfolio-manager`'s smoke test fails when they differ). `meta.version` is the format a register was written in; `registry.py` refuses to read or save one newer than its `FORMAT_VERSION` (`NewerFormat`, a `SystemExit`), rather than guess at fields it doesn't know.

**A register is written only by the tools installed with it.** When the Project Register says a project has tools of its own (`Tools`) that include a `wbs.py`, this copy refuses every write to that project's register, naming the copy that writes it and how to hold the write in the portfolio's record instead (`sprint_record.py hold`). That copy writes it; a project with no tools of its own is written by this one. The Project Register is `AKOS_PROJECT_REGISTER`, else the nearest at or above the register (`project-portfolio-manager`, *Through a project's own tools*).

```json
{
  "meta": {
    "kind": "wbs-register",
    "version": 1,
    "scope": "Atlas",
    "updated": "2026-09-01T15:16:36",
    "values_hash": "sha256:ad2e...",
    "settings": {"fields": {...}, "vocabularies": {...}}
  },
  "items": [ {...} ],
  "sprints": [ {"Sprint": "S26.Q3.5", "Starts": "2026-08-30", "Ends": "2026-09-12"} ],
  "schedule_log": [ {"ID": 1, "Changed On": "2026-09-20", "Item": 42,
                     "Field": "Planned End", "From": "Mar-26", "To": "May-26",
                     "Reason": "vendor delay"} ]
}
```

- **`values_hash`** fingerprints the rows, not the file — it excludes `meta`, so reindenting is not a data change. A generated dashboard stamps the hash it was built from, which is how `registry.stale_views()` can tell you a dashboard has gone stale rather than quietly showing old numbers.
- **Rows omit their empty fields.** Do not write `null` or `""` to mean "no value"; leave the key out. `meta.settings.fields` carries the canonical field order for rendering a rectangular table.
- **`milestones` are named, dated events beside the rows** (`ID` M1…, `Title`, `Stage`, `Baseline`, `Description`, `Status`, `Comments`), reached when the rows naming them are done: operation 4d.
- **`releases` are scope commitments beside the rows** (`ID` R1…, `Title`, `Baseline`, `Description`, `Status`, `Shipped On`, `Comments`): what goes out together, decided on rows and milestones: operation 4f.
- **`team` is the core team** (`Name`, `Capacity`, `Status`, `Left On`): the names `Owner` holds and each one's default hours per sprint. Everyone else involved belongs in the stakeholder register: operation 4g.
- **`schedule_log` is why a date moved**, one row per change. Structured rather than free text, because the slip count has to be countable.
- **`sprints` is the imported calendar**, not a locally-authored one — see "Sprints" below. Absent, or empty, means the project is not run in sprints, and sprint IDs then go unvalidated rather than being rejected.
- **A register may carry extra collections** beyond `items` and `sprints` when a project has structured data that belongs with its WBS. The dashboard reads `items` only.

### The four axes

A row says four independent things, and keeping them apart is what lets deliverables be a view over the register rather than a second collection:

| Field | Question it answers | Values |
|---|---|---|
| `Type` | What **level** is this? | Deliverable / Feature / Story / Task |
| `Class` | What **kind of value** does it serve? | Product / Management / Enabler |
| `Delivers` | What **artifact** does it produce? | Tool / System / Process / Document |
| `Nature` | What is being **done**? | Build / Improve / Analyse / Fix / Maintain |

**No level is defined by duration.** Size lives in `Estimated Effort (h)`, which states it better than a level name ever could — and once tooling compresses a week of work into an afternoon, any definition resting on "fits in a sprint" stops discriminating anything.

### Estimating

**Every estimate is the effort without AI**: the hours the work would take done by hand by an experienced person. AI is the accelerator on top and is never folded into an estimate. This holds for a parent's own estimate when it is created, for its children's at the breakdown, and for work an agent will do. So the 100% rule compares like with like, and delivering several times the estimate is the accelerator showing, not a wrong estimate.

| Type | Test | Names a |
|---|---|---|
| **Deliverable** | A verifiable product, result or capability that persists after the project | noun |
| **Feature** | A named increment of a deliverable that a stakeholder would recognise and ask for | noun |
| **Story** | The smallest slice that is independently valuable **and** independently verifiable | verb |
| **Task** | A step that is not independently valuable; it only makes sense inside its story | verb |

The noun/verb column is the quickest test in practice: deliverables and features name *things*, stories and tasks name *activity*. "Renovated kitchen" against "install the cabinets"; "Calendar integration" against "enhance the sync script".

**The deliverable is the parent; work on it are children.** A tool enhanced three times has one Deliverable row and three Features beneath it, not three peer rows. **A Deliverable is finished when its purpose is met**, and reopened when later work shows it wasn't (operation 2): a closed row is reopened rather than given a sibling.

`Class` is the distinction between what the project exists to produce and what it needs in order to run. A business case or a project management plan is a real, tracked deliverable that no stakeholder wants the project *for* — PRINCE2 calls these management products, PMBOK separates product scope from project scope. `Enabler` is the third case: work that serves the product without being visible in it, such as a migration or an architectural spike.

### Collection: `items`

| Field | Required | Description |
|--------|----------|-------------|
| ID | Yes | Stable identifier — plain sequential integer, assigned once, **never reused, never changed** even if the item is reparented or `Code` is renumbered. This is what anything external references: Execution-folder names, `Parent`, `Key Dependencies`, cross-links to other registers. |
| Parent | No | The parent item's **stable `ID`**, never its `Code`. Absent on a root. This is the only place the hierarchy is stored — `Code` merely displays it. |
| Code | Yes | Hierarchical/display position (1.1, 1.2, ...). Free to renumber whenever the structure changes; **never a reference key**. |
| Title | Yes | Short descriptive name. **On a Feature, name the thing, not the work that produced it** — `Artifact Register (TSP.5)`, not `Artifact Register rebuilt AI-first as JSON, replacing the DCL`. A deliverable's title is read in a list of deliverables, where a sentence is unreadable; the detail belongs in `Description`, which is where it stays current anyway. |
| Type | Yes | Level — see the four axes above |
| Class | No | What kind of value the row serves. Defaults to `Product`. |
| Nature | No | What is being done to the thing. Defaults to `Build`. |
| Delivers | No | Artifact kind, on rows that produce one |
| Key Deliverable | No | `Y`/`N`. **Curation, not classification** — it marks what earns a line in an executive report, which is a smaller set than everything with `Class: Product`. Valid only on `Deliverable` and `Feature` rows, since a Story or Task names activity and activity cannot be reported as a deliverable. |
| Description | No | What needs to be done |
| Acceptance Criteria | No | How completion is verified |
| Owner | No | Who did, or does, the work: a name on the register's team. A row without one takes its nearest ancestor's, else the team's only active member (`effective_owner()`), never written. See operation 4g |
| Estimated Effort (h) | No | Hours estimate (see "Estimating" above) |
| Category | No | The project's own grouping of its work, from the register's list (`wbs.py categories`; free text without one). Set it on the deliverables: a row without one inherits its nearest categorised ancestor's. See operation 4e |
| Role | No | Who would traditionally do the row's work (*Tech lead*, *Backend engineer*), from the register's role list (`wbs.py roles`; free text without one). One per row: the role doing most of the work absorbs the rest (operation 4g). Inherited like Category. See operation 4g |
| Status | Yes | Portfolio Backlog / Funnel / Not Started / Implementing / Done / Cancelled |
| Priority | No | Must / Should / Could / Won't (MoSCoW) |
| Baseline Start / End | No | The original commitment. **Write-once** — `set` refuses to overwrite one; `rebaseline` is the verb. A parent may carry its own. |
| Planned Start / End | No | The current expectation. **Derived on any row with children** and refused there. The first value needs no reason; every later change, clearing included, needs `--reason` and appends to `schedule_log`. |
| Actual Start / End | No | What happened. Derived on a parent. `check` holds them against Status. |
| Horizon | No | `Next` / `Future` — how soon this is wanted. Not a status and not a priority: an item can be `Could` and `Next`, or `Must` and `Future`. Cleared by a real sprint or by closure; `check` enforces both. |
| Sprint Planned / Added / Ended | No | Sprint IDs from the register's `sprints` calendar (e.g. `S26.Q3.5`), and nothing else. `check` rejects an ID the calendar does not hold. |
| Sprint Carried | No | A **list** of the sprints the row was committed to again after `Sprint Planned` — spillover, or the next slice of a deliverable worked across sprints. `set --sprint-carried S --reason "…"` adds one and notes `Carried into S: …` in Comments — refused without the reason; `--sprint-carried ""` clears the list. Never repeats `Sprint Planned`. For a row with nothing done; **partly done work is split instead** (operation 4b). |
| Milestone | No | The milestone this row reaches (`M1`), one per row. Set with `set --milestone`; see operation 4d. |
| Release | No | The one release this row is in (`R1`). Also on a milestone. Refused on a row naming a milestone, whose scope is the milestone's; see operation 4f. |
| Release Out | No | A **list** of the releases this row was decided out of: `Release`, `Reason`, `On`. Also on a milestone. Written by `set --release-out --reason`, never by hand; see operation 4f. |
| Sprint Closeouts | No | A **list** of what each close-out decided for the row when it left a sprint unfinished: `Sprint`, `Outcome` (carry / land / park / drop), `Target` (carry and land), `Reason`, `On`. Written only by `closeout` (operation 4c); the sprint fields are never touched by it. |
| Key Dependencies | No | IDs of blocking items |
| Control Approach | No | How the deliverable is verified (review, functional test, ...) |
| Control Tool | No | Where that verification happens |
| Project Phase | No | PMBOK phase |
| Action Plan | No | Approach description |
| Planning Considerations | No | Assumptions, risks, constraints |
| Validation Approach | No | How the deliverable will be verified. **Optional, and not asked for:** a requirement's acceptance criteria and its closure verdict already say how it is verified and whether it was (see the Verification tab) |
| Comments | No | A log of dated entries, **newest on top**, one paragraph each — written with `wbs.py note`. A **closure note** from `set --closure` stays pinned above them (see operation 3) |

There is **no `key_deliverables` collection.** A deliverable is a row whose `Key Deliverable` is `Y`; the deliverables view filters on it and rolls progress up from descendants through `Parent`. A register still carrying that collection has not been migrated — run `wbs.py migrate`.

## Critical Design Rules

1. **The register is the source of truth; the dashboard is generated.** Never hand-edit the HTML — it is overwritten in full on every refresh.
2. **`ID` is never reused and never changed.** Renumber `Code` freely instead.
3. **Use `wbs.py` for the edits with rules attached** — claiming an ID, setting `Parent`, tagging `Key Deliverable`, anything vocabulary-bound. Reaching for `registry.py` to do those by hand bypasses the rules rather than following them. Everything else is a plain field edit: `R.load`, change the row, `R.save`, which keeps `updated` and `values_hash` correct. A new row in any collection goes in through `R.add_row(data, name, row)`, which creates the collection when it is missing: `R.rows` hands back a fresh list for a missing one, and a row appended to that list is lost.
4. **`Parent` holds a stable `ID`, never a `Code`.** The hierarchy has to survive renumbering, and `Code` is renumbered by exactly the restructuring the parenting rule invites.
5. **Deliverables are a view, not a collection.** Never reintroduce a parallel list — the link between a deliverable and the work that delivers it is `Parent`, and a second collection cannot express it.
6. **No derived values in the register** — effort rollups, counts and percentages are computed by the dashboard generator, not stored.
7. **Field order doesn't matter** in a row; `meta.settings.fields` defines display order.
8. **A refused save means someone else wrote first.** `registry.save` refuses when the register changed on disk after it was loaded (another session or a sync saved in between), and writes nothing. Reload, make the change again, and save. `force=True` is only for an overwrite the user has asked for, never a way past the refusal.

## WBS File Discovery

Before any operation, locate the right register:

1. Use `Glob` with patterns `**/*WBS*.json` and `**/WBS *.json` across connected folders
2. Confirm `meta.kind == "wbs-register"` — the same folder may hold a RAID or Artifact register
3. Single match → use directly
4. Multiple matches → narrow by project name from the user's prompt, or ask
5. No matches → offer to create one with `create_wbs.py`

## Operations

### 1. Read / overview
```python
import sys; sys.path.insert(0, "<skill-path>/scripts")
import registry as R

data = R.load(path)
items = R.rows(data, "items")
```

### 2. Add items

```bash
python <skill-path>/scripts/wbs.py add "<register>" "Title" --type Story --parent 37 --code 3.4
```

**Write the description to its type's shape** (`references/descriptions.md`). Open with one sentence on what the row delivers or changes. Then the type's labels, each starting a line:

- **Deliverable:** Purpose, Not.
- **Feature:** Value (including the outcome it serves and the measure it moves), Approach, Not, PRD.
- **Story:** Problem, Approach.
- **Analyse:** Question, Decides.
- **Fix:** Symptom, Cause.
- **Task:** one line.

Keep it to about 80 words (100 for a Deliverable or Feature). It's the row's current state: history goes in a titled note, and nothing another field holds goes in. When scope changes, rewrite the description and note the change. Added without a description, a row prints its shape.

Claims the next ID, refuses a `Parent` that does not exist or would close a cycle, holds every vocabulary field to the register's own vocabulary, and keeps `Key Deliverable` off rows that cannot carry it. Defaults: Status `Portfolio Backlog`, Type `Story`, Nature `Build`. Choose `Code` as the hierarchical position; it is display only. Omit fields that have no value rather than writing empty strings. Then **refresh the dashboard** (operation 5).

**Placing an open row under a parent asks what the work means**, on `add --parent` and on `set --parent` alike. Ask the user; never pick the answer.

- **Under a closed parent** (Done or Cancelled) it is refused. Either the parent did not deliver its outcome: `--reopen-parent "<why>"` reopens it and every closed row above it up to the first open one (Implementing, `Actual End` and `Sprint Ended` cleared, a `Reopened` note below the closure note). Or it did, and the row is filed elsewhere, under the open row the refusal names. A closed row goes under a closed parent with no question.
- **Under a parent committed to the running sprint**, a row naming no sprint of its own is refused until it says whether it is in the sprint. A commitment to a parent does not commit everything filed under it: part of a breakdown is often left for later.

  ```bash
  python <skill-path>/scripts/wbs.py add "<register>" "Title" --parent 37 --in-sprint      # part of 37's committed work: Sprint Planned
  python <skill-path>/scripts/wbs.py add "<register>" "Title" --parent 37 --pulled-in "displaces nothing"   # new work taken on now
  python <skill-path>/scripts/wbs.py add "<register>" "Title" --parent 37 --later          # not this sprint
  ```

- **Any new child may widen its parent.** Only the user can tell whether it delivers part of what the parent's description and acceptance criteria already say. Unless the answer was `--in-sprint`, the tool reminds you: if it widens the parent, rewrite the parent's description and acceptance criteria and note it (`note --title "Scope widened"`).

### 3. Edit items

```bash
python <skill-path>/scripts/wbs.py set "<register>" --id 42 --status Done --nature Improve
```

Find rows by `ID`, never `Code`. Pass `--field ""` to clear a field. Then **refresh the dashboard** (operation 5).

**Closing a row takes a closure note.** Moving a row to `Done` or `Cancelled` is refused without `--closure`, the way moving a planned date is refused without `--reason`:

```bash
python <skill-path>/scripts/wbs.py set "<register>" --id 42 --status Done \
  --closure "What happened: <what was delivered>. AC: (1) <criterion> - met. (2) <criterion> - partial: <why>, <where the rest went>. Follow-up: <task or row, or none>."
```

It goes at the **top** of `Comments` as `Closure 2026-Sep-26 (Done): …` — newest first, the order a TD's version history keeps, because a closed row is read for how it ended. The convention:

- **What happened** — what was actually delivered, in a sentence or two. Evidence where there is some: a commit, a record, a TD version.
- **AC** — each acceptance criterion by number: met, partial or not met. **Any gap says why**, and where the missing part went.
- **Follow-up** — the task or row that picks up anything left over, by stable `ID`. `none` is an answer.
- For `Cancelled`: why it was dropped, and where anything it held went.

If the work was also tracked as a task, its closure comment can say the same — but a task's comment goes out of view once the task is completed, and the row is what gets read afterwards. Only the transition asks: correcting a date on a row that is already closed needs no new note, and `--closure` on a row that is not closing is refused.

**Reopening a closed row asks why, the way closing it asks what happened.** Moving a `Done` or `Cancelled` row back to an open status is refused without `--reopen "<why>"`. With it, the row's `Actual End` and `Sprint Ended` are cleared, so the roadmap and the sprint metrics stop counting it finished, and a `Reopened` note records why. The closure note stays; closing again adds a second one above it. `Done` to `Cancelled` is not a reopen.

```bash
python <skill-path>/scripts/wbs.py set "<register>" --id 42 --status Implementing --reopen "AC 2 failed in real use"
```

**Every other entry in `Comments` goes through `note`:**

```bash
python <skill-path>/scripts/wbs.py note "<register>" --id 42 "Scope revised: was X (3h), now Y - because Z."
```

It stamps the date and puts the entry on top, **below any closure note** — a closed row is read first for how it ended, so the closure stays pinned however much is added after it. One paragraph per entry, because the blank line is what separates them. Rows written before this convention hold their entries run together in one paragraph, oldest first; they are re-cut by reading them, not by script, since the entries are woven into prose.

**Write a note to be read in a list.** Open with one sentence on what changed, then at most two or three on why. Detail belongs in the row's Execution folder, with a pointer to it. Give a note that will be looked for later a title, a few words with no colon:

```bash
python <skill-path>/scripts/wbs.py note "<register>" --id 42 --title "Scope narrowed" "Was two screens, now one: the second moved to ID 57."
```

It is stored as `2026-Nov-3 · Scope narrowed: Was two screens…`. The dashboard's card shows each entry as its own block:

- the date and a label (Closure, Note, Carried, Pulled in, Split, Outside sprint), with the title as the entry's heading;
- a long entry folded to its first line, the newest one open;
- the closure note pinned, with *What happened*, *AC* and *Follow-up* as sections and a verdict badge on each criterion;
- an `ID n` in the text linking to that card. One named with its project first (`P12 ID 41`) is another register's and stays text.

The acceptance criteria show one per line, numbered. On a closed row, each criterion shows the verdict its closure note gives it. A number starts a criterion only when it continues the sequence, so an ID in brackets inside a criterion isn't one; the Verification tab counts criteria the same way.

**Starting work the sprint never committed to asks first.** Moving a row to `Implementing` or `Done` (through `set` or `add`) is refused when the sprint running today has not committed to it: not planned or carried into it, and not pulled in already. **A row owns its sprint:** a committed parent does not commit its children, and a committed child does not commit its parent, whose own acceptance criteria can stay unmet when every child is done. It is the rule the sprint metrics count by. When a sprint means to close a parent (a goal naming a key deliverable), commit the parent at planning too; otherwise its close is asked like any other row. Ask the user which of two it is, then pass the answer:

```bash
python <skill-path>/scripts/wbs.py set "<register>" --id 58 --status Implementing --pulled-in "displaces nothing"   # or "delays <scope> 61"
python <skill-path>/scripts/wbs.py set "<register>" --id 58 --status Done --closure "..." --outside-sprint "a correction of past work"
```

`--pulled-in` sets `Sprint Added`, notes the effect on the row and prints the line for the sprint record's *Committed items*, with `Area` left for the user to fill: add it the same day (sprint-facilitator, *A pull-in states its effect*). `--outside-sprint` notes why and marks nothing. Never pick the answer: it is the user's. Other edits to an uncommitted row are not asked about.

**Where the team keeps a status board** (`status-board-manager`), follow a pull-in, a carried split or a cancellation with its *Update the board*, so the team sees the commitment the same day. Without a board there is no such step; `wbs.py` itself knows nothing of boards.

**The daily check** lists rows pulled into the running sprint that its record does not name yet. Where a Project Register holds portfolios (`project-portfolio-manager`), it reads each portfolio's planned-here members and checks them against that portfolio's records folder, so a project kept in a folder of its own is included; otherwise every WBS register under a root folder (found by `meta.kind`, so a register created mid-sprint is included), with the record found as the sprint ceremonies find theirs (`<sprint>.md`, first line `# Sprint `), or named with `--records`. It reads an item as `<scope> <ID> <title>`, `<scope> 3, 4 <title>` for several rows, or the IDs in brackets after the title. The daily loop's evening runs it:

```bash
python <skill-path>/scripts/wbs.py pullins [--portfolio <name>] [--root <folder>] [--sprint <ID>] [--records <folder>]
```


### 3b. Validate

```bash
python <skill-path>/scripts/wbs.py check "<register>"
```

Reports duplicate IDs, parents that do not exist or close cycles, vocabulary violations in every vocabulary field (Horizon and Key Deliverable included), `Key Deliverable` on rows that cannot carry it, and rows with no Type. These field rules are the ones `add` and `set` refuse an edit on, so a value a write would refuse is one `check` reports; a refused edit names every rule it breaks, not just the first.

Inside `wbs.py`, a field rule goes in `row_problems` (the one place `add`, `set` and `check` read), and a step of an edit takes `(data, row, edit, log)`: the values it reads come on the `Edit`, never from the command-line arguments, and it records on the `Log` what it changed (`change`) apart from the advice it gives (`note`).

It also holds the two time fields apart, which is what stops `Horizon` rotting into noise:

- **`Horizon` on a `Done` or `Cancelled` row** — closing the row settles how soon it was wanted.
- **`Horizon` alongside a `Sprint Planned`** — a commitment supersedes an intention.
- **A sprint ID the calendar does not hold**, in any of the three sprint fields. Silent when the register has no calendar: with nothing to check against, guessing would be worse than saying nothing.
- **A committed row still in `Portfolio Backlog` or `Funnel`** — a warning. A commitment means `Not Started`.
- **An open parent whose own estimate differs from its leaves' sum** — a warning, under the 100% rule: a parent's children make up 100% of its work, so its own estimate (made before it was broken down) is compared with theirs, never added to it. Below it, the breakdown is incomplete or leaves are unestimated; above it, the scope grew or the estimate was optimistic, and either is worth knowing. Closed parents are not checked: their difference is history, shown on the Breakdown. `add --parent` reminds you when the parent carries an estimate.

And it holds the schedule dates against reality:

- **`Actual End` set but Status is not `Done` or `Cancelled`** — two answers to whether something finished is one too many.
- **`Actual Start` set on a `Not Started`, `Portfolio Backlog` or `Funnel` row.**
- **An End before its Start**, within each of the three pairs.
- **A plan or actual stored on a parent** — a warning: it is derived at render time, so the stored value is silently ignored.
- **A `Done` row with no `Actual End`, or an `Implementing` row with no `Actual Start`** — warnings. The roadmap cannot place such a row, and this is the direction of the implication that actually rots.
- **`Sprint Planned` and `Planned End` in different periods** — also a warning. The calendar makes them comparable, and disagreement is usually a stale field rather than a mistake.
- **A closed row with no closure note** — a warning. `set` refuses that close, so one of these was closed by hand-edit. A register adopting the rule part-way sets `meta.settings.closure_notes_from` to an ISO date, and only rows closed on or after it are checked; older notes are a backfill chosen by the outcome each delivered, not a sweep.

And it holds commitments to the work they name:

- **An open row under a closed parent** — a warning: reopen the parent, or move the row (operation 2).
- **An open parent committed to a sprint with none of its children in it** — a warning. A committed parent takes its hours from its children in the sprint, so with none there the work that finishes it is not named: a refinement gap. `refined` reports the same before planning.
- **An open row carried into two or more sprints** — a warning: re-scope it, break it down, or drop it out loud. A split's rest inherits the commitment history, so a remainder pushed again is caught too.
- **An open row still in a sprint that has ended, with no closeout** — a warning: the close-out did not decide where it goes (operation 4c). Only sprints ending from 7-Nov-2026 are held to it.

**A closed-out row is no longer live in its sprint.** The rules that read a sprint field as a current commitment (Horizon alongside Sprint Planned, a committed row in Portfolio Backlog, a committed parent with no children in the sprint, Sprint Planned against Planned End) leave it alone, so a parked row can sit in Portfolio Backlog and be groomed `Next` again.

Run it before a planning ceremony and after any hand-edit.

### 4. Sprint planning
Grooming sets the horizon; planning turns it into a commitment.

- **Grooming** — `--horizon Next` for the upcoming sprint, `Future` for the one after.
- **Planning** — set `Sprint Planned` to a sprint ID the calendar holds, and **clear `Horizon` in the same edit** (`--horizon ""`). `check` will otherwise flag the row. **A commitment means `Not Started`:** committing a `Portfolio Backlog` or `Funnel` row (`--sprint-planned` or `--sprint-carried`) moves it to `Not Started` and says so, unless `--status` is passed with it. **A row already planned into an earlier sprint and not Done** keeps its `Sprint Planned`; add the new sprint with `--sprint-carried` and a `--reason` saying why it did not finish. Work committed at a planning counts to that sprint from that moment, even if it finishes before the sprint's start date.
- When an item starts: Status → `Implementing`, and `Actual Start` is stamped with it. A row the sprint did not commit to asks first: a pull-in (`Sprint Added` → current sprint) or work outside the sprint (see operation 3).
- When an item completes: Status → `Done`, `Sprint Ended` → current sprint, `Horizon` must be gone, and `Actual End` is stamped.
- Multiple items can share a sprint. After changes, **refresh the dashboard** (operation 5).

**A committed parent is legitimate** — it is the promise that the deliverable lands this sprint. It counts as an item; its hours are its children's in the sprint (see Sprint metrics), so commit the work that finishes it alongside it.

### 4b. Split partly done work

At the close-out, a committed leaf that did not finish is asked one question: was any of it delivered? **Nothing** → carry it whole (`--sprint-carried`). **Something** → split it:

```bash
python <skill-path>/scripts/wbs.py split "<register>" --id 42 --delivered 6 --sprint S26.Q4.1 \
  --closure "What happened: … AC: (1) met. (2) partial: rest in the new row." [--rest-effort 4]
```

- **The row becomes the parent of two pieces**, and keeps its ID, sprint commitment, baseline and own estimate, which the Breakdown then shows as the original (*10h → 6h + 4h*). It stays open until the rest closes.
- **The done piece** closes `Done` in `--sprint` (default: the row's latest) with the delivered hours, the closure note and the row's `Actual Start`.
- **The rest piece** is `Not Started`, with the remaining hours (default: the estimate less `--delivered`), the `Planned` dates and `Tracked Externally`.
- **Both carry the row's commitment history** (`Sprint Planned`, `Sprint Added`, `Sprint Carried`), so every sprint that committed to the work still counts it, and the delivered hours land where they were done.
- **Splitting a piece again** closes that piece with what was delivered and adds the rest beside it, under the same parent: a split cuts by sprint, not by meaning, so it adds no layer. Add layers yourself wherever they represent the work.
- Refused on a row with children (close or carry them instead), a closed row, and a row never in the sprint.
- It says what to change in the task tracker: the open task now serves the rest piece, with the hours left. The rest piece is then closed out (operation 4c) like any unfinished row, and planning carries it with `--sprint-carried`, the parent only when the deliverable is promised again.

### 4c. Close out unfinished rows

At the close-out, every row the sprint held (committed or pulled in) that did not finish gets a decision, recorded on the row:

```bash
python <skill-path>/scripts/wbs.py closeout "<register>" --id 42 --sprint S26.Q4.2 --outcome carry --reason "why it did not finish"
python <skill-path>/scripts/wbs.py closeout "<register>" --id 42 --sprint S26.Q4.2 --outcome land --target S26.Q4.5 --reason "..."
python <skill-path>/scripts/wbs.py closeout "<register>" --id 42 --sprint S26.Q4.2 --outcome park --reason "..."
python <skill-path>/scripts/wbs.py closeout "<register>" --id 42 --sprint S26.Q4.2 --outcome drop --closure "why dropped, where anything went"
```

| Outcome | Means | What it writes |
|---|---|---|
| `carry` | Wanted in the next sprint | Target = the calendar's next sprint |
| `land` | Wanted again in a named later sprint: the sprint whose planning looks at it again, not a commitment | `--target`, later than the next sprint |
| `park` | Back to the backlog, no sprint in view | Status → `Portfolio Backlog`, Horizon cleared; a leaf's `Actual Start` moves into the note |
| `drop` | Not going to be done | Status → `Cancelled`, with the closure note `--closure` gives |

Each appends to `Sprint Closeouts`, notes `Closed out of S, <outcome>: <why>` on the row, and prints the line for the record's Carryover table. The commitment history is left as it is, so the closed sprint still counts the row as committed and not delivered. Refused: no reason (no closure, for a drop); a Done or Cancelled row; a sprint the row was never in, or that has not started; a sprint the row has moved on from; a second closeout of the same sprint. Before the sprint's last day it is an **early close-out**, allowed and said so: the first decision is what tells the board the close-out began. A row closed out early and then finished in the sprint after all is simply Done there. A finished row never relabelled is closed with `set --closure`, not closed out. The row's task leaves the closed sprint in the team's tracker too.

**Planning takes the why from the closeout.** `set --sprint-carried S` with no `--reason` uses the reason of the closeout that targeted S, and says so.

```bash
python <skill-path>/scripts/wbs.py closeouts [<register>...] --sprint S26.Q4.2 [--json]   # the close-out's view
python <skill-path>/scripts/wbs.py closeouts [<register>...] --target S26.Q4.3 [--json]   # planning's view
```

`--sprint` lists the sprint's unfinished rows with their outcome, `undecided`, or what became of them before the rule (`done in`, `in`, `cancelled`), as the record's table lines. `--target` lists the open rows whose latest closeout sends them to that sprint: planning's candidates beside `Horizon Next`. With no register given, both read every WBS register under the current folder.

### 4d. Milestones and the delivery journey

A row has one end date, so a deliverable reached in stages (proven in a PoC in Feb-26, in production in Feb-27) tells only its last one. **Milestones** carry the stages. They sit beside the WBS, as PMBOK's milestone list does: a named, dated event with no effort, reached when the rows naming it are done. They are not the goals register's milestone key results, which are a different register's.

```bash
python <skill-path>/scripts/wbs.py stages "<register>" "Proven" "Pilot" "Production"   # the register's stages, in order; no names prints them
python <skill-path>/scripts/wbs.py milestone add "<register>" "Parameter management proven" --stage Proven --baseline Feb-26
python <skill-path>/scripts/wbs.py set "<register>" --id 42 --milestone M1                # the row reaches M1; '' clears
python <skill-path>/scripts/wbs.py milestones "<register>" [--json]                      # each with its derived state
python <skill-path>/scripts/wbs.py journey "<register>" --id 7 [--json]                  # a row's children by stage
python <skill-path>/scripts/wbs.py milestone set|rebaseline|note|drop "<register>" --id M1 ...
```

- **The stages are the project's own**, an ordered vocabulary that starts empty (`Proven, Pilot, Production`, or whatever its lifecycle calls them). A milestone's stage is optional; with stages set, every deliverable in the project reads on the same columns.
- **A row names one milestone**: the work that reaches it, usually one child per capability (*Proven in a PoC*, *Delivered to production*). A row that serves two stages is split.
- **A milestone is derived, never marked.** It is *reached* when every row naming it is Done, on the latest of their Actual Ends; otherwise its plan is its rows' latest planned end (an open leaf with no Planned End counts its committed sprint's end). *On plan*, *late* or *early* compares that with the baseline at the coarser precision, and an unreached milestone past its baseline is late. Closing a milestone's last row says so and asks for the evidence: `milestone note --id M1 "how it was shown"`.
- **Its baseline is written once.** `milestone set --baseline` takes only the first; `milestone rebaseline --reason` moves it and logs the move in `schedule_log`. `milestone drop --closure` abandons one.
- **A row's journey** is its direct children by the stages named beneath it (by the milestones themselves, ordered by baseline, where they have no stage). Each cell is *done* with its date, *in progress* or *planned* with its date, or *-* when that child has no part in that stage. For a deeper tree, read the journey on the Feature's card. `journey()` computes it once; the dashboard and the status report read it.
- **History is entered as it happened**: rows already done are added Done with their real `Actual End`.

`check` adds: a row naming a milestone that does not exist, and a milestone stage outside the vocabulary (errors); a live milestone no row reaches, an unreached one past its baseline, and an open row naming a dropped one (warnings). `migrate` registers the `milestones` collection, the `Milestone` field and the empty `stage` vocabulary.

The schedule dates hang off these same moments rather than forming a separate routine — see **When each date is written** below for which field belongs to which. Committing to a sprint is also when a story's **baseline** is set, and it is set once.

### 4e. Categories

A project groups its work by its own **categories**: the streams a stakeholder would recognise (*Platform*, *Reporting*, *Data*). The calendar view in the reports groups by project, then by category; the dashboard filters by it.

```bash
python <skill-path>/scripts/wbs.py categories "<register>" "Platform" "Reporting" "Data"   # the list, in order; no names prints it
python <skill-path>/scripts/wbs.py set "<register>" --id 12 --category Platform
```

- **Each project keeps its own list**; two projects need not share one. With a list, `add` and `set` refuse a value outside it and `check` flags one found; a list that drops a category still in use is refused until those rows move. Without a list, Category is free text.
- **Categorise the deliverables, and their work follows**: a row without a category takes its nearest categorised ancestor's (`effective_category()`), computed wherever it is read and never stored. A row with none above it is *Other*.
- The dashboard's detail shows a row's effective category, *(from <parent>)* when inherited, and the tree's filter shows one category with the rows above it for context.

### 4f. Releases and release scope

A **release** is what goes out together (*R1 Pilot*, *R2 General availability*). It sits beside the WBS like a milestone but answers another question: a milestone is an event the work reaches; a release is a scope decision, what is in it, what was decided out, and what nobody has decided yet.

```bash
python <skill-path>/scripts/wbs.py release add "<register>" "Pilot" --baseline Mar-27        # R1
python <skill-path>/scripts/wbs.py set "<register>" --id 42 --release R1                      # in R1
python <skill-path>/scripts/wbs.py set "<register>" --id 43 --release-out R1 --reason "…"     # Deferred
python <skill-path>/scripts/wbs.py set "<register>" --id 44 --release R2 --reason "…"         # in R1 before: Moved to R2
python <skill-path>/scripts/wbs.py milestone set "<register>" --id M1 --release R1            # the milestone's rows follow it
python <skill-path>/scripts/wbs.py scope "<register>" --release R1 [--state undecided] [--all] [--json]
python <skill-path>/scripts/wbs.py releases "<register>" [--json]                             # each with its counts
python <skill-path>/scripts/wbs.py release set|rebaseline|note|ship|drop "<register>" --id R1 ...
```

- **Two fields decide; the state is derived.** `Release` puts a row in one release; `Release Out` records it decided out of one, with a reason. For release R a row is **In**, **Moved** (out of R and in another), **Deferred** (out of R, in none) or **Undecided** (no decision). The terms are derived, never typed, and read `R1`, `R1 - Moved · R2`, `R1 - Deferred`. Only the reason is free text.
- **A milestone is the only owner of its rows' scope.** A row naming a milestone takes its scope from the milestone alone: a milestone silent about R leaves its rows Undecided, never asking their parents, and Release fields on such a row are refused. Change the milestone's scope, or the row's milestone. Any other row has its own decision, else its nearest ancestor's; a parent's release no longer speaks for a child decided out of it. `scope` says where each state comes from.
- **A move is recorded.** `--release R2` on a row in R1 needs `--reason`, records it out of R1 and notes the move; `--release R1` on a row out of R1 brings it back. Clearing needs a reason too. Every change adds a *Release scope* note.
- **Counts are over what a stakeholder recognises**: open Product Features, plus Deliverables with no Feature beneath them. `scope --all` lists every row.
- **A release ships when nothing open is In it.** `release ship` lists those rows and refuses; finish, move or defer them first. Its baseline is written once, like a milestone's: `release rebaseline --reason` moves it and logs it in `schedule_log`. `release drop --closure` abandons one.

`check` adds: a release ID out of form or repeated, a row naming an unknown release, an out with no reason, a row both in and out of one release, and Release fields on a row naming a milestone (errors); a planned release past its baseline, open rows In a shipped or dropped release, a milestone silent about the next planned release, and an Undecided Must within 14 days of the next release's baseline (warnings). `migrate` registers the `releases` collection and both fields.

The status report's *On Scope* reads the next release's counts (`reporting`), and grooming works down its Undecided rows (`sprint-facilitator`).

### 4g. Roles, the team and the people figures

A row's **Role** is who would traditionally do its work; its **Owner** is who did. Together with the estimates, which are effort without AI, they show how many roles a person plays and how far they are leveraged.

```bash
python <skill-path>/scripts/wbs.py roles "<register>" --template software             # seed an empty list: software, renovation, content, consulting, generic
python <skill-path>/scripts/wbs.py roles "<register>" "Product manager" "Tech lead" "Engineer"   # set it, in order; no names prints it
python <skill-path>/scripts/wbs.py roles "<register>" --untagged                       # open Features and Deliverables with no role
python <skill-path>/scripts/wbs.py set "<register>" --id 12 --role "Tech lead"
python <skill-path>/scripts/wbs.py team add|set|list "<register>" "Ana" [--capacity 40] [--left DATE]
python <skill-path>/scripts/wbs.py people "<register>"... --sprint S26.Q4.3 [--capacity "Ana=40" | --capacity 40] [--json]
python <skill-path>/scripts/wbs.py people "<register>"... --backlog [--json]
```

- **The role list is the register's own**, seeded from a template by project type (`references/role-templates.json`; `create_wbs.py --roles` seeds a new register) and edited from there. It is held like Category: refused outside the list, a list that drops a role in use refused, free text without a list. **Tag the deliverables and features**: a row without a role takes its nearest ancestor's (`effective_role()`), never stored. Propose roles from the work; the user validates them.
- **The team is the core team**, three to five people, listed in the register. `Owner` names one of them (`check` warns otherwise); a row without an owner takes its nearest ancestor's, else the only active member's (`effective_owner()`), so a one-person register needs no owners typed. One owner per row: whoever does most of it.
- **Granularity is kept in balance.** A row mixing roles takes the role doing most of its work, and the others' share is absorbed into it. Split a row only where the other role's part would be a Story on its own (independently valuable and verifiable) and a real share of the effort, roughly a third or more; never to make the figures exact. The figures then show each person's main kind of work, not every hour's, which is the trade for a register that stays readable.
- **`people --sprint`** gives each person's delivered hours by role, the roles played, capacity with its source, and leverage (delivered hours ÷ capacity). The hours are the ones `metrics` counts as delivered, leaves at their estimates, so they add up to the sprint's delivered hours; untagged work shows under *No role* and is named. Across registers, capacity is counted once, and two registers giving one person different defaults are refused unless the sprint's figure settles it.
- **Capacity is the hours a person has for this work in that sprint**, partial availability included, and comes from the sprint record (`--capacity`, passed by `reporting`; a bare number is a solo record's one line). The team's `Capacity` is only the fallback.
- **Leverage is sprint-level only**: a person's, across every project the sprint holds. A project view shows hours by role and never leverage, since a project's share of anyone's capacity would be an assumption.
- **`people --backlog`** gives the open work's hours by role: the team the remaining work would traditionally need.
- **A role's colour** comes from `role_colours()` (the list's order in a validated palette), so the dashboard and the reports agree.

**When they are set.** Every way a row comes into being or changes hands has one answer, and the tool holds to it:

| Trigger | Role | Owner |
|---|---|---|
| **A row is added** (a breakdown at grooming, a pull-in, an ad hoc capture, reopening a parent) | The agent proposes it with the estimate; the user validates it. Set it only where it differs from what the row would inherit: on Deliverables and Features as a rule, on a Story when its work differs. `add` says so when the new row has no role, own or inherited | One person: nothing, the fallback names them. A team: whoever will do it, if known |
| **Planning commits it** | - | A team: every committed row has an owner; ask for the ones without |
| **Work starts** (Implementing) | - | A team: refused with no owner, own or inherited, until `--owner` names one |
| **It closes** | Corrected if the work turned out to be another role's | Corrected if someone else did it: the figures credit the owner |
| **A split** | Copied to the new piece | Copied |
| **Grooming** | `roles --untagged` lists the open Features and Deliverables with none, Musts first; tag them | - |
| **The close-out** | Delivered work under *No role* is named and tagged (`sprint-facilitator`) | - |

`check` adds: a role outside the list (error); an Owner off the team, and a row in the running sprint with no role or, in a team, no owner (warnings). `migrate` registers the `team` collection and the empty `role` list.

### 5. Generate dashboard
```bash
python <skill-path>/scripts/refresh_wbs.py "<register.json>" "<output-html-path>" "<project-name>"
```
Generates a self-contained HTML file with:
- **KPI strip** — total items, implementing, done, not started, total effort (leaves only), planned sprints
- **A card's details** open from any ID: the path from the top row down to its parent above the title, each level a link, and its children listed with status and hours. Opening a card puts `#item=<ID>` in the address, so a link with it opens the dashboard at that card (**Copy link**), and the browser's Back returns to the card before. A sprint card's path is links too. A row naming a milestone shows a *Milestone* line (its stage, title and state), and a row whose children have milestones beneath them shows its **delivery journey**: the children by stage, each cell done with its date, in progress, planned, or *-* (operation 4d). Where each child names its own milestone, the Milestone lines say it all and no table is drawn.
- **Current Sprint tab** — one sprint as a board: **lanes by the deliverable each card serves**, columns To do / Doing / Done. The lane is the card's nearest `Deliverable` ancestor, else its root; a card with no parent goes in a final *No deliverable* lane, so the gap shows. Each card shows the levels between it and its lane, and a tag when it was **carried in** or **pulled in**; a committed card still in `Portfolio Backlog` or `Funnel` is flagged. A parent card shows its hours *in sprint*, its children's on the board, and the column and lane totals add leaves only. The lane header carries the deliverable's overall progress and the sprint's hours in it. A switch drops the lanes for a plain board.
  - **Which rows are in the sprint, and the header's figures, come from `wbs.py`** (`sprint_board`, `sprint_metrics`), embedded per sprint at generation. `sprint_board()` decides each card's role, lane and path once; a report that shows the sprint as a board should use it too, so a card sits in the same lane everywhere. The header therefore reads the same as `wbs.py metrics --sprint` for that sprint; never recompute them in the page.
  - **Which sprint is current is decided when the page opens**, from the calendar, like the Roadmap's Today line, so it stays right between refreshes. A picker shows any other sprint. While today's sprint has cards, the dashboard opens on this tab.
  - **Read-only**, like the rest of the dashboard: a card moves through `wbs.py set`. One project per dashboard: a sprint that spans several projects is a cross-project report's job, not the dashboard's.
  - **A card sits where it stood in the sprint shown, not where it stands today.** Done means done in that sprint. Once the close-out has begun (the first decision recorded for the sprint, even a day early) or from the sprint's last day, whichever comes first, the board adds a fourth column, **Closed out**: the cards it let go, each with a badge saying what became of them (*carried → S*, *landed → S*, *parked*, *dropped*; for sprints before the closeout rule, *done in S* or *in S*). A card dropped there stays on that board, struck through, whatever the Cancelled toggle says; a parked card raises no Portfolio Backlog flag. For a sprint held to the rule, a card still in To do or Doing is flagged *to decide* while the close-out runs and *no decision* once the sprint has ended, and a line above the board counts the close-out's progress (*3 of 8 unfinished cards decided · 5 to go*, then *Close-out complete*). Regenerate the dashboard as the close-out goes to watch it. The card's detail shows its **journey** across sprints (`S1 carried → S2 · S2 parked · S3 done`). Placement comes from `refresh_wbs.sprint_state`, from the register, never recomputed in the page.
- **Sprints tab** — the history view: every sprint with work, newest first, the running one open and older ones folded to their figures; each header is the Current Sprint strip from `wbs.py metrics`, rows grouped Committed / Carried in / Pulled in / Closed here with a link to the parent. An open sprint shows **hours delivered by person and role**: a bar per person, with hours and roles played, and no leverage (operation 4g)
- **Breakdown tab: effort rolls up bottom-up.** A parent's effort is its leaves' sum and its progress is over its leaves - never its own estimate added on top. Where a parent carries its own estimate it shows as the original one, with the difference (*est. 10h → 27h (+17h)*); unestimated leaves are counted (*2 of 7 unestimated*), never filled in.
- **Verification tab** — every requirement (Feature and Story) with the deliverable and parent it traces to, how many acceptance criteria it states, and its verification read from its closure note: *verified*, *partly met*, *not met*, *no verdict*, *open*, or *referred* (a row split from another keeps its verdict there). A gap shows where its follow-up went. Flags: committed or staged with no AC; closed with no AC verdict (since the register's `meta.settings.closure_notes_from` date, where set); partly or not met with no follow-up. This is a traceability matrix's verified column, read from the closure notes rather than kept by hand, and the drill-down behind the status report's *On Quality*.
- **Analytics tab** — committed against delivered hours per sprint with the velocity (average delivered, last three ended sprints); **delivered by role** per sprint, stacked, with the roles played over each column and a person picker for a team; the **open work by role**; then status, priority and type distributions
- **Roles and owners across the views** — a role badge on a Breakdown row that sets its own, on every sprint card and table row (dashed when inherited), and a Role filter beside Category. An inherited owner shows muted, with where it comes from. The figures come from `wbs.py` (`build_people()` over `people_figures()`), never recomputed in the page
- **Roadmap tab** — baseline, plan and actual as three bars per row, with a **zoom control** (day / month / quarter / sprint). **Slip is drawn, not listed** — a hatched band runs from where a row was promised to where it now lands, red when late and green when early, dashed at the promise and arrowed at the landing. It reads as the distance it is, costs no column, and appears on no row that never had a baseline to miss. A row that moved more than once carries the count; the full phrase is on hover.

  **Milestones head the roadmap** in a lane of their own: a hollow diamond at the baseline, a filled one at the plan or the date reached (green reached, red late), the same slip band between them, and the stage and state beside the title. A faint guide runs down the chart at each milestone's date, so the bars that met it line up against it. A dropped milestone is not drawn. Releases share the lane as squares, the same way. The **Deliverables tab** adds a *Next milestone* column once any deliverable has milestones beneath it: the first not yet reached, with its plan and state.

  **Release scope is a filter, not a tab.** Once the register has a release, Breakdown, Roadmap and Deliverables gain a release picker. Picking one shows **what is in it**: its In rows, with the rows above them for context, each with its state as a badge. A line counts the release (in with done, moved, deferred, undecided), and each figure is a filter: *undecided* is the grooming view, *all* the whole decision picture. Every count stays in the line whatever is shown, so undecided work is never out of sight. A card shows its *Release* line with where the state comes from, and a milestone's card its release. All of it comes from `wbs.py` (`build_releases()` over `release_scope()`), never recomputed in the page.

  Two things make a wide chart readable rather than just correct: **rows alternate in tone**, because the eye travels a long way from a name to its bars and a hairline rule does not survive that trip; and a dashed **Today** line marks where now falls, which is the reference every other bar is read against. That line is computed when the page opens, not when it is generated, so it stays right without a refresh.

  **A row assigned to a sprint is dated, not undated.** Where a row has no `Planned` dates of its own but names a sprint the calendar holds, the roadmap draws it across that sprint's window and marks the bar as sprint-sourced; `Sprint Added` and `Sprint Ended` do the same for actuals. An explicit date always wins. This is the one-timeline idea taken literally — without it such a row falls into the undated list while the calendar knows exactly when it runs. Zoom changes the tick density, not the geometry: once a sprint has dates, the sprint view *is* the date view at sprint granularity, which is why there is one timeline here and not two roadmap models. Dates alone do not say what is finished, so each row also carries a **status stripe** and a **progress cell**, and the view opens with one line saying how much of the planned work is done.

  **Progress is measured over leaves, by effort where there is any and by count where there is not.** Only leaves carry effort that is really theirs — adding a parent's own estimate to its children's would count the same work twice. Saying "3 of 7 items" on a row whose hours are unknown is honest; inventing hours to produce a percentage is not. **Cancelled work is excluded from both halves** — it is not work that will be done, so leaving it in the denominator would understate real progress, and the figure does not move when the cancelled toggle does.

Two conventions that run across every view:

- **Derived values look derived** — a rolled-up bar is dashed and paler than a stored one, so a parent's span is never mistaken for a commitment someone made.
- **Rows with no dates are listed, not hidden.** An undated row in a roadmap is a gap to fix, and hiding it hides the gap — the same reason an untyped row shows a red em dash rather than a blank.
- **Cancelled rows are hidden by default, with a toggle.** The status exists so a dropped item keeps the record of why, but it is noise in the common case and on a roadmap it draws bars for work that will never happen. The toggle matters as much as the default.

Save the HTML alongside the register (same folder) as `WBS Dashboard.html`.

**Always regenerate the dashboard after any data change** — the HTML is a snapshot, not a live view. `R.stale_views(path)` reports any dashboard beside the register that was built from different data; it is cheap enough to check after every edit.

### 6. Create a new WBS for a project
```bash
python <skill-path>/scripts/create_wbs.py "<output-path>.json" "<project-name>" [--roles software]
```
Builds an empty register — schema, field order and vocabularies, zero rows, an empty team. `--roles` seeds the role list from a template (operation 4g); then add the core team with `wbs.py team add`. It refuses to overwrite an existing file without `--force`.

## Status Values

| Status | Meaning |
|--------|---------|
| Portfolio Backlog | Item captured but not yet committed |
| Funnel | Being considered/evaluated — under active triage |
| Not Started | Committed but work hasn't begun |
| Implementing | Actively being worked on |
| Done | Completed |
| Cancelled | Dropped without being delivered — keep the row; `--closure` records why |

## Vocabularies

| Type (level) | Class (kind of value) |
|---|---|
| Deliverable · Feature · Story · Task | Product · Management · Enabler |

| Delivers (artifact) | Nature (what is being done) |
|---|---|
| Tool · System · Process · Document | Build · Improve · Analyse · Fix · Maintain |

| Horizon (how soon) |
|---|
| Next · Future |

Definitions for each level are in "The four axes" above. All six vocabularies live in the register's `meta.settings.vocabularies` and are enforced by `wbs.py check`.

### Migrating an older register

```bash
python <skill-path>/scripts/wbs.py migrate "<register>" [--apply]
```

Dry run unless `--apply`. Maps the old single-axis `Type` onto the three axes (`Tool` → Feature + Delivers Tool, `Improve` → Story + Nature Improve, and so on), fills `Parent` from the `Code` strings, brings the vocabularies up to date, and drops `key_deliverables` **only if it is empty** — populated rows are flagged instead, since folding them into `items` as Feature rows is a judgment call. **A register's own vocabulary values are kept**: the standard values it lacks are added and a renamed one is renamed in place, but a value the project added (a `Delivers` of its own, say) is never dropped, since every row using it would become an error. Snapshot the register first.

The mapping is a sensible default, not an oracle: `DocSection` becomes a Story, which is right for a leaf section and wrong for a top-level deliverable that happens to produce documents. Read what it did before accepting it.

## Schedule dates

Six fields — `Baseline`, `Planned` and `Actual`, each a Start and an End. They replace `Planned Release` and `Released On`, which folded into `Planned End` and `Actual End`: eight overlapping date fields would let a row hold two answers to when it shipped.

### Three forms, and precision is never invented

| You write | It means | Precision |
|---|---|---|
| `2026-Mar-12` | that day | day |
| `Mar-26` | 1–31 March 2026 | month |
| `Q1-26` | 1 Jan – 31 Mar 2026 | quarter |

**The register stores the string you typed.** Precision is derived at read time and never written back — rewriting `Q1-26` as `2026-03-31` would invent a confidence nobody has. Anything unparseable is **rejected, not coerced**: a date nobody can read is worse than a blank one, because blank is honestly unknown.

**Variance is computed at the coarser of the two precisions compared.** Baseline `Q1-26` against a plan of `2026-Mar-12` is *on plan*, not "19 days early" — the commitment was only ever quarter-accurate. Variance is then reported in that precision's own unit, never converted into a false one.

All of this lives in `scripts/dates.py`, and **only there**. The dashboard receives instants already resolved by `refresh_wbs.py`, so there is one implementation rather than a Python one and a JavaScript one drifting apart.

### When each date is written

The dates are only as good as the moment they are captured, and a field nobody is prompted for is a field nobody fills. **Status is the trigger:** an actual date and a status change are two halves of one fact, so `wbs.py set --status` stamps the matching date itself and says it did — and so does `add --status`, since adding a row is the first write of its status.

| Field | Written | At |
|---|---|---|
| `Baseline Start` / `End` | **once**, when the commitment is made | Sprint planning for a story; roadmap agreement for a deliverable. Never edited afterwards — `rebaseline` moves it and records why. |
| `Planned Start` / `End` | at refinement, and again whenever the expectation changes | Backlog grooming and sprint planning. Every later move needs `--reason` and lands in `schedule_log`. |
| `Actual Start` | when work actually begins | Status → `Implementing`. Stamped automatically. |
| `Actual End` | when the row closes | Status → `Done` or `Cancelled`, at the grooming or retro that reviews it. Stamped automatically. |

**Never move a Status without its date.** That is the whole convention, and it is enforced from both sides: `check` rejects an `Actual End` on a row that is not closed, and warns about a closed row that has no `Actual End`. The second half is the one that matters — the first stops a wrong date, the second stops a missing one, and it was a missing one that let `Next`/`Future` rot unnoticed across 18 rows.

A stamped date is today's date, which is right when you close a row as you finish it and wrong when you are recording something from last week. It is announced on every write for exactly that reason; pass `--actual-end` to correct it.

**Parents are never stamped** — their actuals are the span of their children.

### The baseline is write-once

```bash
python <skill-path>/scripts/wbs.py rebaseline "<register>" --id 42     --baseline-end Q2-26 --reason "scope grew after discovery"
```

`set` refuses to overwrite a baseline date. A baseline that can be quietly edited is not a baseline, it is just another plan — so moving one is its own verb, it requires a reason, and it records what the value was.

### Every planned move is logged

Moving or clearing a planned date requires `--reason` and appends to `schedule_log`. Setting one for the first time does not: nothing was promised before it, so there is nothing to explain, and a log of filler reasons would bury the real ones. This is the point of the whole feature: today's variance says a deliverable is late, but the log says it has moved right three times, and the second is the more useful signal. The **slip count** is how many log entries moved `Planned End` later.

### Parents derive, leaves carry

`Planned` and `Actual` on a row with children are the span of its descendants, computed at render time and never stored; `wbs.py` refuses to set them there. A **baseline** is different — committing to a deliverable is a real commitment made at that level, so it is stored, and comparing it against derived actuals is exactly the insight worth having.

## Sprints

**The WBS does not define the cadence.** The sprint ceremonies own it, each project records its own instance in a planning folder, and the register imports a copy. A project with no conventions file is not run in sprints — a valid and common state, and the roadmap then falls back to dates alone.

**`S<YY>.Q<N>.<X>`** — `S26.Q3.5` is the fifth sprint of Q3 2026. A sprint belongs to the quarter it *starts* in and keeps its length at the boundary, so quarters hold uneven counts and the year's last sprint runs into the next one. This beats a running count: a project starting mid-year joins the rhythm already running instead of opening its own count at 1.

### Seed a project's calendar

```bash
python <skill-path>/scripts/wbs.py sprints seed "<project>/<planning folder>/agile-conventions.json" \
    --scope "Project name" --year 2026 --anchor 2026-07-19
```

`--anchor` is **a real sprint start date taken from a ceremony record, never 1 January.** The derived grid and the actual cadence are not the same thing, and where they disagree the record is right.

This is a seed. Once a ceremony moves, edit the row — the stored date is the record, and reseeding would discard it. `seed` refuses to overwrite without `--force` for that reason.

### Import it into the register

```bash
python <skill-path>/scripts/wbs.py sprints import "<register>" --from "<conventions file>"
```

Prints a diff rather than overwriting silently, and **refuses to drop a sprint that items still reference** unless forced. The register keeps its own copy so it stays self-contained — no register reads another file at runtime — which is the same relationship the dashboard has with the register: generated, explicit, detectably stale.

### Extend every calendar to next year

```bash
python <skill-path>/scripts/wbs.py sprints extend --year 2028 [--root <folder> | --portfolio <name>] [--dry-run]
```

A calendar holds the years it was seeded for, and when it runs out the close-out cannot carry and planning cannot commit. `extend` adds the year's sprints to every agile-conventions file under the folder (the current one, or `--root`), continuing each file's own cadence, then imports them into every register there that runs in sprints, each from the conventions file nearest it. With `--portfolio`, it extends every register the portfolio plans instead, each from its project's own conventions file, else the portfolio's. It only adds: a sprint already in a calendar is never changed, a second run adds nothing, a year that would leave a gap after the calendar's end is refused, and a register with no calendar is not run agile and is left alone. Run it when a refusal names it: a carry, commit or landing past the calendar's end says the last day and this command, and work started once the calendar has run out goes ahead with a note that it was not checked against a sprint.

## Sprint metrics

```bash
python <skill-path>/scripts/wbs.py metrics "<register>" --sprint S26.Q3.5 [--json]
```

What one sprint delivered against what it took on. The retro runs this **before discussion opens**, so the session is insight-led rather than summarised afterwards.

Four populations, and the first two are kept apart deliberately — the gap between them is where over-commitment shows:

| | |
|---|---|
| **Committed** | `Sprint Planned` = the sprint, or the sprint is in `Sprint Carried`. What planning agreed to. |
| **Pulled in** | `Sprint Added` = the sprint but the row is not committed to it. Scope that arrived mid-sprint. |
| **Delivered** | `Sprint Ended` = the sprint and `Status` is `Done`. |
| **Carried over** | Committed, not delivered. Listed by ID, so the retro can discuss items rather than a number, and broken down by what the close-out decided (carried, landed, parked, dropped, undecided; *not recorded* for sprints before the closeout rule). Unfinished pull-ins get the same breakdown on a line of their own. |

These definitions live in `sprint_populations()`, and the dashboard's Current Sprint board draws from the same function.

**Hours come from leaves.** A committed or delivered parent counts as an item, and adds no hours of its own: its own estimate is the top-down figure its children replaced, so its hours in a sprint are its children's there, already counted. A 20h document committed with its 2h last piece is 2 items and 2h. Board cards follow the same rule (`sprint_board` gives each card its hours, a parent's as its children's on the board), and the dashboard's effort totals count leaves only.

**Hours count as committed in every sprint a row was planned into, and as delivered only in the sprint where it closes.** For a row with nothing done that is right: no work happened in the earlier sprint. Partly done work is split (operation 4b), so what was delivered lands in its sprint and only the rest moves on, while each sprint still shows what it committed.

Reported: **velocity** (count *and* hours — eight one-hour jobs is not two four-hour ones), **completion rate** by both count and hours, **carryover**, **committed against delivered hours**, and **median cycle time** from `Actual Start` to `Actual End`.

**A sprint spans whatever projects were in play**, so pass every register it touched, or the portfolio that planned it:

```bash
python <skill-path>/scripts/wbs.py metrics "<register A>" "<register B>" --sprint S26.Q3.5
python <skill-path>/scripts/wbs.py metrics --sprint S26.Q3.5 --portfolio Delivery
```

**`--portfolio <name>`** reads the portfolio's planned-here members' registers from the Project Register (`project-portfolio-manager`), as well as any registers passed. It is taken by `metrics`, `people`, `closeouts`, `deliverables`, `check` (each register in turn), `pullins` and `sprints extend`, and **the run opens with how many registers it read** (*read 8 of 8 WBS registers*), naming any member it could not reach and why, and carrying on without it. Prefer it to a hand-passed list: a list that misses a register gives figures that look whole. The Project Register is `--project-register`, else `AKOS_PROJECT_REGISTER`, else the nearest at or above the current folder.

**Through a portfolio, `metrics` reads each register in three steps:** the project's own copy of this tool (its `metrics --json`), where it has one and its location is `Trusted`; else this copy, for a format it knows; else not read, and named. Each project's figures carry `read_by` (`own tool`, `portfolio reader`) in `--json`, and the text says which projects were read through their own tool. The other commands read with this copy, for a known format.

Totals come first, with a per-project split underneath — capacity belongs to the person, not to any one register. Three details make that safe: **item IDs are qualified by scope** (`Atlas#4`), since an ID is unique within a register and not across them; **a combined median is computed from the raw spans**, never by averaging medians; and **registers whose calendars disagree about the sprint are refused**, because the same ID over different dates describes a sprint that never happened. That last check is only possible — and only necessary — because projects share one cadence.

**Cancelled rows are excluded throughout**, with one exception. Work that will not happen should neither flatter a sprint nor punish it, but a row dropped at a sprint's close-out was committed there and not delivered: it stays in that sprint's committed and carried-over figures, or dropping it would raise the sprint's completion after the fact. Every other sprint leaves it out.

**There is no effort-variance metric, deliberately.** It would need hours *spent*, and nothing records those — not the register, not the task tracker. Committed-against-delivered compares two numbers that exist and measures the thing a retro can act on.

**Every figure states its coverage, and a missing one says so.** A completion rate over rows that mostly lack an estimate is a different claim from one where they all have it. Where nothing carries `Sprint Planned`, there is no denominator and the command says that rather than reporting zero — inventing one is the same mistake as inventing a baseline.

`--json` emits the same structure for a caller to consume rather than re-parse.

### Key Deliverables before planning

```bash
python <skill-path>/scripts/wbs.py deliverables "<register A>" "<register B>" --by 2026-Oct-24 --sprint S26.Q4.1
python <skill-path>/scripts/wbs.py deliverables --portfolio Delivery --by 2026-Oct-24 --sprint S26.Q4.1
```

Read-only. Per open row with `Key Deliverable = Y`, across every register given: a **baseline already passed**, or passing before `--by`; **nothing scheduling it** (no `Planned End`, `Horizon` or sprint on it or below it); and, with `--sprint`, **nothing committed to that sprint or staged `Next`** on it or below it. It lists findings, not verdicts — commit, rebaseline with a reason, or accept is the planning session's call. Run it the day before planning, while there is still time to act on what it finds.

### Is a candidate ready to commit to?

```bash
python <skill-path>/scripts/wbs.py refined "<register>" --ids 12,14,15 [--execution "<project>/1. Execution"] [--raid "<RAID register>"]
```

Read-only. For each candidate a grooming draft names, it reports what is absent: a description stating the problem (or one too thin to, under 20 characters), acceptance criteria, an action plan, an estimate, a parent, a Type. With `--execution`, also whether any Markdown file in that folder names the row (`ID <n>`); with `--raid`, the open RAID entries whose `WBS Ref` points at it (`<scope>#<id>`, matched against this register's `meta.scope`). A gap is a flag, not a veto: a Task may reasonably have no spec, and what counts as ready is the session's call. Run it at grooming, so planning starts from rows that are ready rather than refining them on the spot.

Whether rows and their tasks agree is **reconciliation**, and it is deliberately not here: it depends on the task tracker a project uses. TD.1 says what it checks and where to build it.

## Relationship to Other Tools

- **Task tracker** = committed/active work (what is being done this sprint)
- **RAID** = risks, actions, issues, decisions
- **WBS** = full roadmap/backlog (what could be done, what's planned, what's done)

Items flow from the WBS into your task tracker when committed to a sprint. The WBS captures the thinking and planning before commitment.
