# TD.1 — WBS Register

## Purpose

A Work Breakdown Structure register: the full picture of what a project could deliver, what is planned, what is in flight and what is done.

It answers a different question from a task tracker. A tracker holds committed, active work — what someone is doing this sprint. The WBS holds the *thinking* that precedes commitment: the decomposition, the effort estimates, the acceptance criteria, the dependencies, the items deliberately not being done yet. Work flows out of the WBS into a tracker when it is committed, not the other way round.

Each project gets its own register. There is no central one.

## Components

| Component | Provenance | Location | Purpose |
|---|---|---|---|
| This document | owned | `TSP.1 WBS Register/` | Governance: purpose, conventions, relationships, history |
| `wbs-manager` skill | owned | `TSP.1 WBS Register/wbs-manager/` | Operating instructions and scripts |
| `references/descriptions.md` | owned | `TSP.1 WBS Register/wbs-manager/references/` | A row's description by its type: the shape, the labels, examples |
| `WBS <Project>.json` | owned, per project | wherever you keep project management artefacts | **Source of truth** — one per project |
| `WBS Dashboard.html` | generated | alongside the register | Derived view; overwritten on refresh, never hand-edited |

## What the skill covers (and this document doesn't repeat)

`wbs-manager/SKILL.md` is authoritative for the schema of both collections, the allowed values, the ID-versus-Code distinction, dashboard features, and the create/refresh commands.

This document covers what the skill doesn't: why the register exists, its naming rules, how it relates to other tools, and version history.

## Naming conventions

