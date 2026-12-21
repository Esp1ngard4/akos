---
name: project-portfolio-manager
description: Manages the Project Register (TSP.19 Project Portfolio) - the one list of a portfolio's projects ever numbered (P-numbers), with status, area, outcome, priority score, task project, location and review dates, and the portfolios (PF.<n>) that select from it, each member planned here, planning itself or watched - and generates the Project Dashboard from it. Use whenever the user asks which projects are active, wants the project list or the portfolio, wants the projects ranked or reviewed, asks to start, number, add, pause, finish, drop, hand over or reopen a project, asks what P-number a project has or what the next free one is, asks whether the project folders match the register, or wants to create a portfolio, add a project to one, change a member's mark, or see which registers a portfolio reaches (portfolio.py). Not for the work inside a project - that is the WBS (wbs-manager), RAID (raid-manager) or an Action Tracker (action-tracker-manager).
---

# Project Portfolio Manager (TSP.19)

The Project Register is the portfolio's list of projects: one row per project, open or closed. It answers "which projects exist, which are active, why, and which come first". What happens *inside* a project lives in that project's own WBS, RAID and trackers.

## Requirements

Python 3, standard library only. Examples write `python`; on macOS/Linux use `python3`.

## Files

| File | Role |
|---|---|
| `Project Register.json` | **Source of truth**, in the portfolio's folder. Written only through `prj.py`. |
| `Project Dashboard.html` | Generated beside it. Never edit by hand. |
| `scripts/prj.py` | Every read and write: `list`, `show`, `review`, `add`, `set`, `log-review`, `check`, `audit`, `close-check`, `migrate`, `install`, `portfolio add / set / member`. |
| `scripts/portfolio.py` | A portfolio's members and their registers, read from disk, through their homes for other installs: `show`, `check`, `locate`. The other tools import it to read across a portfolio. |
| `scripts/refresh_prj.py` | Rebuilds the dashboard. |
| `scripts/derive.py` | The checks against disk (used by `audit`, `review`, `show`, refresh). |
| `scripts/create_prj.py` | A new, empty register. Never run it on a live one. |
| `scripts/smoke_test.py` | The register and portfolios end to end, on scratch registers. Run it after changing `portfolio.py`, `prj.py` or `derive.py`. |

`<reg>` is the register's path and `<skill>` this folder. **Which register a command reads:** the one given (`<reg>`, or `--register` for `portfolio.py`), else `AKOS_PROJECT_REGISTER`, else the nearest `Project Register*.json` at or above the current folder, looking one folder down at each level. None found is said, never guessed.

## The register

Four collections: `projects`, `reviews` (one row per review), `change_log` (one row per write, with its reason), `portfolios` (below). A register without `portfolios` or the location fields is brought up to date with `prj.py migrate <reg> --apply`; it adds and never removes.

A project row: `ID`, `Name`, `Status`, `Primary Area`, `Other Areas` (list), `Outcome`, `Serves` (the goals it serves, as its brief names them), `Urgency` and `Importance` (0-5), `Task Project` (its project in the team's task tool), the location (`Folder`, `Controller`, `Trusted`, `Tools`), `Home` and `Home Since`, `Raised`, `Last Reviewed`, `Next Review`, `Planned End`, `Current Planned End`, `Closed`, `Closure`, `Description`, `Notes`. Rows omit empty fields. Dates are `YYYY-MM-DD`.

**Areas** are free text: the part of the work a project belongs to (a product line, a client, a department), whatever the portfolio groups by. `list --area` and the dashboard filter on them.

**The location:** `Folder` is relative to the register's `map_root` (`create_prj.py --map-root`; the register's own folder when unset), or absolute for a project kept elsewhere, so projects of different teams can sit in folders that share no parent. `Controller` is who controls it (blank: you); `Trusted` is `Y` when you have decided to run the project's own tools from it; `Tools` is where those tools are, relative to the folder.

**Status:** `Active` · `On Hold` (open) · `Someday Maybe` (parked) · `Finished` · `Dropped` (closed) · `Handed over` (managed in another register now). Handing over takes `--home`, the project's reference there (`Alpha#7`), and stamps `Home Since`; the row and its number stay (*A project that changes home*).

**Score** = (1.5 × urgency + importance) / 12.5 × 100. Derived, never stored. A project with neither value is *unscored*, not zero.

**Not stored, checked each time:** whether the folder exists, and whether the project has a WBS, a RAID, an Action Tracker or a Project Brief. A missing folder on an open project is an error; a missing WBS, RAID or tracker is only shown, since a small project may rightly have none. **The brief is different:** every open project has one, so a missing brief, or anything the brief check finds (below), is a warning beginning `brief:`, listed in the review's *look at* column beside the errors.

