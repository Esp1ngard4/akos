# TD.19 — Project Portfolio

## Purpose

The projects a team or a department runs, in one register: every project ever numbered, open or closed, what makes each worth doing (its area, its outcome, what it serves, its priority) and when it was last looked at. It answers what the per-project tools cannot: which projects exist, which are active, why, and which come first.

Its second half is the **portfolio**: several projects planned and reported together, in one sitting. A portfolio names its members, and every tool that works across projects (the sprint metrics, the ceremonies, the sprint update) reads its registers through it, so nobody passes a list of registers by hand and misses one.

The register is the data; judgment stays with the people. An agent keeps the register current, checks it against the folders, and lays the portfolio out for its review. Which project to start, pause or stop is decided there, not by the tool.

## Status: In Progress

| | |
|---|---|
| The design | One register per install, holding the projects and any number of portfolios over them; installed with the installer's portfolio pack, which a new project joins at its own install |
| As shipped here | **Not yet used by a team.** Exercised by its smoke test on scratch registers, including a second install and a handover |

## Components

| Component | Location | Purpose |
|---|---|---|
| This document | `TSP.19 Project Portfolio/` | What the tool is for and why; how to adapt it |
| `project-portfolio-manager` | `project-portfolio-manager/SKILL.md`, `scripts/` | **The source of truth for the tool.** Every read and write of the register (`prj.py`), a portfolio's members and their registers (`portfolio.py`), the checks against disk, the dashboard |
| `Project Register <name>.json` | The portfolio's management folder, where the portfolio pack puts it | **Source of truth for the projects and portfolios.** Written only through `prj.py` |
| `Project Dashboard.html` | Beside the register | Generated view; never edited by hand |
| The portfolio's sprint calendar and records | Beside the register, and its `Sprints` folder | Named by the portfolio; written by the WBS and sprint tools |

## What the skill covers (and this document doesn't repeat)

`project-portfolio-manager/SKILL.md` holds the register's fields and vocabularies, the score, every operation (look, review, start, change, close, check, refresh) and the portfolio commands. This document covers why the tool is shaped as it is, its conventions, its boundaries and what is still open.

## Design decisions

**One register for every project, history included.** A list of active projects alone cannot answer "have we tried this before?" or "what number comes next?", and a separate archive drifts from it. Closed projects cost nothing to keep and make the register the only list.

**Derived facts are checked, not stored.** Whether a project's folder exists, and whether it has a WBS, a RAID, an action tracker or a brief, is read from disk each time. A stored flag is wrong the day a folder moves. The audit runs in both directions, rows with no folder and folders with no row, because the second is how an unregistered project shows up.

**Severity follows what needs a decision.** A missing folder on an open project means the register and the world disagree: an error. A missing WBS, RAID or tracker is shown, not flagged, because a small project may rightly have none. A missing brief is a warning, since every open project has one.

**Narrow, audited writes.** Every write goes through `prj.py`, which validates the value and records the change with its reason. Nothing is deleted: a project that stops is Finished or Dropped with a closure line, and its number is never reused, so an old reference never resolves to something new.

**The original promise is kept.** `Planned End` is set once; later expectations go in `Current Planned End`, and the gap between them is the slip.

**Closing is wrapping up, not filing.** Before a closed project is archived, what lives on moves to its long-term owner and every open task, row and item is done, moved or closed with a reason, because archiving hides them.