- **File**: `WBS <Project>.json`; dashboard `WBS Dashboard.html` in the same folder.
- **`ID` is permanent; `Code` is not.** This distinction is the one thing most worth understanding. `ID` is a stable integer that never changes — it is what other documents, folders and cross-references point at. `Code` is the hierarchical display position (`1`, `1.1`, `1.2`) and is *expected* to be renumbered whenever the breakdown is reorganised. Anything keyed off `Code` breaks the first time you insert a row; key off `ID`.
- **Execution folders follow the work, not the document type.** A folder per Feature, a nested one once a Story or sub-deliverable has about three documents, and the type as a filename suffix. The question asked of these folders later is "what happened with this piece of work", and folders by type would answer it from several places. The only folders by kind are `Inputs/` and `Deliverables/`, for material received or handed over, neither of which is edited. Document headers carry the row ID and date, not a status: a status copied into a document goes stale without anything noticing. A project's own folder names live in its register's `meta.execution`, so the skill stays cross-project.
- **Hierarchy lives in `Parent`**, which holds the parent's stable `ID`. `Code` displays the hierarchy but does not define it; a tree read from `Code` prefixes silently repoints itself the first time the breakdown is renumbered.
- **One collection, three axes.** `Type` is the level (Feature / Enabler / Story / Task), `Delivers` is the artifact a row produces (Tool / System / Process / Document), and `Nature` is what is being done to it (Build / Improve / Analyse / Fix / Maintain). One field carrying all three cannot be queried on any of them.
- **The deliverable is the parent; work on it are children.** A Feature is the thing that exists when the work is done. A tool enhanced three times has one Feature row and three pieces of work beneath it, not three peer Features.
- **Deliverables are a view, not a collection**: a deliverable is a row whose `Key Deliverable` is `Y`, and the dashboard rolls its progress up from descendants through `Parent`. A separate list cannot say which work delivers which deliverable, which is the only reason to draw the distinction at all.
- **Releases are scope; milestones are events.** A milestone says when the work reaches a stage; a release says what goes out together, and what was decided out of it. One field pair cannot say both, so a release is its own collection, and rows and milestones name it. A row is In, Moved, Deferred or Undecided for a release, and only those four are reported: they are derived from two fields and never typed, so two projects cannot spell the same state two ways.
- **A milestone is the only owner of its rows' scope.** A row naming one does not also carry a release of its own or ask its parent, because a second owner would let a row drift out of a release its milestone is committed to without anyone deciding it. Counting is over what a sponsor recognises (Features, and Deliverables with no Feature beneath them), since a release's stories say nothing a sponsor would act on.
- **Effort comes from leaves.** A parent's own estimate is the top-down figure made before it was broken down, so it is compared with its children's sum, never added to it (PMI's 100% rule). The Breakdown shows it as the original with the difference; a committed parent counts as an item in a sprint, with its children's hours there.
- **Estimates are the effort without AI** (the skill's *Estimating*), so they keep saying how big the work is as the tools improve.
- **Partly done work is split, not carried.** Carrying it whole credits the hours done in one sprint to the sprint where it closes. `split` makes the row the parent of what was delivered (closed in its sprint) and what is left; both keep the commitment history, so every sprint still shows what it committed and delivered hours count once. A piece split again adds the rest beside it: a split cuts by sprint, not by meaning, so it adds no layer.
- **A row owns its sprint, and placing work under a parent asks what it means.** A commitment to a parent doesn't commit what is filed under it: part of a breakdown is often left for later, and a new row under a committed deliverable is as likely to be new work as planned work. So the start gate reads only the row's own sprint fields, the rule the sprint metrics count by, and the tool asks at the moment of breakdown. A row with no sprint, under a parent committed to the running sprint, is part of that commitment, taken on now, or for later. An open row under a closed parent means the parent didn't deliver its outcome, so it is reopened, or the row belongs elsewhere: any row, a deliverable included, is finished when its purpose is met and reopened when it wasn't. Whether a new child widens its parent is the person's judgment. The tool reminds, and the 100% rule measures it afterwards: children's hours above the parent's estimate mean the scope grew or the estimate was optimistic, both worth knowing.

## Relationship to other tools

**Team Status Board (TSP.15)** — where a team updates its status on a sprint board, the register keeps one writer: the board is consolidated into it, and a mid-sprint commitment reaches the board through its update.

**Task tracker** — items move from the WBS into a tracker when committed to a sprint. One-way and manual. The WBS is not a task list and degrades into an unusable one if treated as such.

**[RAID register](../TSP.2%20RAID%20Register/TD.2%20-%20RAID%20Register.md)** — different jobs. WBS is the roadmap of intended work; RAID is the live register of risks, issues, decisions and ideas. A RAID Action may correspond to a WBS item, but they are maintained independently and cross-referenced by ID. A RAID entry can name the row it bears on in its `WBS Ref` (`<scope>#<id>`); `wbs.py refined --raid` shows those open entries next to the candidate at grooming.

**[TSP register](../TSP.3%20TSP%20Register/TD.3%20-%20TSP%20Register.md)** — this tool is itself a registered tool.

Nothing syncs automatically. The dashboard is a snapshot, not a live view.

## Reconciling with a task tracker

Once a sprint's work lives in two places — rows here, tasks in a tracker — they drift: a committed row nobody is doing, a task finished while its row is still open, a task that names no row, estimates that disagree. Checking the two against each other is reconciliation, and it is worth doing at every close-out.

**This tool does not ship it.** What a reconciliation reads is defined by the platform a project uses: how tasks are exported, what marks one as part of a sprint, where its estimate lives. A tracker-neutral version would be a guess at every platform and right for none, so it belongs to the project, built for its own tracker.

**What this tool provides is the hook.** Every row has a stable `ID` that is never reused, and a task can cite it — `WBS: <scope> - ID <n>`, or whatever shape the tracker allows — so a reconciliation can join the two without guessing. Report disagreements; write nothing. A row is a deliverable and its tasks are the operational work under it, one to many, so the question is coverage and status agreement, never field equality. The reverse happens too: one task can serve several rows, and cite each. Then it covers all of them, and no single row's estimate is compared with it.

## Maintenance

### Regular use

1. **Add and edit items** in the register - IDs are assigned by you and never reused.
2. **Regenerate the dashboard** after every batch of edits. It carries no generation
   date, so a stale dashboard is indistinguishable from a current one; refresh rather
   than trusting memory.
3. **Move committed work out** to your task tracker. The WBS is not a task list and
   degrades into an unusable one if treated as such.

### Periodic

- **Review stalled items** - anything sitting in `Not Started` across several sprints
  is either genuinely deferred, in which case say so, or quietly abandoned.
- **Re-check estimates** on items still ahead of you; the ones written at project
  start are the least reliable.
- **Before a schema change or bulk rewrite** - copy the register to `PreviousV/` first.

## Open items

| Item | Detail |
|---|---|
| Dashboard has no generation timestamp | Unlike the TSP dashboard, nothing on the page says when it was rendered, so staleness is invisible |
| No bulk import | Items are added one at a time or by editing the JSON directly; there is no CSV import path |

## Version history

| Version | Date | Changes |
|---|---|---|
| v1.29 | 2026-11-17 | **Work roles, the team and leverage.** Rows carry `Role` from the register's own role list (`roles`, five templates by project type, `create_wbs --roles`), inherited like Category; a `team` collection holds the core team with an optional default capacity (`team add/set/list`); a row's effective owner falls back to its ancestors, then to the only active member, never written; `people --sprint` gives hours by role, roles played, capacity and leverage, `people --backlog` the open work by role. When roles and owners are set is one answer per trigger (operation 4g): `split` copies Role, `add` says when a new row has none, `check` warns on running-sprint rows with no role or, in a team, no owner, and starting a row nobody owns in a team is refused; `roles --untagged` serves grooming. Granularity stays in balance: a mixed row takes its main role, split only where the other part would be a Story of its own. The dashboard gains role badges and a Role filter, a per-sprint People panel and two Analytics charts, in one palette (`role_colours`) the reports share; no leverage on a project view. Register change: `team` collection, `Role` field and `role` vocabulary, added by `migrate`. |
| v1.28 | 2026-11-16 | **Releases and release scope.** A register could say when work reaches a stage (milestones) but not what goes out together, what was decided out, and what nobody has decided. Releases are a `releases` collection beside the rows; rows and milestones carry `Release` and `Release Out`; the state for a release is derived (In, Moved, Deferred, Undecided); a row naming a milestone takes its scope from the milestone alone; `release ship` is refused while open rows are In; `check` warns on an undecided Must within 14 days of the next release and on a milestone silent about it. The dashboard gains a release picker on Breakdown, Roadmap and Deliverables, opening on what is in the release with each state a filter from the count line, and releases as squares in the Roadmap's milestone lane; the status report's On Scope (TD.10 v1.13) and grooming (TD.8 v1.8) read the same counts. The retired `Planned Release / Released On` row left the field table. Register change: `releases` collection and two fields, added by `migrate`. |
| v1.27 | 2026-11-15 | **One set of field rules, and clear signatures inside `wbs.py`.** The field checks were written twice and had drifted: `add` and `set` held Horizon and `check` did not, `check` held Key Deliverable and the writes did not, and a write stopped at the first bad field. They are now one list (`row_problems`) that all three read, and a refused edit names every rule it breaks. `registry.add_row` (in all five identical copies of `registry.py`) appends a row, creating a missing collection: `rows()` returned a fresh list for one, so a row appended to it was lost. The multi-word field names became constants, IDs are compared through one helper, and an index of rows by ID and by parent is built once per command, so `check` grows linearly with the register (it rescanned the register for each row, cubic on committed parents: 38 s on 1,971 rows, now about 1 s). The edit steps had five signatures and read the command-line arguments directly; each now takes `(data, row, edit, log)`. Outputs are unchanged. Register change: none. |

Earlier entries are not kept here. This repository is version-controlled, so the full history of this document is in its git log; a copy of the system kept outside version control should snapshot to `PreviousV/` instead, per `method/05-versioning-discipline.md`.
