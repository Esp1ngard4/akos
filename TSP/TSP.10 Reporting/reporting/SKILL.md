---
name: reporting
description: Generates reports from the registers - the sprint update (the last sprint's outcome beside the new sprint's commitments, across projects, after sprint planning) and a project status report with the Essential 4 (On Time, On Scope, On Quality, Resources) proposed from the WBS, RAID and sprint record - each as a JSON record plus an HTML view, opening with an executive summary drafted in plain language for the user to confirm. Also generates a one-page project charter from the brief and the registers, and shares a report outside the work as a filtered copy (`export`), at the share level the project's Stakeholder Register gives. Also generates the release plan (`report.py release-plan`): what a project is about to release, its content pieces, communications and releases on one month axis, with scenarios of pencilled dates for deciding. Use whenever the user asks for a status report, a project update, a sprint report, an executive summary, a project charter or one-pager, "how is the project doing", the Essential 4 or a RAG status, wants to share a report with a sponsor or client, asks what is going out or wants a release or content calendar ("what if this piece went out in March"), or wants to confirm or override a report's ratings or summary. Also used by the sprint ceremonies: status reports at the close-out, the sprint update after planning (sprint-facilitator). Not for the WBS or RAID dashboards themselves (wbs-manager, raid-manager).
---

# Reporting (TSP.10)

Reports are generated from the registers, never written from memory. Each report is two files:

| File | Role |
|---|---|
| `<name>.json` | **The record**: what the report found, with the evidence; then the user's confirmations, overrides and summary. The next report reads it. |
| `<name>.html` | **The view**, generated from the record. Never edited by hand. |

## Requirements

Python 3, standard library only. Uses sibling skills, found beside this one in the skills folder: `wbs-manager` (its register and date modules, `wbs.py metrics --json` and `sprint_board()`) and `sprint-facilitator` (`sprint_record.py goals --json` and its table reader). `raid-manager` is optional: without a RAID register the reports run, with no risks, Changes or help to show. `stakeholder-manager` is optional too: without it, or with no register in a project, every project runs on the solo default (the owner, a status report each sprint). The release plan also reads the content system's `content-system/` folder, where there is one; without it, it draws communications and releases only.

## The reports