**Portfolios are selections over the register, never lists of their own.** One register holds any number of portfolios (a department's, a client's, a team's), so a project is referenced, not copied. One resolver (`portfolio.py`) turns a portfolio into its members' registers, found on disk by their kind each time, and every run says how many registers it read and names any it did not. A portfolio is known by its name as well as its `PF` number, since two installs can each have a PF.1.

**What a portfolio does with each member is its mark.** *Planned here*: the portfolio commits its work, in the portfolio's record. *Plans itself*: the project runs its own planning, keeps its records in its own `Sprints` folder, and the portfolio's record points to them. *Watched*: read, never committed to. Everyone on a planned-here project's team is one of the portfolio's members, or the project plans itself, since planning something means its team can read the plan. A project is planned in one place at a time. A mark changes from the next sprint, with a reason, so what a past sprint planned is never rewritten.

**One availability per person, across every project.** A format 2 sprint record says what each planned-here project gets of each person, and anyone allocated over their availability is raised. Time not allocated is said, not spread to make the numbers meet. A goal raised from a project that plans itself is a reference, counted once.

**A project's location is where its registers live, wherever that is.** Projects of different teams can sit in folders that share no parent. A project managed in another install is referenced, never copied: only the reference, the mark, the area it serves and what it is worth to you are stored, and everything else is read from its home each time, or named as not read. A project that moves to another install is *handed over*: its row and number stay, with `Home` pointing to where it is managed now, so old references still resolve and earlier sprints still read its registers.

**A project's registers are read and written by the tools installed with it.** A project with tools of its own may run a different version of them, so the portfolio reads through the project's own tool where its location is trusted, through its own reader only for a format it knows, and otherwise names the register as not read. It never writes into a project whose own tools write it; a write that can't be made there is held in the portfolio's record, where someone sees it. Trust is a decision to run code from a location, so it is recorded per project and never assumed.

**The Project Register is found, not configured.** An install has no fixed place for it: a command takes the one named, else `AKOS_PROJECT_REGISTER`, else the nearest at or above the folder it works in. The write guard looks above the register being written.

**The priority score is a sort key, not a verdict.** Urgency weighs one and a half times importance, so the list surfaces what is pressing. What a project serves sits beside the score, because a high score on a project that serves nothing named is a question for the review.

## Naming conventions

- **Project ID:** `P<n>`, an integer assigned once and never reused. Folders carry it as a prefix: `P12 Atlas`. Referenced as `P.12`.
- **Portfolio ID:** `PF.<n>`, never reused, with a name unique in the register. From another install, the install's name comes first: `Alpha#PF.1`, `Alpha#7`.
- **A project's folders:** the project pack's layout, a numbered management folder (`00. PrjMgm`) holding its registers and `Sprints`, beside its Execution folder. The resolver finds registers by their `meta.kind`, so other layouts are read too.

## Relationship to other tools

| Tool | Relationship |
|---|---|
| TSP.4 Tool Installer | `init --pack portfolio` installs a portfolio: the register with one empty portfolio, its sprint calendar and records folder. `init --pack project --portfolio <folder>` joins a new project to it: it takes the portfolio's calendar, and its row is added, planned here |
| TSP.14 Project Definition | The Project Brief: written and revisited there; the audit checks it exists and agrees with the register |
| TSP.1 WBS, TSP.2 RAID, TSP.12 Action Tracker, TSP.13 Stakeholders | The inside of a project. The register notes whether they exist; `portfolio.py` finds them for whoever reads across a portfolio. The WBS, RAID and Stakeholder tools refuse a register whose project's own copy writes it |
| TSP.8 Sprint Ceremonies | A portfolio's calendar and records are the ceremonies'. `sprint_record.py` writes format 2 records for a portfolio, plans a member that plans itself (`plan-member`), ranks every member (`rank`) and holds a write (`hold`) |
| TSP.10 Reporting | The sprint update takes `--portfolio`; a project's status report reads its share of the sprint |
| TSP.5 Artifact Register | Records where a project's documents live, inside the folder this register points at |
| TSP.16 Onboarding | A project's guide names the portfolios it belongs to and its mark in each, and points to the portfolio's sprint records when the portfolio plans it |

**The task tool** (Planner, Jira, Azure DevOps, a board) is recorded, not checked: `Task Project` names a project's task project, and nothing reads the task tool. **Where it plugs in:** the audit (`derive.py`) and *Close a project*, where a team that wants open tasks listed before archiving edits the skill to read its tool through a connector.

## Maintenance

**Regular use:** projects start, change and close through the skill, so the register and the folders move together. Before each sprint planning, `portfolio.py check <name>` settles the portfolio's rules.

**The portfolio review:** `prj.py review` ranks every member of every portfolio, other installs' and handed-over projects included; each project looked at is recorded with `log-review`, and each audit finding decided. Its cadence is the team's to set.

**Before structural change:** snapshot the register into `PreviousV/`.

## Open items

| Item | Detail |
|---|---|
| The pilot | A real portfolio of at least two projects, installed with the pack, planned in one sitting that reads every member, with the sprint update covering them all. Its facts (folders, marks, calendars) are gathered at the pilot, not assumed here |
| A periodic portfolio review | The review is a command, not yet a ceremony with a cadence and a record |
| The task tool | No connector is built; `Task Project` is recorded only |

## Version history

| Version | Date | Changes |
|---|---|---|
| v1.0 | 2026-12-21 | The Project Register and its portfolios come to AKOS: the register, `portfolio.py` and the dashboard; `--portfolio` across the WBS, sprint and reporting tools; format 2 sprint records, `plan-member`, `rank` and `hold`; reading and writing through each project's own tools; the portfolio pack and a project joining it at install; the onboarding guide naming a project's portfolios. |
