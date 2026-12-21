#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Create, append to, and report on a sprint's ceremony record.

    python sprint_record.py plan   <records dir> "S26.Q3.6" [--calendar <file>]
    python sprint_record.py plan   - "S26.Q3.6" --portfolio <name>     # format 2, in its records folder
    python sprint_record.py review <records dir> "S26.Q3.6"
    python sprint_record.py retro  <records dir> "S26.Q3.6"
    python sprint_record.py status <records dir> [--calendar <file>]
    python sprint_record.py goals  <records dir> [--json]
    python sprint_record.py goals  --portfolio <name> [--json]     # the portfolio's records folder
    python sprint_record.py plan-member - "S26.Q3.6" --portfolio <name> --member P.12   # a project that plans itself
    python sprint_record.py rank   --portfolio <name> [--sprint S26.Q3.6] [--json]
    python sprint_record.py hold   - "S26.Q3.6" --portfolio <name> --member P.12 --write "wbs.py set ..."

One Markdown file per sprint, holding the sprint's whole arc: `plan` creates
it, `review` records what the sprint delivered, and `retro` appends how the
sprint was worked. A sprint is the natural unit, and the three read together.

Review and retro are kept apart deliberately, as the Scrum Guide has them: the
review inspects the *result*, the retro inspects the *process, the tools and
the way of working*. `status` reads the folder back and says what is due or
outstanding, which is what lets a daily routine raise a ceremony without being
asked. `goals` reads the iteration goals back - verdicts, carried goals,
goal-linked hours - and flags a record that breaks the layout.

A sprint planned for a portfolio (`--portfolio`, from project-portfolio-manager)
is a format 2 record: its header names the portfolio, *Capacity by project*
says what each project gets of each person's one availability, each goal has a
`Level` (the portfolio, or one project), a goal raised from a project that
plans itself is a reference to that project's record, and *Records pointed to*
lists the records of the projects that planned themselves in the sitting. A
record without the header is format 1 and reads as before.

`--calendar` takes any JSON file with a `sprints` list - the agile-conventions
file `wbs.py sprints seed` writes, or a WBS register that imported it. With
it, a sprint's dates come from the calendar; without it, from the dates in the
record's heading, and failing those from the planning date plus the sprint
length.

Standard library only. Writing a whole file rather than appending to one
removes a class of error: a block written twice, or written to the wrong
record. Here the file either exists or it does not.
"""
import argparse
import glob
import json
import os
import re
import subprocess
import sys
from datetime import date, timedelta

SPRINT_DAYS = 14
DUE_IN_DAYS = 3
# Grooming runs mid-sprint, about four days before the close-out (TD.8). From
# that day until the day before the close-out, `status` says when the draft is
# not ready yet; on the close-out day the readiness check takes it over.
GROOMING_DUE_DAYS = 4
GROOMING_MINIMUM_H = 20                  # TD.8: grooming's minimum

PLAN_TEMPLATE = """# Sprint {label}
{header}
## Planning — {today}

**Capacity:** _h available_ · _h planned_
{people}{projects}
### Fist of five

Confidence in the plan, per participant. Solo: one row.

| Participant | Score (1-5) | If low, why |
|---|---|---|
|  |  |  |

### Iteration goals