| Report | Command | Writes to |
|---|---|---|
| **Sprint update**, after planning: the last sprint (goals met, delivered and **leverage** on one row, the goals with their verdicts, what was delivered, and, folded last, **who did the work by role**) beside this sprint (goals, capacity, confidence; the committed items largest first, folded under *Committed · N items, Hh*, the owner's copy linking the board); each project's overall status when several; a **Roadmap** of key deliverables and milestones by month, each project in a lane of its own when the sprint spans several; goal history and focus; top risks; hours by area; and, on its own **Sprint board** tab, every project's cards by project and deliverable, To do / Doing / Done, as of the run (rerun mid-sprint to refresh it); a parent card reads its children's hours in the sprint, never its own estimate, and totals add leaves only. The overview is the page that opens and prints; the board is the deep dive | `report.py sprint --sprint <the sprint being started> --records "<sprint records>" --project "<project folder>" [--project ...]`, or `--portfolio <name>` for its planned-here members and its records folder | `Reports/Sprint Update/<sprint ID> Sprint Update.*`, beside the records folder (`--out-dir` to choose) |
| **Project status**, at the close-out or on demand: the **Outcome** (what the project is for, its measures scored against their pace, and *On Outcome*), the Essential 4 with evidence and trend, decisions and help required, a **Roadmap**: key deliverables and milestones (◆) by month over a four-month window, each card marked with its category's colour, a legend above and the name on hover (delivered or reached before it, and due after it, folded into clickable lists; open work planned before it stays visible, flagged overdue), each key deliverable's **delivery journey** (its parts by stage, from the WBS's milestones), under the Essential 4 a folded **who did the work by role** (hours per person by role, never leverage), top risks (each card at an executive's length: the statement as written, one sentence; the response as the Action Plan's summary paragraph; the latest update, earlier ones folded) | `report.py status "<project folder>" [--records "<sprint records>"] [--sprint <ID>] [--as-of YYYY-MM-DD]` | `<project folder>/Reports/Status/<date> Status.*` |
| **Project charter**, on demand, for someone who reads none of the registers (a reviewer, a sponsor, a client): the project on one page. The brief's executive statement as its purpose, its outcome and done-when with *Stop if*, measures (baseline to target, no current values), scope, approach and who it is for; on the side the brief's size and what it serves, appetite and budget, key deliverables (open ones by date, delivered ones folded), stakeholders and communications, and the top risks. Each section names its source; a missing one says so (*No Project Brief yet*, *A lean brief*). Nothing is rated, so it can be shared straight away | `report.py charter "<project folder>" [--as-of YYYY-MM-DD]` | `<project folder>/Reports/Charter/<date> Charter.*` |
| **Release plan**, on demand: what is due to go out, a lane per project on a month axis (last month to five ahead). Its rows are the project's content plans, its communications and its releases. Beside the lane, **Undecided** lists campaign candidates, committed pieces with no date, and communications sent on an event. Above the lanes, a load line counts items per month; findings sit at the foot. Read only | `report.py release-plan [--project "<project folder>" ...] [--from YYYY-MM] [--months N] [--as-of YYYY-MM-DD]`, run in the project folder or naming it | `<first project>/Reports/Release Plan/<date> Release Plan.*` |

A project folder is any folder holding the project's WBS register and, optionally, its RAID register; they are found by their `meta.kind`, so their file names do not matter. **Across a portfolio**, the sprint update gains a **People** tab: each person across the portfolio, this sprint's availability against what the record allocates them by project (over is flagged), and the last sprint's committed, delivered, leverage with its trend and goal share, then within each project and per project team where the record gave the project a share. A project's **status report** measures Resources against the project's own share of the sprint where the portfolio's record gives one (format 2), found through the portfolio that plans it, never against everyone's whole capacity. Neither appears in an external copy.

Pass every project the sprint spans to `sprint`, or the portfolio that planned it (`--portfolio`, from the Project Register of `project-portfolio-manager`: the run opens with how many registers it read and names any it did not); it refuses a sprint not yet planned, since nothing is committed. Without `--records`, `status` cannot read the sprint's capacity or confidence, and says less about Resources and Mood.

**Which step read the figures.** Through `--portfolio`, the sprint update reads the last sprint's figures with `wbs.py metrics --portfolio`, so a trusted project's own tool reads its register (`wbs-manager`); the record keeps `read_by` per project, and the page says which were read through their own tools.

The sprint records must carry structured goals (goal IDs, *Done when*, an `Area` and `Goal` column on committed items), which `sprint_record.py plan` writes. A record from before that reads as unstructured, and its goals are left out rather than guessed.

## The release plan

**Each source is read by its owner's rules, never decided again here.**
- **Content (`content-system/`):** read by its contracts. A piece sits where `content-review`'s roadmap puts it (*Where a piece sits*). An always-on plan shows published ÷ target per channel per month, scored only from its `Started` month and never for the month in progress.
- **Communications (`stakeholder-manager`):** projected from `Last Done` by its cadence rule. A `content:` communication is shown on the plan it points to, not as a sending. A project with no stakeholder register has no communications to draw; the solo default is not drawn.
- **Releases (`wbs-manager`):** a WBS release at its shipped date, else its plan, else its baseline, with its scope counts.

**Which projects.** The folder it runs in, or each `--project`, one lane each. A content system shared by several projects gives each the strategies scoped to it (`projects/atlas` to Atlas); the rest get lanes of their own. A project that holds nothing goes on one line, *Nothing to go out*. Each lane's header says which sources were not found.

**Overdue is derived when the page is drawn**, from the record's `as_of`, and is never stored. The findings are derived the same way:
- a committed piece with no date (an unresolved Ref included);
- an overdue piece;
- an always-on month below target;
- an overdue communication;
- a `content:` channel whose plan is not found;
- a plan with no `Serves`.

Each finding names the file or row it comes from. Fixing one is the owning tool's job, on the user's word.

**A scenario is for deciding, and changes nothing.** To use one:
1. Write `Reports/Release Plan/Scenarios/<name>.json` (or any path) as `{"name": ..., "proposals": [{"ref": ..., "month": "Feb-27", "note": ...}]}`. The month takes any form `dates.py` reads, or `YYYY-MM`.
2. Run `report.py release-plan --scenario <name|file>`.

A ref is one of:
- `content: <scope> › <plan> › <working title>`, for a piece in a plan;
- `<WBS scope>#<ID>`, for a content piece by its Ref, or otherwise a WBS row;
- `<WBS scope>#R<n>`, for a release;
- `<project>#C.<n>`, for a communication.

The page is written beside the scenario file, never at the plan's own path. Proposals are drawn *proposed* beside any real date, and the banner names what it could not resolve. Deciding a scenario means committing the pieces (`content-plan-author`) and planning them (`wbs-manager`). Write the scenario file when the user talks dates through ("put the launch post in February").

## Running a report

0. **Status only: bring the brief's measures up to date** (`project-definition-manager`, *Keep current*): any measure whose `As of` is older than its `Every` is due, read or asked, and written in the brief. A value left stale is reported as stale, never guessed.
1. Run the command. It prints the proposed ratings (status) and the summary rules.
2. **Status only: go through the Essential 4 with the user.** Show each proposed rating with its evidence (in the record's `signals.<name>.evidence`). The user confirms it, or overrides it **with a reason**, which `confirm` requires:

   ```bash
   python scripts/report.py confirm "<record.json>" --signal all
   python scripts/report.py confirm "<record.json>" --signal scope --rating green --reason "<why>"
   ```

3. **Draft the executive summary** (below) and show it to the user.
4. Write what they agree, then give them the view's path:

   ```bash
   python scripts/report.py confirm "<record.json>" --summary "<the agreed text>" [--focus "..."] [--highlights "..."]
   ```

A same-day status rerun refuses to overwrite confirmed ratings (`--force` overrides). A regenerated sprint update keeps a summary already written, so it can be rerun mid-sprint to bring the board up to date. `report.py render "<record.json>"` rebuilds a view from its record.

**Ratings are the user's.** Never confirm or override one without them: a confirmed rating is what the next report's trend is measured against.

## Sharing a report

A status report, sprint update or charter goes to someone outside the work through `export`, never as the file itself:

```bash
python scripts/report.py export "<record.json>"                    # external: a filtered copy, as HTML
python scripts/report.py export "<record.json>" --pdf              # ... and printed to PDF
python scripts/report.py export "<record.json>" --audience owner --pdf   # the report as it is, as a PDF
python scripts/report.py export "<record.json>" --comm C.2        # the audience a communication in the Stakeholder Register sends it at,
                                                                   # written into its folder in Comms as a sending (TSP.13)
python scripts/report.py export "<record.json>" --view both        # without --comm: roadmap (default), calendar or both
```

- **External is opt-in.** A RAID risk, issue or Change reaches the copy only when its entry is marked `Sharable = Y` (`raid-manager`); the command lists what it held back. *Help required* (it names who the work waits on), the evidence under each rating, the sprint board and the `facts` block are left out.
- **Only what was agreed is shared.** An external export refuses a report whose ratings or summary are not confirmed (`--force` overrides).
- **It reads as a page for someone outside:** no instructions to the owner, no empty sections, no WBS row IDs or objective codes, the done-when list open, and the same trend chips as the owner's view.
- **The HTML is what is shared**, as a file or a link opened in a browser: `<name> (external).html`, beside the record. **The PDF is optional** (`--pdf`), printed by the machine's Chrome or Edge, headless: no new dependency; with neither, the command says so and the page is printed by hand.

**The audience comes from the project's Stakeholder Register (TSP.13).** A status report records every communication that carries it (`audiences`: what, cadence, share level, recipients' names) and the owner's view says *Who receives this*; `export --comm C.n` takes the share level from that communication, and refuses one that carries another report, or a `--audience` that disagrees. A project with no register runs on the solo default, so its report reads as before. Contacts are never read. The external copy never says who else receives it, and a shared charter shows stakeholders by role and group, never by name.

**A communication may carry a focus** (`stk.py focus --id C.n --items "201,M1"`: WBS rows of any level and milestones, dated). The status record keeps a view per focused communication (`told`: its own map of rows and milestones, its journeys, and anything it names that the WBS lacks), and `export --comm C.n` tells that view under *Roadmap · in focus* in place of the key deliverables. Without a focus the report tells the key deliverables. The owner's *Who receives this* lists each communication's focus with its date and asks whether it is still the story; the facts carry each focus's titles for the summary. The external copy never carries anyone's focus.

**A focus can reach across projects**: an item qualified by a register's scope (`P12#77`, `Atlas#M1`) points into that project, a bare one is the communication's own. A status report tells its own project's items and notes the rest as told elsewhere. **The sprint update tells the focus too**: each communication carrying it gets a view (`told`) of its focused rows and milestones across the projects the update spans, with their journeys, and `export --comm` tells it under *Roadmap · in focus*; anything named that no project in the update holds is flagged. **A map with more than one project lays each in a lane of its own**, in the update's project order, with its own delivered-earlier and due-later folds; a single-project map is unchanged.

**A calendar view, beside or in place of the roadmap**. The same rows (the key deliverables, or a communication's focus) drawn as bars from start to end, milestones as diamonds, today as a line, grouped by project and then by each project's own categories (the WBS's: a row's own, else its nearest categorised ancestor's), *Other* last. A bar starts at the earliest Actual Start in the row, else its Planned Start, else the start of the first sprint it or anything below it is in; with no start it is a dot at its end, which is where the roadmap places it. The span is the work's own, today included; months from last month to three ahead are full width, quarters within a year narrower, years beyond narrower still. What has no date is listed under it. **A communication's `View`** (`roadmap`, `calendar`, `both`; default roadmap; `stk.py set --view`) decides what `export --comm` shows; an export without `--comm` takes `--view`; the owner's view shows the calendar when any communication asks for it and says which. The record keeps the rows' dates (`calendar`, and in each `told` view); the page works out the scale, so `render` rebuilds it. The external copy draws it without row IDs. **With `both` the page tells the work once**: one card with a *Roadmap | Calendar* switch, opening on the roadmap (radio inputs, no script; print shows the view selected).

**A risk card reads at an executive's length**: the Description as written, one sentence (*Because of …, there is a risk that …, which may result in …*), and the Action Plan's **summary**: its opening paragraph (at most 40 words) when a blank line and the detail follow, the whole plan when it is that short itself. The report never cuts a summary out of a plan that has none: it shows the plan whole and, in the owner's copy, marks it (*no summary yet*), as it marks a statement not in its type's shape. The fix is the register's (raid-manager, *How an entry is written*); the shared copy shows the text without the mark.

## Trends

**One convention in every report and on the RAID board: up is better.** `trend_chip` shows a trend as an arrow in a tinted circle, with no word on the page: diagonal ↗ for a step better (green), ↘ worse (red), → steady, and straight ↑ / ↓ in a solid circle for a fast move. The word (*better*, *much worse*) is the tooltip, and `page` adds a one-line key at the foot of any page that shows a trend. Never draw a trend another way. Records store the level (-2 to +2), never an arrow; arrows in records written before this read with the convention they were written under (`legacy_level`). RAID's `Trend` is read with `raid_level`. On a phone, a table wider than the screen scrolls inside its card, and the key deliverables map stacks its months, one full-width column each.

## The executive summary

**Two or three sentences a stakeholder can follow without the registers.** It is a status update, not a charter: the reader knows what the project is, so do not describe it.

- **Plain language: no IDs, codes or colour names.** "Three tools were finished: a planning assistant, a notebook and a content manager", never "#67, #68 and #103 closed" or "the project is Amber".
- **Three beats:** what was achieved; where the work is heading or what is at risk, with slips as dates ("moved from end of October to early next year") and capacity as a proportion; what is needed from the reader, or that nothing is.
- **Mid-sprint, say so** ("six days into the sprint", "so far"). Read `facts.sprint_progress`; a report before the sprint ends is never worded as its outcome.
- **Draft only from the record's `facts` block**: what finished, what is in progress, the key deliverables that slipped and from when to when, the milestones reached since the last report and the next one with its state, the next release's scope, Changes awaiting a decision, the top risks in words, capacity, and who did the work by role (with leverage in a sprint update). Nothing from memory. A milestone is told as the stage reached across the work, by its stage and title, never its ID: *"proven end of Feb-26 across all three capabilities, on baseline; production planned for Feb-27, on baseline"*.

The script never writes this prose. A template can only restate the codes, which no outside reader can follow; the narrative needs judgement, so it is drafted here and confirmed by the user.

## The Essential 4, as proposed

Overall is the worst of the four; Mood (the fist of five) and On Outcome are shown but not counted. Green: aligned with the plan. Amber: not aligned, in recovery. Red: not aligned, no recovery.

| Signal | Amber | Red |
|---|---|---|
| On Time | a key deliverable planned past its baseline, or rebaselined to a later date this sprint (a move earlier is noted in the evidence, not counted) | a baseline passed on an open key deliverable, with no plan beyond it |
| On Scope | an approved Change this sprint, or more hours pulled in than committed | a Change undecided past its decision date, or a key deliverable nothing schedules |
| On Quality | a committed row without acceptance criteria, or a closure with an AC partial | a closure with an AC not met and no follow-up |
| Resources | planned over available (a stretch, never red), or 50-80% of committed hours delivered, pro-rated mid-sprint | under 50% delivered |

**People and leverage** (`wbs-manager`, operation 4g). Leverage is a person's in a sprint: the hours delivered across every project the sprint spans, estimates without AI, over the hours available that the sprint record states (`people_sprint()`, which passes the record's figures to `wbs.py people`). So the sprint update carries it, with a trend that is up when leverage rose by a tenth and strongly up from half as much again. A status report covers one project, and a project's share of anyone's capacity could only be assumed, so it shows each person's hours by role and no leverage (`people_project()`); the lines join *Resources*' evidence and never move its rating. Per person, the page shows leverage as its own figure, the role-share bar and each role with its hours; the one-line form goes to the record's facts as `people`, for the summary. Role colours are `wbs.role_colours()`, the dashboard's.

*On Scope*'s evidence also says the next planned release's scope where the WBS has releases (`wbs-manager`, operation 4f): in (with done), moved, deferred and undecided, and the Musts still undecided. It informs the reading and never moves the rating; the record's facts carry it as `next_release`.

## Outcome and measures

The status report opens, after the summary, with what the project is for and whether it is getting there. Everything comes from the project's brief, `Project Brief.md` beside its registers, read through `project-definition-manager` (TSP.14), which owns it and writes it: the outcome sentence, the done-when list, the `**Serves:**` in its header line, and the Measures table. Without that skill installed, the section says so and the report runs on.

- **Each measure is scored 0-1 like a key result:** a number by its progress from baseline to target, a habit by its rate against the target rate, a milestone done or not. An aspirational (`A`) measure is met at 0.7 of its target.
- **Pace is judged at the date the value was taken:** on pace when the score is at least the share of the time from `From` to `By` that had passed by its `As of`. A value not read within its `Every` is **stale**; a measure past its `By` below target is **past due**.
- **Trend** compares each score with the last confirmed status report's.
- **On Outcome** is proposed like the Essential 4 and confirmed or overridden the same way (`confirm --signal outcome`), but **is not counted in Overall**:

| | Rule |
|---|---|
| Green | every measure on pace and current |
| Amber | a measure behind pace, stale, or with no value yet; an aspirational one past due |
| Red | a lag measure with no value, or a committed measure past its date below target |

With no brief, or a lean brief with no Measures table, the section says so and *On Outcome* is not proposed; the report runs as before. A table that breaks the layout (a value outside a vocabulary, a number that isn't one, a date that isn't one, no lag measure) gives **findings** on the page and in the run, never a failure: fix them in the brief.

**Decisions required** lists Changes awaiting an `Outcome` (`raid-manager`), never RAID Decisions: a Decision records a choice already made. **Help required** lists open items whose DRI is not the register's author (`meta.settings.author`).

## Adding a report

The tool is meant to grow. A new report is a new command in `report.py` that:

1. reads the registers it needs, through the same helpers (`discover`, `Wbs`, `raid_entries`, the sibling tools' `--json`);
2. writes a record with a `kind`, a `facts` block in plain words and a `summary` slot, through `write_record`, which also renders the view;
3. renders its view with the shared pieces (`page`, `summary_html`, `roadmap_html`, `risks_html`, `status_chip`, `trend_chip`, `info_tip`), so every report reads as one system. Text that explains how to read a section (how a score is computed, what a threshold means) goes behind `info_tip` beside the section title, never as a caption under it; content the reader acts on stays on the page;
4. gets checks in the repository's `tests/smoke_test.py`.

Then add it to the table above.