## Rules

- **Write only through `prj.py`.** It validates every value and logs every change with a reason (`--reason` is required on `set`). Hand-editing the JSON skips both.
- **A project's number is never reused.** `add` claims max + 1; gaps are numbers a project once had or never got. Use `--id` only for a project already numbered elsewhere.
- **Nothing is deleted.** A project that stops is `Finished` or `Dropped`, with a one-line `--closure`; its row and number stay.
- **`Planned End` is set once** — the original promise. Later expectations go in `Current Planned End`; the gap is the slip.
- **`Task Project` is recorded, not checked.** Which task tool a team uses is named in this tool's TD; a check of task projects against it is wired in by editing this skill, where the tool is known.

## Portfolios

A portfolio is a selection over the register's projects, planned and reported together: a department's, a client's, a team's. It is installed with the installer's portfolio pack (`install.py init <folder> --pack portfolio --name <name>`): the register with one empty portfolio, its calendar and records. **One register holds any number of them; a portfolio never keeps a list of its own**, so nothing is copied and nothing drifts. Commands take its name (`--portfolio Delivery`), unique in the register, or `PF.<n>`.

A portfolio row: `ID`, `Name`, `Owner` (who runs its ceremonies), `Members` (who can read it), `Goal levels` (`portfolio`, `project` or `both`), `Conventions` (the agile conventions file giving its sprint calendar) and `Records` (its sprint records folder), both relative to the register; `Projects`, a list of `{Ref, Mark, Since}`; and `Log`, every change dated with its reason.

- **`Ref`** is `P.XX` in this register, or a project managed in another install (below).
- **`Mark`:** `planned here` (the portfolio commits its work), `plans itself` (it runs its own planning; the portfolio expects a record from it) or `watched` (read, never committed to). A member is proposed `planned here` unless it has tools of its own or its management folder's `Sprints` folder holds a record; the user confirms.
- **`Since`** is the first sprint the entry applies to; none means from the start. **A member's entries are its history**: the one in force at a sprint is the latest `Since` at or before it, so a change never rewrites what an earlier sprint planned. `Until` ends a membership.

**The rules**, refused at the write and raised by `check`:
- a project is `planned here` in at most one portfolio at a time; any number can watch it;
- everyone on a planned-here project's WBS team is one of the portfolio's `Members`: give them access, or mark it `plans itself`;
- a planned-here project's sprint calendar matches the portfolio's. A project on a calendar of its own can't be planned in the portfolio's sitting: mark it `plans itself` or `watched`, or reimport its calendar from the portfolio's conventions;
- a change of mark has a reason, and applies from the next sprint by default;
- a member from another install is `watched`: its team plans it in its own install;
- a handed-over project is `watched` from the sprint after its handover.

```
python <skill>/scripts/prj.py portfolio add <reg> "Delivery" --owner "<name>" --members "<name>,<name>" \
    --conventions "<conventions.json>" --records "<records folder>" --reason "..."
python <skill>/scripts/prj.py portfolio member <reg> --portfolio Delivery --ref P.12 [--mark watched] \
    [--since S27.Q1.2 | --since start] [--until S27.Q2.1] --reason "..."
python <skill>/scripts/prj.py portfolio set <reg> --portfolio Delivery --members "..." --reason "..."
python <skill>/scripts/portfolio.py show Delivery [--sprint S27.Q1.2] [--json]
python <skill>/scripts/portfolio.py check Delivery [--sprint S27.Q1.2]
```

`show` lists each member with its mark, where it was resolved from and the registers found in its management folder (`PrjMgm`, numbered or not) by their kind, and opens with *read 6 of 6 WBS registers*. A member with no WBS is listed as such, not as a miss; one that can't be reached (a folder missing, renamed or unreadable) is named with the reason, so a register left out is seen on the run that left it out. Add a project to its portfolio when it starts (*Start a project*).

**Through a project's own tools** (`Tools`, `Trusted`): each WBS register is read in three steps, its own tool where it has one and is trusted, else this reader for a format it knows (`registry.py`'s `FORMAT_VERSION`), else not read and named (*written by a newer tool*). `show` marks a member read other than by this reader, and the reach line counts those read through their own tools. Writing is the other half: a register is written only by the tools installed with it, so the WBS, RAID and Stakeholder tools each refuse a register whose project's own copy of them writes it, naming that copy (`portfolio.written_elsewhere`); a write that can't be made there is held in the portfolio's record (`sprint_record.py hold`). Trust a location only when you have decided to run code from it: `prj.py set --id 12 --trusted Y --reason "..."`.