One to three outcomes to protect if everything else in the sprint had to
drop: a choice made against the commitment, not a summary of it.
`ID` is G1, G2... within this sprint. `Bet` names the bet or objective from a
longer planning cycle that the goal serves (a quarter's bet, an OKR), or
nothing. `Carried from` names the earlier goal this one continues
(`S26.Q3.6 G2`), reworded or widened included. The Review answers each goal;
this table is not edited after planning.{goal_help}

{goals_table}
{goals}

### Committed items

One row per WBS row committed, qualified by scope where the sprint spans more
than one register (`Atlas#12`). `Area` is the area of life or work the item
serves, in whatever vocabulary the TSP register uses. `Goal` holds the IDs the
item serves (`G1`, `G1, G3`), or nothing.

| Item | Effort | Area | Goal | Notes |
|---|---|---|---|---|
|  |  |  |  |  |
{pointed}
### Notes

_Pending actions, blockers, anything worth saying at the retro._

## Noticed

Anything worth acting on, written down when it is noticed - at a ceremony or
mid-sprint, either is fine. The row records where it was sent, never the thing
itself: content belongs in the WBS or the RAID register.

| What | Routed to | Landed |
|---|---|---|
|  |  |  |

## Next sprint - draft

The shortlist for the sprint after this one, built up as the sprint runs and
drained at grooming. `Est.` counts only rows marked `ready` - an estimate on an
unrefined item is a guess about work nobody has described yet.

Dropping something from this list is a deliberate act, said out loud and struck
through rather than quietly deleted.

| Candidate | Where it lives | Refinement | Est. | Carried from |
|---|---|---|---|---|
|  |  |  |  |  |

**Grooming completion:** _refined_ / _listed_ · **Sufficiency:** _Xh refined_ (20h minimum, 40h target) · **Groomed:** _date, or in the closing session_

### Draft goals

Goals worth proposing at the next planning, written whenever they occur: what
you would protect if the rest of the sprint had to drop. Planning carries them into its goals table marked `draft:`; the session
confirms, rewords or drops each.

-
"""

REVIEW_TEMPLATE = """
## Review — {today}

_What the sprint delivered. Not how it was worked — that is the retro._

### Highlights

_One or two sentences: what someone reading nothing else should know._

Run the metrics twice: once to open the session, once after the decisions
below, and record the closing figures. The session changes what it measures.
Pass every register the sprint spanned:

    wbs.py metrics "<register>" ["<register>" ...] --sprint "<sprint ID>"

### Metrics

| | Value |
|---|---|
| Velocity | _n items, _h |
| Completion | _% of items, _% of hours |
| Committed vs delivered | _h committed, _h delivered |
| Carryover | _n items, _h |
| Cycle time | _ days median, over _ of _ |
| Coverage | _ |

### Effort by register

Where the sprint's effort was meant to go, and where the finished work fell,
from the per-register split `metrics` prints. Both columns are estimates, not
time logged. One register: one row, and the table says nothing new - leave it.

| Register | Committed (h) | Share | Delivered (h) | Share |
|---|---|---|---|---|
|  |  |  |  |  |

### Iteration goals

One row per goal in the planning block, by its ID. `Achieved` is Yes, Partial
or No and nothing else; the nuance goes in `Why`, with RAID IDs (`R.7`) where
a risk or issue was the cause. A goal nobody marks achieved is a commitment
nobody checks.

| ID | Goal | Achieved | Why |
|---|---|---|---|
{goals}

### Committed with known gaps

Items taken into the sprint without stating the problem, what good looks like
or an effort guess. Committing anyway is a legitimate call - priority
outranks refinement - but what became of them is the evidence for whether it
keeps working.

| Item | Gap at commitment | Outcome |
|---|---|---|
|  |  |  |

### Carryover and closure

Each item the sprint held (committed or pulled in) that did not finish gets
an outcome: carry (the next sprint), land (a named later sprint, whose
planning looks at it again), park (back to the backlog) or drop. One finished
and never closed is closed instead, and counts as delivered. The outcome and
why it did not finish are recorded on the row (`wbs.py closeout`), whose
`closeouts --sprint` prints these lines; work with no WBS row is written by
hand in the same shape.

| Item | Outcome | Target | Why it did not finish |
|---|---|---|---|
|  |  |  |  |
"""

RETRO_TEMPLATE = """
## Retrospective — {today}

_Assesses how we are working — processes and tools. Not a planning or
refinement session._

Votes are how a team converges on what matters. Record them as a count or as
participant initials, whichever the session used. Running solo, leave the
column empty — that is correct, not missing.

### What went well

| Item | Votes |
|---|---|
|  |  |

### Anything that can be improved

| Item | Votes |
|---|---|
|  |  |

### What to do differently next iteration

The actionable one, drawn from the improvements that carried the most votes —
a retro that lists everything actions nothing. Route each to where it will be
seen: the WBS for work on a deliverable, the RAID register for an action, a
risk, an issue or a decision.

| Improvement | Votes | Routed to |
|---|---|---|
|  |  |  |
"""

MONTHS = {m: i for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
     "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}

# '## Planning — 2026-09-10' / '## Retrospective — 2026-09-23'. The em dash is
# what the templates write; a hyphen is accepted so a hand-edited file still
# reads.
CEREMONY_RE = re.compile(
    r"^##[ \t]+(Planning|Review|Retrospective)[ \t]*[—-][ \t]*(\d{4}-\d{2}-\d{2})",
    re.M)
DATES_RE = re.compile(r"\((\d{1,2})-([A-Za-z]{3})[^)]*?/[ \t]*(\d{1,2})-([A-Za-z]{3})\)")
YEAR_RE = re.compile(r"\bS(\d{2})\.")


def slug(label):
    """A filename from a sprint label, keeping the ID and dropping the rest.

    'S26.Q3.6 (13-Sep / 26-Sep)' -> 'S26.Q3.6'. A label that is not a sprint
    ID is slugified whole, so this works before a team adopts the convention.
    """
    head = label.split("(")[0].strip() or label
    return re.sub(r"[^A-Za-z0-9._-]+", " ", head).strip().replace(" ", "-")


def path_for(records_dir, label):
    return os.path.join(records_dir, slug(label) + ".md")


def load_calendar(path):
    """{sprint ID: (start, end)} from any JSON file carrying a `sprints` list.

    None when no file is given. A file without the list is refused: a calendar
    the caller named and that holds nothing is a mistake worth hearing about.
    """
    if not path:
        return None
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    rows = data.get("sprints") if isinstance(data, dict) else None
    if not rows:
        sys.exit("%s holds no `sprints` list. Pass the agile-conventions file "
                 "wbs.py sprints seed wrote, or a register that imported it." % path)
    return {r["Sprint"]: (date.fromisoformat(r["Starts"]), date.fromisoformat(r["Ends"]))
            for r in rows}


def window(heading, fallback):
    """The sprint's declared dates, read from the record's heading.

    '# Sprint S26.Q3.6 (13-Sep / 26-Sep)' -> (2026-09-13, 2026-09-26). The
    heading is what the session agreed; the planning date only records when
    someone sat down, which can fall a day or two either side. The year comes
    from the sprint ID where there is one, otherwise from `fallback`.

    Returns (None, None) when the label carries no dates - valid, not an error.
    """
    m = DATES_RE.search(heading)
    if not m:
        return None, None
    y = YEAR_RE.search(heading)
    year = 2000 + int(y.group(1)) if y else (fallback or date.today()).year
    try:
        start = date(year, MONTHS[m.group(2).title()], int(m.group(1)))
        end = date(year, MONTHS[m.group(4).title()], int(m.group(3)))
    except (KeyError, ValueError):
        return None, None
    if end < start:                       # a sprint running across New Year
        end = date(year + 1, end.month, end.day)
    return start, end


FOOTER_RE = re.compile(r"^\*\*Grooming completion:\*\*.*$", re.M)
SUFFICIENCY_RE = re.compile(r"\*\*Sufficiency:\*\*\D*?(\d+(?:\.\d+)?)\s*h")
GROOMED_RE = re.compile(r"\*\*Groomed:\*\*\s*([^·\n]+)")


def grooming_state(text):
    """What the record's grooming draft shows, read from its footer line.

    Grooming's record is its output: the draft's rows and the two figures in
    its footer. Three states, which `status` and the readiness check both read:
    'not shown' (the template's placeholder, or no footer), 'below' (fewer
    refined hours than the minimum) and 'enough'. `hours` is the first figure
    after *Sufficiency*; `groomed` is the footer's *Groomed* value as written
    (a date, or 'in the closing session'), None when it says nothing.
    """
    section = text.split("## Next sprint - draft", 1)
    m = FOOTER_RE.search(section[1]) if len(section) > 1 else None
    if not m or "_Xh refined_" in m.group(0):
        return {"state": "not shown", "hours": None, "groomed": None}
    footer = m.group(0)
    h = SUFFICIENCY_RE.search(footer)
    g = GROOMED_RE.search(footer)
    groomed = g.group(1).strip() if g else None
    if groomed and groomed.startswith("_"):
        groomed = None                    # the placeholder, left unfilled
    if not h:
        return {"state": "not shown", "hours": None, "groomed": groomed}
    hours = float(h.group(1))
    return {"state": "below" if hours < GROOMING_MINIMUM_H else "enough",
            "hours": hours, "groomed": groomed}


def read_record(path, calendar=None):
    text = open(path, encoding="utf-8").read()
    rec = {"sprint": os.path.splitext(os.path.basename(path))[0],
           "planned": None, "review": None, "retro": None,
           "grooming": grooming_state(text)}
    keys = {"Planning": "planned", "Review": "review", "Retrospective": "retro"}
    for kind, iso in CEREMONY_RE.findall(text):
        key = keys[kind]
        if rec[key] is None:              # first of each wins; there is one
            rec[key] = date.fromisoformat(iso)
    # The calendar is the authority where it holds the sprint; the heading is
    # what the session wrote down when it did not.
    if calendar and rec["sprint"] in calendar:
        rec["starts"], rec["ends"] = calendar[rec["sprint"]]
    else:
        rec["starts"], rec["ends"] = window(text.split("\n", 1)[0], rec["planned"])
    return rec


def read_records(records_dir, calendar=None):
    """Every record in the folder, oldest planning session first.

    Sorted by the planning date rather than by filename: sprint IDs sort
    correctly only by luck, and a record whose label predates the convention
    does not sort against one that follows it at all.
    """
    if not os.path.isdir(records_dir):
        return []
    found = [read_record(os.path.join(records_dir, n), calendar)
             for n in sorted(os.listdir(records_dir)) if n.endswith(".md")]
    return sorted(found, key=lambda r: (r["planned"] or date.min, r["sprint"]))


def draft_goals(path):
    """The '- ' lines under '### Draft goals' in a record's draft section.

    Only that subsection is read, and only non-empty bullets: the template's
    empty '- ' is a prompt, not a goal.
    """
    text = open(path, encoding="utf-8").read()
    at = text.find("### Draft goals")
    if at < 0:
        return []
    goals = []
    for line in text[at:].split("\n")[1:]:
        if line.startswith("#"):
            break
        if line.startswith("- ") and line[2:].strip():
            goals.append(line[2:].strip())
    return goals


# --- Reading the goals back ------------------------------------------------
#
# The goals are recorded as tables so that a report can count them: hit rate,
# goals carried from sprint to sprint, and the share of committed hours that
# serve a goal. This is the one reader, so a report consumes `goals --json`
# rather than parsing Markdown of its own.

VERDICTS = ("Yes", "Partial", "No")
GOAL_ID_RE = re.compile(r"^G\d+$")
EFFORT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*h\b")

# Format 2: a record planned for a portfolio. Its header line names the
# portfolio and the format; a record without one is format 1, and still reads.
FORMAT_RE = re.compile(r"^\*\*Portfolio:\*\*\s*(.+?)\s*·\s*\*\*Format:\*\*\s*(\d+)\s*$", re.M)
PROJECTS_HEADING = "Capacity by project"
POINTED_HEADING = "Records pointed to"
LEVEL_RE = re.compile(r"^(portfolio|P\.?\d+)$")
# A goal raised from a project's own record: `P.12 S27.Q1.2 G1`.
RAISED_RE = re.compile(r"^(P\.?\d+)\s+(S\d+\.Q\d\.\d+)\s+(G\d+)$")
HOURS_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*h?\s*$")
GOALS_V1 = "| ID | Goal | Done when | Bet | Carried from |\n|---|---|---|---|---|"
GOALS_V2 = ("| ID | Goal | Level | Done when | Bet | Carried from | Raised from |\n"
            "|---|---|---|---|---|---|---|")
GOAL_HELP_V2 = """
`Level` is `portfolio`, or the project the goal belongs to (`P.12`). A goal
raised from a project that plans itself is a reference to its record's goal,
`Raised from` `P.12 S27.Q1.2 G1`: its verdict and hours are read from there
and counted once, so no committed item here serves it."""


def record_format(text):
    """(portfolio, format) from a record's header; (None, 1) for format 1."""
    m = FORMAT_RE.search(text.split("## Planning", 1)[0])
    return (m.group(1).strip(), int(m.group(2))) if m else (None, 1)


def project_code(ref):
    """A project's reference as one form: `P.12`, `P12`, `P 012` -> `P12`."""
    text = (ref or "").strip()
    m = re.match(r"^P\.?\s?0*(\d+)$", text)
    return "P%d" % int(m.group(1)) if m else text


def block(text, name):
    """The text of one '## <name>' block, up to the next '## ' heading."""
    m = re.search(r"^##[ \t]+%s\b.*$" % name, text, re.M)
    if not m:
        return None
    nxt = re.search(r"^##[ \t]", text[m.end():], re.M)
    return text[m.end():m.end() + nxt.start()] if nxt else text[m.end():]


def table(text, heading):
    """The first pipe table under '### <heading>', as (header, rows).

    Rows that are empty in every cell are the template's prompt, not data.
    """
    if text is None:
        return None, []
    at = text.find("### " + heading)
    if at < 0:
        return None, []
    lines = []
    for line in text[at:].split("\n")[1:]:
        if line.startswith("#"):
            break
        if line.startswith("|"):
            lines.append(line)
        elif lines:
            break
    if len(lines) < 2:
        return None, []

    def cells(line):
        return [c.strip() for c in line.strip().strip("|").split("|")]

    header = cells(lines[0])
    rows = []
    for line in lines[2:]:
        values = cells(line)
        if not any(values):
            continue
        rows.append({h: (values[i] if i < len(values) else "") for i, h in enumerate(header)})
    return header, rows


def unbold(cell):
    return cell[2:-2].strip() if cell.startswith("**") and cell.endswith("**") else cell


def read_goals(path):
    """One record's goals, verdicts and goal-linked hours, plus what breaks the
    layout. A record written before goals had IDs is reported as unstructured,
    never guessed at: a hit rate built on guesses is worse than a gap."""
    text = open(path, encoding="utf-8").read()
    sprint = os.path.splitext(os.path.basename(path))[0]
    portfolio, fmt = record_format(text)
    out = {"sprint": sprint, "structured": False, "goals": [], "highlights": None,
           "hours": None, "findings": [], "format": fmt, "portfolio": portfolio,
           "capacity": None, "pointed": []}
    planning, review = block(text, "Planning"), block(text, "Review")
    if fmt >= 2:
        cap = capacity(planning)
        by_person, over = allocation(cap)
        out["capacity"] = {"available": cap["available"], "planned": cap["planned"],
                           "projects": cap["projects"], "by_person": by_person}
        out["findings"] += over
        _, pointed = table(planning, POINTED_HEADING)
        for r in pointed:
            rec = r.get("Record", "").strip("` ")
            out["pointed"].append({"project": r.get("Project", ""), "record": rec})
            full = rec if os.path.isabs(rec) else os.path.join(os.path.dirname(os.path.abspath(path)), rec)
            if rec and not os.path.exists(full):
                out["findings"].append("records pointed to: %s's record %s is not there" % (r.get("Project"), rec))
    header, rows = table(planning, "Iteration goals")
    if not header or "ID" not in header:
        return out
    out["structured"] = True
    find = out["findings"]

    goals = {}
    for r in rows:
        gid = r.get("ID", "")
        if not GOAL_ID_RE.match(gid):
            find.append("planning: goal ID %r is not G1, G2..." % gid)
            continue
        if r.get("Goal", "").lower().startswith("draft:"):
            find.append("%s is still marked draft:" % gid)
        level = r.get("Level", "") or "portfolio"
        if fmt >= 2 and not LEVEL_RE.match(level):
            find.append("%s: level %r is not portfolio or a project (P.12)" % (gid, level))
        raised = r.get("Raised from", "")
        if raised and not RAISED_RE.match(raised):
            find.append("%s: raised from %r is not a project's goal (P.12 S27.Q1.2 G1)" % (gid, raised))
        goals[gid] = {"id": gid, "goal": r.get("Goal", ""),
                      "done_when": r.get("Done when", ""),
                      "bet": r.get("Bet", ""),
                      "carried_from": r.get("Carried from", ""),
                      "level": level if fmt >= 2 else "portfolio",
                      "raised_from": raised, "source": None,
                      "achieved": None, "why": None}

    if review is not None:
        _, answers = table(review, "Iteration goals")
        answered = set()
        for r in answers:
            gid = r.get("ID", "")
            if gid not in goals:
                find.append("review answers %r, which planning does not hold" % gid)
                continue
            answered.add(gid)
            verdict = unbold(r.get("Achieved", ""))
            goals[gid]["achieved"] = verdict or None
            goals[gid]["why"] = r.get("Why", "")
            if goals[gid]["raised_from"] and not verdict:
                continue                  # its verdict is its project's record's
            if not verdict:
                find.append("%s is unanswered" % gid)
            elif verdict not in VERDICTS:
                find.append("%s: %r is not Yes / Partial / No" % (gid, verdict))
        for gid in goals:
            if gid not in answered and not goals[gid]["raised_from"]:
                find.append("%s has no row in the review" % gid)
        hl = review.split("### Highlights", 1)
        if len(hl) == 2:
            # One paragraph: the metrics' instructions follow it in the template.
            body = hl[1].split("###", 1)[0].strip().split("\n\n", 1)[0].strip()
            out["highlights"] = body if body and not body.startswith("_") else None
    out["goals"] = list(goals.values())

    cheader, committed = table(planning, "Committed items")
    if cheader and "Goal" in cheader:
        total = linked = 0.0
        unestimated = 0
        by_goal = {}
        for r in committed:
            item = r.get("Item", "")
            # A struck-through row was dropped; an all-bold row is a subtotal
            # heading over the rows beneath it, and counting it double-counts.
            if item.startswith("~~") or (item.startswith("**") and item.endswith("**")):
                continue
            serves = [g.strip() for g in r.get("Goal", "").split(",") if g.strip()]
            for g in serves:
                if g not in goals:
                    find.append("committed item names %s, which planning does not hold" % g)
                elif goals[g]["raised_from"]:
                    find.append("committed item %r serves %s, which is raised from %s: its hours "
                                "are counted in that record, once" % (item[:40], g, goals[g]["raised_from"]))
            serves = [g for g in serves if not (g in goals and goals[g]["raised_from"])]
            m = EFFORT_RE.search(r.get("Effort", ""))
            if not m:
                unestimated += 1
                continue
            hours = float(m.group(1))
            total += hours
            if serves:
                linked += hours
            for g in serves:
                by_goal[g] = by_goal.get(g, 0.0) + hours
        out["hours"] = {"committed": total, "goal_linked": linked,
                        "unestimated_rows": unestimated, "by_goal": by_goal}
    else:
        find.append("committed items have no Goal column")
    return out


def resolve_raised(results, records_of):
    """A raised goal's verdict and hours, from its project's own record.
    `records_of(ref)` gives a project's records folder, or None; a record that
    can't be found is named as not read, never guessed."""
    for r in results:
        for g in r["goals"]:
            m = RAISED_RE.match(g.get("raised_from") or "")
            if not m:
                continue
            folder = records_of(m.group(1)) if records_of else None
            path = path_for(folder, m.group(2)) if folder else None
            if not path or not os.path.exists(path):
                g["source"] = {"record": path, "read": False,
                               "reason": "no records folder known for %s" % m.group(1) if not folder
                               else "%s has no record %s" % (m.group(1), m.group(2))}
                continue
            theirs = read_goals(path)
            match = [x for x in theirs["goals"] if x["id"] == m.group(3)]
            if not match:
                g["source"] = {"record": path, "read": False, "reason": "%s holds no %s" % (m.group(2), m.group(3))}
                continue
            g["achieved"] = match[0]["achieved"]
            g["source"] = {"record": path, "read": True,
                           "hours": (theirs["hours"] or {}).get("by_goal", {}).get(m.group(3))}


def cmd_goals(records_dir, as_json, records_of=None):
    if not os.path.isdir(records_dir):
        sys.exit("%s is not a folder." % records_dir)
    records = read_records(records_dir)
    results = [read_goals(path_for(records_dir, r["sprint"])) for r in records]
    resolve_raised(results, records_of)
    known = {(r["sprint"], g["id"]) for r in results for g in r["goals"]}
    for r in results:
        for g in r["goals"]:
            ref = g["carried_from"].split()
            if ref and (len(ref) != 2 or tuple(ref) not in known):
                r["findings"].append("%s carried from %r, which no record holds"
                                     % (g["id"], g["carried_from"]))
    if as_json:
        print(json.dumps(results, indent=2, ensure_ascii=False))
        return 1 if any(r["findings"] for r in results) else 0

    for r in results:
        if not r["structured"]:
            print("%s  unstructured - written before goals had IDs" % r["sprint"])
            continue
        verdicts = ", ".join("%s %s" % (g["id"], g["achieved"] or "open") for g in r["goals"])
        line = "%s  %s" % (r["sprint"], verdicts or "no goals")
        bets = ["%s %s" % (g["id"], g["bet"]) for g in r["goals"] if g["bet"]]
        if bets:
            line += "  | bets: %s" % ", ".join(bets)
        carried = [g["id"] for g in r["goals"] if g["carried_from"]]
        if carried:
            line += "  | carried: %s" % ", ".join(carried)
        raised = ["%s from %s%s" % (g["id"], g["raised_from"], "" if (g["source"] or {}).get("read") else ", not read")
                  for g in r["goals"] if g.get("raised_from")]
        if raised:
            line += "  | raised: %s" % ", ".join(raised)
        h = r["hours"]
        if h and h["committed"]:
            line += "  | goal focus %g of %gh (%d%%)" % (
                h["goal_linked"], h["committed"], round(100 * h["goal_linked"] / h["committed"]))
            if h["unestimated_rows"]:
                line += ", %d row(s) unestimated" % h["unestimated_rows"]
        print(line)
        for name, e in sorted(((r.get("capacity") or {}).get("by_person") or {}).items()):
            print("    capacity: %s %s available, %gh allocated by project%s" % (
                name or "(the capacity line)", "?" if e["available"] is None else "%gh" % e["available"],
                e["allocated"], ", %gh not allocated" % e["unallocated"] if e.get("unallocated") else ""))
        for f in r["findings"]:
            print("    ! %s" % f)
    return 1 if any(r["findings"] for r in results) else 0


def dated(label, calendar):
    """The label with the sprint's dates appended, when the calendar has them
    and the label does not already carry its own."""
    if not calendar or DATES_RE.search(label) or slug(label) not in calendar:
        return label
    start, end = calendar[slug(label)]
    return "%s (%d-%s / %d-%s)" % (label.strip(), start.day, start.strftime("%b"),
                                   end.day, end.strftime("%b"))


CAPACITY_HEADING = "Capacity by person"


def capacity(planning):
    """The sprint's capacity from its Planning block: {"available", "planned",
    "people"}, where people is {name: hours} from a team's table and empty for
    a solo record, whose one line is the only person's."""
    out = {"available": None, "planned": None, "people": {}}
    if not planning:
        return out
    m = re.search(r"\*\*Capacity:\*\*\s*([\d.]+)h available\s*·\s*([\d.]+)h planned", planning)
    if m:
        out["available"], out["planned"] = float(m.group(1)), float(m.group(2))
    _, rows = table(planning, CAPACITY_HEADING)
    for r in rows:
        hit = re.match(r"^\s*(\d+(?:\.\d+)?)\s*h?\s*$", r.get("Hours", ""))
        if r.get("Person") and hit:
            out["people"][unbold(r["Person"])] = float(hit.group(1))
    # Format 2: what each project gets of each person's one availability.
    out["projects"] = []
    _, rows = table(planning, PROJECTS_HEADING)
    for r in rows:
        hit = HOURS_RE.match(r.get("Hours", ""))
        if r.get("Project") and hit:
            out["projects"].append({"project": project_code(unbold(r["Project"])),
                                    "person": unbold(r.get("Person", "")), "hours": float(hit.group(1))})
    return out


def allocation(cap):
    """({person: {available, allocated, unallocated, projects}}, findings).

    Each person has one availability across every project (the stated figure
    counts): allocations above it are raised, below it the difference is time
    not allocated. A solo record's capacity line is its one person's."""
    rows = cap.get("projects") or []
    avail = dict(cap.get("people") or {})
    if not avail and cap.get("available") is not None:
        names = {r["person"] for r in rows if r["person"]}
        avail = {(names.pop() if len(names) == 1 else ""): cap["available"]}
    solo = list(avail)[0] if len(avail) == 1 else None
    out, find = {}, []
    for name, hours in avail.items():
        out[name] = {"available": hours, "allocated": 0.0, "projects": {}}
    for r in rows:
        name = r["person"] or (solo if solo is not None else "")
        e = out.setdefault(name, {"available": None, "allocated": 0.0, "projects": {}})
        e["allocated"] = round(e["allocated"] + r["hours"], 2)
        e["projects"][r["project"]] = round(e["projects"].get(r["project"], 0.0) + r["hours"], 2)
    for name, e in out.items():
        who = name or "the capacity line"
        if e["available"] is None:
            find.append("capacity by project: %s has hours by project but no availability" % who)
            e["unallocated"] = None
        else:
            if e["allocated"] > e["available"] + 1e-9:
                find.append("capacity by project: %s is allocated %gh against %gh available, %gh over"
                            % (who, e["allocated"], e["available"], round(e["allocated"] - e["available"], 2)))
            e["unallocated"] = round(max(0.0, e["available"] - e["allocated"]), 2) if rows else None
    return out, find


def cmd_plan(records_dir, label, calendar, people=None, portfolio=None):
    """`portfolio`, when the sprint is planned for one: (label, owner, members,
    [project refs planned here]); the record is then format 2."""
    path = path_for(records_dir, label)
    if os.path.exists(path):
        sys.exit("%s already exists. A sprint gets one record; append the retro "
                 "to it with the retro command rather than planning twice." % path)
    # Draft goals are written into the sprint that is ending, so they come from
    # the latest record, read before this one exists.
    previous = read_records(records_dir)
    carried = draft_goals(path_for(records_dir, previous[-1]["sprint"])) if previous else []
    v2 = portfolio is not None
    if v2:
        rows = "\n".join("| G%d | draft: %s | portfolio |  |  |  |  |" % (i, g.replace("|", "/"))
                         for i, g in enumerate(carried, 1)) or "|  |  |  |  |  |  |  |"
    else:
        rows = "\n".join("| G%d | draft: %s |  |  |  |" % (i, g.replace("|", "/"))
                         for i, g in enumerate(carried, 1)) or "|  |  |  |  |  |"
    if v2 and not people:
        people = ", ".join(portfolio[2])
    # A team's capacity is each person's, and the line above is their sum; a
    # solo sprint keeps the line alone, which is that one person's.
    names = [n.strip() for n in (people or "").split(",") if n.strip()]
    table_ = ("\n### %s\n\nEach person's hours this sprint, without AI. They add up to the line above.\n\n"
              "| Person | Hours |\n|---|---|\n%s\n" % (CAPACITY_HEADING, "\n".join("| %s |  |" % n for n in names))
              ) if len(names) > 1 else ""
    projects = pointed = ""
    if v2:
        who = portfolio[1] if len(names) <= 1 else ""
        projects = ("\n### %s\n\nWhat each project planned here gets of each person's hours. A person's rows "
                    "add up to their availability at most; what is left is time not allocated.\n\n"
                    "| Project | Person | Hours |\n|---|---|---|\n%s\n"
                    % (PROJECTS_HEADING, "\n".join("| %s | %s |  |" % (ref, who) for ref in portfolio[3])
                       or "|  |  |  |"))
        pointed = ("\n### %s\n\nEach project that planned itself in this sitting, and the path to its record.\n\n"
                   "| Project | Record |\n|---|---|\n|  |  |\n" % POINTED_HEADING)
    os.makedirs(records_dir, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(PLAN_TEMPLATE.format(
            label=dated(label, calendar), today=date.today().isoformat(), goals=rows, people=table_,
            header="\n**Portfolio:** %s · **Format:** 2\n" % portfolio[0] if v2 else "",
            projects=projects, pointed=pointed,
            goal_help=GOAL_HELP_V2 if v2 else "", goals_table=GOALS_V2 if v2 else GOALS_V1))
    print("Created %s" % path)
    if carried:
        print("  %d draft goal(s) carried from %s - confirm, reword or drop each."
              % (len(carried), previous[-1]["sprint"]))
    print("  Fill capacity, goals and committed items live with the user.")
    return 0


# The record has two kinds of section. Planning, Review and Retrospective are
# events, written once and never touched again, and their order is the sprint's
# arc. Noticed and the draft are living: they accumulate from the day the sprint
# opens until grooming drains them. So a block cannot simply be appended - it
# has to land before the living sections, or the arc reads Planning, Noticed,
# draft, Review, which is not a chronology of anything.
LIVING_SECTIONS = ("## Noticed", "## Next sprint - draft")


def add_block(path, block):
    """Insert a ceremony block after the arc and before the living sections."""
    text = open(path, encoding="utf-8").read()
    cuts = [text.index(h) for h in LIVING_SECTIONS if h in text]
    if not cuts:                              # a record without the sections
        with open(path, "a", encoding="utf-8", newline="\n") as fh:
            fh.write(block)
        return
    at = min(cuts)
    merged = text[:at].rstrip("\n") + "\n" + block.rstrip("\n") + "\n\n" + text[at:]
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(merged)


def cmd_review(records_dir, label):
    path = path_for(records_dir, label)
    if not os.path.exists(path):
        sys.exit("%s does not exist. The sprint was never planned, or the label "
                 "does not match the one planning used." % path)
    text = open(path, encoding="utf-8").read()
    if "## Review" in text:
        sys.exit("%s already has a review. Edit it rather than appending a "
                 "second one." % path)
    if "## Retrospective" in text:
        # Chronology is the file's whole value: planning, review, retro.
        sys.exit("%s already has a retrospective, so a review appended now would "
                 "read out of order. Add the review above it by hand." % path)
    # The goals are pre-filled by ID from planning, so the session answers
    # them rather than copying a table by hand.
    _, planned = table(block(text, "Planning"), "Iteration goals")
    rows = "\n".join("| %s | %s |  |  |" % (g.get("ID", ""), g.get("Goal", ""))
                     for g in planned if g.get("ID")) or "|  |  |  |  |"
    add_block(path, REVIEW_TEMPLATE.format(today=date.today().isoformat(), goals=rows))
    print("Added the review to %s" % path)
    print("  Fill the highlights, metrics, goals and carryover decisions live,")
    print("  then run the goals command to check the record reads.")
    return 0


def cmd_retro(records_dir, label):
    path = path_for(records_dir, label)
    if not os.path.exists(path):
        sys.exit("%s does not exist. The sprint was never planned, or the label "
                 "does not match the one planning used." % path)
    text = open(path, encoding="utf-8").read()
    if "## Retrospective" in text:
        sys.exit("%s already has a retrospective. Edit it rather than appending "
                 "a second one." % path)
    add_block(path, RETRO_TEMPLATE.format(today=date.today().isoformat()))
    print("Added the retrospective to %s" % path)
    print("  Fill the three questions live with the user.")
    return 0


def cmd_status(records_dir, as_of, length, due_in, calendar):
    """Say what is due or outstanding, in sentences a daily routine can read out.

    Deliberately narrow: this answers "was a ceremony due and never recorded",
    which nothing else can see. Whether one is *scheduled* is a calendar
    question, for whoever has wired one in.
    """
    records = read_records(records_dir, calendar)
    if not records:
        print("No sprint has ever been recorded in %s." % records_dir)
        print("Nothing is overdue, because nothing has been planned - but that "
              "also means no sprint is currently open.")
        return 0

    r = records[-1]
    end = r["ends"]
    if end is None and r["planned"] is not None:
        end = r["planned"] + timedelta(days=length)

    if end is None:
        print("%s is the latest record and carries no dates, so whether a "
              "ceremony is due cannot be told from it." % r["sprint"])
        return 0

    over = (as_of - end).days             # negative while the sprint is open
    # The close-out comes first in the cycle, so it is reported first. Both it
    # and the retro close the same sprint; neither substitutes for the other.
    if r["review"] is None and (over > 0 or -over <= due_in):
        if over > 0:
            finding = ("%s ended %s and has no close-out - %d day%s overdue. "
                       "Planning the next sprint without it is planning blind."
                       % (r["sprint"], end, over, "" if over == 1 else "s"))
        else:
            finding = ("%s ends %s. The close-out is due that day, then the "
                       "retro." % (r["sprint"], end))
    elif r["retro"] is None:
        if over > 0:
            finding = ("%s ended %s and has no retrospective - %d day%s overdue."
                       % (r["sprint"], end, over, "" if over == 1 else "s"))
        elif -over <= due_in:
            finding = "%s ends %s. The retrospective is due." % (r["sprint"], end)
        else:
            finding = None
    elif over > 0:
        finding = ("%s closed on %s. No sprint has been planned since - %d day%s "
                   "without one." % (r["sprint"], r["retro"], over,
                                     "" if over == 1 else "s"))
    elif -over <= due_in:
        finding = "%s ends %s. The next sprint needs planning." % (r["sprint"], end)
    else:
        finding = None

    groom = grooming_line(r, end, as_of)
    if finding is None and groom is None:
        print("No ceremony is due or outstanding. %s runs to %s."
              % (r["sprint"], end))
        return 0
    if finding:
        print(finding)
    if groom:
        print(groom)
    if finding:
        # The close-out and the readiness check share one session on the
        # sprint's last day, followed by the retro; planning is the next day.
        print("The close-out shares its session with sprint-planning-precheck: "
              "close the sprint first, then check readiness.")
    return 0


def cmd_grooming(records_dir, as_json, calendar=None):
    """The latest record's grooming state: what the readiness check reads."""
    records = read_records(records_dir, calendar)
    if not records:
        sys.exit("No sprint has been recorded in %s." % records_dir)
    r = records[-1]
    g = dict(r["grooming"], sprint=r["sprint"], minimum=GROOMING_MINIMUM_H)
    if as_json:
        print(json.dumps(g))
        return 0
    if g["state"] == "not shown":
        print("%s: the draft's footer has no figures: not groomed yet." % r["sprint"])
    else:
        print("%s: %gh refined, %s the %dh minimum%s." % (
            r["sprint"], g["hours"], "under" if g["state"] == "below" else "at or over",
            GROOMING_MINIMUM_H, "; groomed %s" % g["groomed"] if g["groomed"] else ""))
    return 0


def grooming_line(r, end, as_of):
    """One sentence when grooming is due and its draft is not ready, else None.

    Speaks only from GROOMING_DUE_DAYS before the close-out to the day before
    it, while there is still a day to groom in. On the close-out day the
    readiness check reads the same state, and TD.8's fallback applies.
    """
    to_end = (end - as_of).days
    g = r.get("grooming") or {"state": "not shown"}
    if not 1 <= to_end <= GROOMING_DUE_DAYS or g["state"] == "enough":
        return None
    if g["state"] == "below":
        shows = ("shows %gh refined, under the %dh minimum"
                 % (g["hours"], GROOMING_MINIMUM_H))
    else:
        shows = "has no figures yet"
    return ("Grooming is due: %s's draft %s, and the close-out is on %s. If it "
            "is not groomed by then, grooming runs in the closing session, "
            "after the close-out." % (r["sprint"], shows, end))


# --- A portfolio's members in the sitting ---------------------------------------
#
# A project that plans itself is planned in the portfolio's sitting all the
# same: its record is written in its own folder, by its own copy of this tool
# where it has one, and the portfolio's record points to it. Every member,
# watched ones included, is ranked beside the hours it takes, because they
# compete for the same hours and attention.

OWN_RECORDS = "Sprints"         # a project's own records: its management folder's Sprints folder


def member_scopes(member):
    """The scopes of a member's WBS registers: how a record names its items."""
    out = []
    for p in (member.get("registers") or {}).get("wbs") or []:
        try:
            with open(p, encoding="utf-8") as fh:
                scope = (json.load(fh).get("meta") or {}).get("scope")
        except (OSError, ValueError):
            continue
        if scope:
            out.append(scope)
    return out


def committed_hours(path, scopes=None):
    """A record's committed hours, or only those of the items naming one of
    `scopes`; None when there is no record, which is not the same as nothing
    committed."""
    if not path or not os.path.exists(path):
        return None
    text = open(path, encoding="utf-8").read()
    _, rows = table(block(text, "Planning"), "Committed items")
    total = 0.0
    for r in rows:
        item = r.get("Item", "")
        if item.startswith("~~") or (item.startswith("**") and item.endswith("**")):
            continue
        if scopes is not None and not any(item.replace("**", "").strip().lower().startswith(s.lower())
                                          for s in scopes):
            continue
        hit = EFFORT_RE.search(r.get("Effort", ""))
        total += float(hit.group(1)) if hit else 0.0
    return round(total, 2)


def find_own_copy(tools):
    """The project's own sprint_record.py, somewhere under its tools folder."""
    if not tools or not os.path.isdir(tools):
        return None
    top = tools.rstrip(os.sep).count(os.sep)
    for here, dirs, files in os.walk(tools):
        if here.count(os.sep) - top >= 5:
            dirs[:] = []
        if "sprint_record.py" in files:
            return os.path.join(here, "sprint_record.py")
    return None


def point_to(portfolio_record, ref, record):
    """Add `| <ref> | <record> |` to the portfolio record's Records pointed to."""
    text = open(portfolio_record, encoding="utf-8").read()
    try:
        rel = os.path.relpath(record, os.path.dirname(portfolio_record))
    except ValueError:                                  # another drive
        rel = record
    rel = rel.replace("\\", "/")
    at = text.find("### " + POINTED_HEADING)
    if at < 0:
        return False
    head = text[at:]
    line = "| %s | %s |" % (ref, rel)
    if line in head.split("\n### ", 1)[0]:
        return True
    if "| Project | Record |\n|---|---|\n|  |  |" in head:
        head = head.replace("|  |  |", line, 1)
    else:
        head = head.replace("| Project | Record |\n|---|---|\n", "| Project | Record |\n|---|---|\n%s\n" % line, 1)
    with open(portfolio_record, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text[:at] + head)
    return True


def cmd_plan_member(args):
    """A project that plans itself, planned in the portfolio's sitting. Its
    record is written in its own folder, by its own copy of this tool where it
    has one, and the portfolio's record points to it. A register is written
    only by the tools installed with it."""
    PF = portfolio_module()
    data, reg = PF.load(args.project_register)
    pf = PF.find(data, args.portfolio)
    sprint = slug(args.label)
    want = PF.normal_ref(args.member)
    members = PF.members_of(data, reg, pf, sprint if PF.SPRINT.match(sprint) else None)
    m = next((x for x in members if x["ref"] == want), None)
    if not m:
        sys.exit("%s is not a member of %s at %s." % (want, PF.label(pf), sprint))
    if m["mark"] != PF.OWN:
        sys.exit("%s is %s in %s: %s" % (m["name"], m["mark"], PF.label(pf),
                 "its items go in the portfolio's own record" if m["mark"] == PF.PLANNED
                 else "its team plans it; the portfolio only reads it"))
    if not m["reached"] or not m["prjmgm"]:
        sys.exit("%s can't be written to: %s" % (m["name"], m["reason"] or "it has no management folder"))
    records = m["records"] or os.path.join(m["prjmgm"], OWN_RECORDS)
    calendar = PF.rel_path(reg, pf.get("Conventions"))
    own = find_own_copy(m["tools"])
    if own and not m["trusted"]:
        sys.exit("%s has its own tools (%s) but they are not trusted: set its row's Trusted to Y "
                 "(prj.py set --trusted Y) to run them, or its team writes its record." % (m["name"], own))
    if own:
        out = subprocess.run([sys.executable, own, "plan", records, args.label], capture_output=True, text=True,
                             encoding="utf-8", env=dict(os.environ, PYTHONIOENCODING="utf-8"))
        print(out.stdout.strip() or out.stderr.strip())
        if out.returncode:
            return out.returncode
        print("  written by its own copy: %s" % own)
    else:
        os.makedirs(records, exist_ok=True)
        code = cmd_plan(records, args.label, load_calendar(calendar) if calendar and os.path.isfile(calendar)
                        else None, ", ".join(m["team"]) or None)
        if code:
            return code
        print("  it has no tools of its own, so this copy wrote it")
    record = path_for(records, args.label)
    folder = args.records_dir if args.records_dir not in (None, "-") else PF.rel_path(reg, pf.get("Records"))
    mine = path_for(folder, args.label) if folder else None
    if mine and os.path.exists(mine) and point_to(mine, m["ref"], record):
        print("  %s's record points to it, under Records pointed to." % PF.label(pf))
    else:
        print("  Plan %s's record, then point to this one: | %s | %s |" % (PF.label(pf), m["ref"], record))
    return 0


NOTICED_TABLE = "| What | Routed to | Landed |\n|---|---|---|\n"


def add_noticed(path, what, routed):
    """A row in the record's Noticed table, in place of its empty prompt row."""
    text = open(path, encoding="utf-8").read()
    at = text.find("## Noticed")
    head = text.find(NOTICED_TABLE, at) if at >= 0 else -1
    if head < 0:
        return False
    start = head + len(NOTICED_TABLE)
    rows_end = start
    while text.startswith("|", rows_end):
        rows_end = text.index("\n", rows_end) + 1 if "\n" in text[rows_end:] else len(text)
    rows = text[start:rows_end]
    line = "| %s | %s |  |\n" % (what.replace("|", "/"), routed.replace("|", "/"))
    rows = rows.replace("|  |  |  |\n", "", 1) + line
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text[:start] + rows + text[rows_end:])
    return True


def cmd_hold(args):
    """A write the project's own tools must make, and can't here: held in the
    portfolio's record, in Noticed, so it is raised rather than lost and never
    made by a copy that wasn't installed with the register."""
    PF = portfolio_module()
    data, reg = PF.load(args.project_register)
    pf = PF.find(data, args.portfolio)
    sprint = slug(args.label)
    want = PF.normal_ref(args.member)
    m = next((x for x in PF.members_of(data, reg, pf, sprint if PF.SPRINT.match(sprint) else None)
              if x["ref"] == want), None)
    if not m:
        sys.exit("%s is not a member of %s at %s." % (want, PF.label(pf), sprint))
    folder = args.records_dir if args.records_dir not in (None, "-") else PF.rel_path(reg, pf.get("Records"))
    record = path_for(folder, args.label)
    if not os.path.exists(record):
        sys.exit("%s has no record for %s yet: plan it first." % (PF.label(pf), sprint))
    what = "Held for %s: `%s` - its own tools could not run here" % (m["name"], args.write.strip())
    if not add_noticed(record, what, "%s's own tools, with its team" % m["ref"]):
        sys.exit("%s has no Noticed table to hold it in." % record)
    print("Held in %s, under Noticed: %s" % (record, what))
    print("  Raise it at the sitting; mark it Landed once its own tools have made the write.")
    return 0


def cmd_rank(args):
    """Every member ranked, watched ones included, beside the hours each takes
    this sprint: they compete for the same hours and attention. The ranking is
    an input; the user decides. A member that ranks below a planned-here one
    but takes more hours is raised - the answer is a conversation with its team
    or a decision about the involvement, never an edit to its registers."""
    PF = portfolio_module()
    import schema as PS
    data, reg = PF.load(args.project_register)
    pf = PF.find(data, args.portfolio)
    sprint = args.sprint or PF.current_sprint(pf, reg)
    rows = {"P.%s" % r.get("ID"): r for r in data.get("projects") or []}
    mine = path_for(PF.rel_path(reg, pf.get("Records")) or "", sprint) if sprint else None
    out = []
    for m in PF.members_of(data, reg, pf, sprint):
        row = rows.get(m["ref"]) if not m["ref"].count("#") else None
        score = PS.score(row) if row else PS.score({"Urgency": m.get("urgency"), "Importance": m.get("importance")})
        if m["mark"] == PF.PLANNED:
            hours, src = committed_hours(mine, member_scopes(m)), "this record"
        elif m.get("home_records"):
            own = m["home_records"] == m.get("records")
            hours, src = (committed_hours(path_for(m["home_records"], sprint), None if own else member_scopes(m)),
                          "its home's record")
        else:
            hours, src = committed_hours(path_for(m["records"], sprint) if m.get("records") else None), "its own record"
        out.append({"ref": m["ref"], "name": m["name"], "mark": m["mark"], "score": score,
                    "hours": hours, "source": src, "reached": m["reached"]})
    out.sort(key=lambda x: (x["score"] is None, -(x["score"] or 0), x["ref"]))
    for i, x in enumerate(out):
        above = [y for y in out[:i] if y["mark"] == PF.PLANNED and y["hours"] is not None]
        x["raised"] = [y["ref"] for y in above if x["mark"] != PF.PLANNED and x["hours"] is not None
                       and x["hours"] > y["hours"]]
    if args.json:
        print(json.dumps({"portfolio": PF.label(pf), "sprint": sprint, "members": out}, indent=2, ensure_ascii=False))
        return 0
    print("%s, %s: every member ranked by score, with the hours each takes this sprint" % (PF.label(pf), sprint))
    for i, x in enumerate(out, 1):
        print("  %2d. %-12s %-30s %-13s %5s  %s" % (
            i, x["ref"], (x["name"] or "")[:30], x["mark"], "" if x["score"] is None else x["score"],
            "%gh (%s)" % (x["hours"], x["source"]) if x["hours"] is not None else "hours unknown: no record for %s yet" % sprint))
        if x["raised"]:
            print("      ! ranks below %s but takes more hours: a conversation with its team, or a decision "
                  "about the involvement, recorded as a decision" % ", ".join(x["raised"]))
    return 0


def portfolio_module():
    """project-portfolio-manager's portfolio.py, installed beside this tool."""
    here = os.path.dirname(os.path.realpath(__file__))
    skills = os.path.dirname(os.path.dirname(here))
    found = next((os.path.abspath(p) for p in [os.path.join(skills, "project-portfolio-manager")] + sorted(
        glob.glob(os.path.join(skills, "..", "*", "project-portfolio-manager"))) if os.path.isdir(p)), None)
    if not found:
        sys.exit("--portfolio needs project-portfolio-manager (TSP.19), not installed beside this tool.")
    scripts = os.path.join(found, "scripts")
    if scripts not in sys.path:
        sys.path.append(scripts)
    import portfolio as PF
    return PF


def project_records(name, register=None):
    """ref -> a member's own records folder, for raised goals."""
    PF = portfolio_module()
    data, reg = PF.load(register)
    members = PF.members_of(data, reg, PF.find(data, name))
    folders = {project_code(m["ref"]): m["records"] for m in members}
    return lambda ref: folders.get(project_code(ref))


def portfolio_records(name, register=None, json_out=False):
    """A portfolio's sprint records folder, from the Project Register. The run
    opens with the registers the portfolio reaches, as every `--portfolio`
    command does; to stderr when stdout is JSON."""
    PF = portfolio_module()
    pf, _members = PF.for_command(name, None, register, json_out=json_out)
    records = PF.records_dir(pf, register)
    if not records:
        sys.exit("%s names no Records folder." % PF.label(pf))
    return records


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command")
    s = sub.add_parser("plan", help="create the sprint's record")
    s.add_argument("records_dir", help="the records folder; - for the portfolio's, with --portfolio")
    s.add_argument("label", help='a sprint ID, e.g. "S26.Q3.6", or a label '
                                 'with dates, e.g. "S26.Q3.6 (13-Sep / 26-Sep)"')
    s.add_argument("--calendar", metavar="FILE",
                   help="JSON with a `sprints` list; dates the heading from it")
    s.add_argument("--people", metavar="NAMES",
                   help="the core team, comma-separated; with more than one, the record "
                        "gets a Capacity by person table")
    s.add_argument("--portfolio", metavar="NAME",
                   help="plan for this portfolio (project-portfolio-manager): a format 2 record, with "
                        "capacity by project for its planned-here members; its records folder and "
                        "calendar unless given")
    s.add_argument("--project-register", dest="project_register")
    for name, helptext in (("review", "append what the sprint delivered"),
                           ("retro", "append how the sprint was worked")):
        s = sub.add_parser(name, help=helptext)
        s.add_argument("records_dir")
        s.add_argument("label", help='the sprint ID planning used, e.g. "S26.Q3.6"')
    s = sub.add_parser("plan-member", help="a project that plans itself: its record in its own folder")
    s.add_argument("records_dir", help="the portfolio's records folder, or - for its own")
    s.add_argument("label")
    s.add_argument("--portfolio", required=True)
    s.add_argument("--member", required=True, help="the project's reference, P.12")
    s.add_argument("--project-register", dest="project_register")
    s = sub.add_parser("hold", help="a write a project's own tools must make, held in the portfolio's record")
    s.add_argument("records_dir", help="the portfolio's records folder, or - for its own")
    s.add_argument("label")
    s.add_argument("--portfolio", required=True)
    s.add_argument("--member", required=True)
    s.add_argument("--write", required=True, help="the command its own tools are to run")
    s.add_argument("--project-register", dest="project_register")
    s = sub.add_parser("rank", help="every member ranked, watched ones included, with the hours each takes")
    s.add_argument("--portfolio", required=True)
    s.add_argument("--sprint")
    s.add_argument("--project-register", dest="project_register")
    s.add_argument("--json", action="store_true")
    s = sub.add_parser("goals", help="read every record's goals back, and check the layout")
    s.add_argument("records_dir", nargs="?", help="or --portfolio, for its records folder")
    s.add_argument("--json", action="store_true", help="emit JSON for a report to consume")
    s.add_argument("--portfolio", metavar="NAME",
                   help="read the portfolio's records folder (project-portfolio-manager)")
    s.add_argument("--project-register", dest="project_register",
                   help="the Project Register holding the portfolio (default: AKOS_PROJECT_REGISTER, "
                        "else the nearest at or above the current folder)")
    s = sub.add_parser("grooming", help="what the latest record's grooming draft shows")
    s.add_argument("records_dir")
    s.add_argument("--calendar", metavar="FILE",
                   help="JSON with a `sprints` list; the authority for dates")
    s.add_argument("--json", action="store_true")
    s = sub.add_parser("status", help="say what is due or outstanding")
    s.add_argument("records_dir")
    s.add_argument("--calendar", metavar="FILE",
                   help="JSON with a `sprints` list; the authority for dates")
    s.add_argument("--as-of", default=None, metavar="YYYY-MM-DD",
                   help="treat this as today, for testing")
    s.add_argument("--length", type=int, default=SPRINT_DAYS, metavar="DAYS",
                   help="sprint length, used only when neither the calendar nor "
                        "the record gives dates (default: %d)" % SPRINT_DAYS)
    s.add_argument("--due-in", type=int, default=DUE_IN_DAYS, metavar="DAYS",
                   help="how far ahead counts as due (default: %d)" % DUE_IN_DAYS)
    args = p.parse_args()

    if args.command == "plan":
        pf, calendar = None, args.calendar
        if args.portfolio:
            PF = portfolio_module()
            data, reg = PF.load(args.project_register)
            row = PF.find(data, args.portfolio)
            sprint = slug(args.label)
            members = PF.members_of(data, reg, row, sprint if PF.SPRINT.match(sprint) else None, (PF.PLANNED,))
            for line in PF.reach_lines(row, members, sprint):
                print(line)
            pf = (PF.label(row), row.get("Owner") or "", row.get("Members") or [],
                  [m["ref"] for m in members if m["registers"]["wbs"]])
            if args.records_dir in (None, "-"):
                args.records_dir = PF.rel_path(reg, row.get("Records"))
            calendar = calendar or PF.rel_path(reg, row.get("Conventions"))
        if args.records_dir in (None, "-"):
            sys.exit("Pass the records folder, or --portfolio with one.")
        return cmd_plan(args.records_dir, args.label, load_calendar(calendar), args.people, pf)
    if args.command == "plan-member":
        return cmd_plan_member(args)
    if args.command == "rank":
        return cmd_rank(args)
    if args.command == "hold":
        return cmd_hold(args)
    if args.command == "review":
        return cmd_review(args.records_dir, args.label)
    if args.command == "retro":
        return cmd_retro(args.records_dir, args.label)
    if args.command == "goals":
        records, records_of = args.records_dir, None
        if args.portfolio:
            records = records or portfolio_records(args.portfolio, args.project_register, args.json)
            records_of = project_records(args.portfolio, args.project_register)
        if not records:
            sys.exit("Pass the records folder, or --portfolio <name>.")
        return cmd_goals(records, args.json, records_of)
    if args.command == "grooming":
        return cmd_grooming(args.records_dir, args.json, load_calendar(args.calendar))
    if args.command == "status":
        as_of = date.fromisoformat(args.as_of) if args.as_of else date.today()
        return cmd_status(args.records_dir, as_of, args.length, args.due_in,
                          load_calendar(args.calendar))
    p.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