### Projects from another install

**Referenced, never copied.** Only what is yours is stored: the reference, the mark (`watched`), the area it serves for you, and what it is worth to you (`--urgency`, `--importance`, for the review). Its status, team and registers are read from its home each run; a home that can't be read is named as not read, never guessed. Name the other install's Project Register once:

```
python <skill>/scripts/prj.py install <reg> --name Alpha --project-register "<its Project Register>" --reason "..."
python <skill>/scripts/prj.py portfolio member <reg> --portfolio Delivery --ref "Alpha#PF.1" --only-mine --area "<area>" --reason "..."
python <skill>/scripts/prj.py portfolio member <reg> --portfolio Delivery --ref "Alpha#7" --area "<area>" --reason "..."
python <skill>/scripts/prj.py portfolio member <reg> --portfolio Delivery --ref "Contracts" --folder "<its folder>" --area "<area>" --reason "..."
```

- **A team's portfolio, filtered to yours** (`Alpha#PF.1 --only-mine`): its members whose WBS team includes this portfolio's owner. Joining or leaving one of them needs nothing here. `show` gives each one's mark there.
- **One of its projects** (`Alpha#7`), or **a project by its folder alone**, when you can't read the team's portfolio or register. `--home-register` gives a register path without naming the install.

### A project that changes home

**It keeps its number and its history.** While a team works in it without a register of its own, it stays Active here, its location pointing to the team's folder, marked `plans itself` or `watched` from the sprint it changed. Once the team's register manages it, hand it over: `prj.py set --id 12 --status "Handed over" --home "Alpha#7" --reason "..."` and, from the next sprint, mark it `watched`. The row stays, holding what is yours: why you care, its area and the date.

- **It is read through its home**: its registers moved with it, so the sprints planned here before the handover still read them, and its reports read both places.
- **Old references keep working.** `python <skill>/scripts/portfolio.py locate "P12 76"` (or `P12#77`) says which row that is now, through its home. Nothing is renumbered.

## The Project Brief

Every open project has a **Project Brief**: if one can't be written, there may be no reason to do the project, which makes it a candidate to drop at its full review. The brief is `project-definition-manager`'s (TSP.14): its template, how it is written, grown, kept current and revisited, and `brief.py`, which this tool reads it through. The portfolio only checks it. `audit` and the review report, each beginning `brief:`:

- a missing brief, and whatever `brief.py check` finds (size against the WBS, missing parts, the Measures table, a revisit due);
- **the register's copies disagreeing with the brief.** The brief owns the outcome and what the project serves; the register keeps `Outcome` and `Serves` for its dashboard and its score. When they differ, the brief holds: update the register with `prj.py set --outcome` or `--serves`, and change the brief first when the outcome or what it serves is what changed.

Without `project-definition-manager` installed, no brief is read, and `audit` says so once rather than reporting every project briefless.

## Operations

### Look

```
python <skill>/scripts/prj.py list <reg> [--status open|all|<Status>] [--area "<area>"]
python <skill>/scripts/prj.py show <reg> --id 12
```

### The review: rank the projects

Run whenever the user asks what should get attention, and before planning a portfolio. It ranks the open projects, the handed-over ones (their team plans them; how much of you they get is still yours to decide), and, after them, the projects watched from other installs, scored on the urgency and importance stored with each reference.

```
python <skill>/scripts/prj.py review <reg>
```

It lists the open projects ranked by score, each with what needs a look (review due, unscored, slipped, serving nothing named, register errors), then any Someday Maybe project whose review date has come. **It lists facts, not verdicts.** Walk the list with the user; for each project they look at, record it:

```
python <skill>/scripts/prj.py log-review <reg> --id 12 --type quick|full --note "..." \
    [--urgency 3 --importance 4] [--status On Hold] [--serves G1] [--next 2027-02-01]
```

`log-review` stamps `Last Reviewed`, sets `Next Review` a review period out (`create_prj.py --review-days`, 31 by default) unless `--next` says otherwise, and appends to `reviews`. A *full* review revisits the brief (`project-definition-manager`, *Revisit*: outcome, Stop if, what it serves, size) and settles any `brief:` finding; a *quick* one confirms the project is still alive and still ranked right. **A full review of a project with no brief writes it**, through `project-definition-manager`. A brief that can't be written is said out loud as a reason to park or drop the project. For a Someday Maybe project, `--next` parks it until that date; without one it waits for the next full review.

### Start a project

1. `prj.py list <reg> --status all` and check it isn't already there under another name.
2. Ask for its area and the outcome in one sentence if the user hasn't given them.
3. With the user's yes, create the project: `python install.py init "<folder>" --name "<Name>"` sets up its folders and tools. With `--portfolio "<portfolio folder>"` it joins the portfolio: it takes the portfolio's sprint calendar, and its row is added, planned here; step 4 then only fills in the row (`prj.py set`).
4. `prj.py add <reg> "<Name>" --primary-area "<area>" --outcome "..." --folder "<folder>" [--task-project "<its task project>"] --reason "..."` — it prints the new number. Then add it to the portfolio that plans it: `prj.py portfolio member <reg> --portfolio <name> --ref P.<ID> --reason "..."`.
5. Write the Project Brief through `project-definition-manager`. Its outcome sentence and *Serves* are the ones step 4 recorded, so the register's copies agree from the start.

### Change, pause, reopen

```
python <skill>/scripts/prj.py set <reg> --id 12 --status "On Hold" --reason "..."
```

**Parking is not closing.** `Someday Maybe` (with `--next` for when to look again) hands nothing over and closes nothing: the project comes back at its review date, its folder where it is. A parked project keeps a lean brief, so it can be picked up again. Reopening clears `Closed` and `Closure`, and the change log keeps them.

### Close a project: finish or drop

**Closing is wrapping up, not filing.** Archiving a task project hides whatever was still in it, so before anything is archived, what the project produced and what it left open each go somewhere on purpose.

**Two sizes:**
- **Quick close:** the project never really started, or produced nothing that lives on. Questions 2 and 3, the closure line, then archive. A couple of minutes.
- **Full close:** the project produced something: a product, a tool, documents, a practice. All five questions.

**A close too big to decide in the review becomes a work item.** When the open work and what lives on need more thought than the review has, the project stays open and gets a task, *Scope and run P<ID>'s close-out*, stating the problem, what good looks like and a first effort guess, so grooming refines it like any other work.

**Start from the facts:**

```
python <skill>/scripts/prj.py close-check <reg> --id 12
```

It lists the brief's done-when, the folder's top level with file counts and dates, any artifact register, and the open WBS rows and RAID items. Add the task project's open tasks and any recurring calendar event naming the project. It decides nothing.

1. **How did it end?** `Finished` or `Dropped`. The closure line says which done-when items were met, or why it was dropped.
2. **What lives on, and where does it go?** Anything still in use moves to its long-term owner *before* archiving: a product or service to the team that runs it, a tool to the tool register that keeps it, documents of lasting value to where their owner files them, the artifact register saying where each went. **Ask before moving anything.**
3. **What is still open?**
   - Each open task is done, moved to the new owner's task project, or closed with a comment. **Never archived with the project**, recurring ones least of all.
   - WBS rows are `Done` or `Cancelled` with closure notes (`wbs.py`); RAID items are closed or moved.
   - Recurring calendar events end: future occurrences only.
4. **What did it teach?** One or two lines worth keeping, as a `Lesson` in the project's RAID when it has one, otherwise in the closure line.
5. **Close, archive, acknowledge:**

   ```
   python <skill>/scripts/prj.py set <reg> --id 12 --status Finished --closure "..." --reason "..."
   ```

   Closing stamps `Closed` today (`--closed` to correct it); `--closure` is required. Then, **asked first**, its task project archived. The folder stays where it is, so its history and every reference into it still resolve. A finished project is worth saying out loud: what it achieved.

### Check

```
python <skill>/scripts/prj.py check <reg>     # the register alone, portfolios included
python <skill>/scripts/prj.py audit <reg>     # against the project folders
```

`audit` reads each row's folder: an open project whose folder is missing, or that has none, is an error; a missing or disagreeing brief is a warning. Each finding is a decision for the user: fix the row, or move the folder back.

### Refresh the dashboard

```
python <skill>/scripts/refresh_prj.py <reg>
```

After any batch of writes. `prj.py` says when the dashboard has gone stale.

## Relationship to other tools

- **`project-definition-manager` (TSP.14)** — the Project Brief: written, grown and revisited there, read here through its `brief.py`.
- **WBS, RAID, Action Tracker** — the inside of a project. The register only notes whether they exist. `portfolio.py` finds them for the tools that read across a portfolio.
- **`reporting` (TSP.10)** — a project's status report comes from its WBS and RAID, not from here.
- **The task tool** — one task project per open project, named in `Task Project`.
- **The installer (`install.py`)** — creates a project's folders and tools; this register numbers it and places it in a portfolio.
