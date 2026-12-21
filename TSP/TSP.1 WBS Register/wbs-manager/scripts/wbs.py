#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Structured edits to a WBS register.

    python wbs.py add     <register> "Title" --type Story --parent 37
    python wbs.py set     <register> --id 42 --status Done --nature Improve
    python wbs.py note    <register> --id 42 "what changed and why"
    python wbs.py check   <register>
    python wbs.py rebaseline <register> --id 42 --baseline-end Q2-26 --reason "..."
    python wbs.py metrics <register>... --sprint S26.Q3.5
    python wbs.py closeout <register> --id 42 --sprint S26.Q3.5 --outcome park --reason "..."
    python wbs.py closeouts [<register>...] --sprint S26.Q3.5 | --target S26.Q3.6
    python wbs.py pullins [--root <folder>] [--sprint S26.Q3.5] [--records <folder>]
    python wbs.py migrate <register> [--apply]
    python wbs.py sprints seed   <conventions.json> --scope "Project name" --year 2026
    python wbs.py sprints import <register> --from <conventions.json>
    python wbs.py sprints extend [--root <folder>] --year 2027 [--dry-run]

These are the operations with rules attached - claiming an ID that is never
reused, refusing a Parent that does not exist or that would close a cycle,
keeping Key Deliverable off rows that cannot carry it, and holding every
vocabulary field to the register's own vocabulary. Everything else is a field
edit: the register is JSON.

The axes a row carries are deliberately separate, and `check` enforces the
separation:

    Type      the level             Deliverable / Feature / Story / Task
    Class     what value it serves  Product / Management / Enabler
    Delivers  the artifact kind     Tool / System / Process / Document
    Nature    what is being done    Build / Improve / Analyse / Fix / Maintain

None of the levels is defined by duration. A Story is the smallest slice that
is independently valuable and independently verifiable; a Task is a step that
is not independently valuable. How long either takes is Estimated Effort (h),
which says it better than a level name ever did.

A deliverable is not a collection of its own - it is a row whose Key
Deliverable is Y. `Parent` is what connects it to the work that delivers it,
and it holds the parent's stable `ID`, never its `Code`.

Two more fields say *when*, and they are not the same question:

    Horizon         how soon I want it    Next / Future
    Sprint Planned  which sprint it is in a sprint ID from the calendar

Horizon is an intention and Sprint Planned is a commitment, so assigning a
sprint supersedes the horizon and `check` says so. The sprint calendar is
defined by the sprint ceremonies, kept in the project's agile conventions file, and imported
here - the register never invents one.
"""
import argparse
import glob
import json
import os
import re
import subprocess
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import registry as R                                            # noqa: E402
import dates as D                                               # noqa: E402
import create_wbs as C                                          # noqa: E402

ITEMS = "items"
SPRINTS = "sprints"
SCHEDULE_LOG = "schedule_log"
TEAM = "team"
NO_ROLE = "No role"
UNASSIGNED = "Unassigned"
# The multi-word field names, named once. A typo in one reads as an empty
# field and fails silently; a typo in a constant's name fails at once.
# One-word names (ID, Parent, Status, Type...) stay literal (WP219).
ESTIMATE = "Estimated Effort (h)"
KEY_DELIVERABLE = "Key Deliverable"
ACCEPTANCE = "Acceptance Criteria"
SPRINT_PLANNED = "Sprint Planned"
SPRINT_ADDED = "Sprint Added"
SPRINT_ENDED = "Sprint Ended"
ACTUAL_START = "Actual Start"
ACTUAL_END = "Actual End"
# Below this many characters a Description cannot state a problem; `refined`
# reports it as thin rather than as present.
THIN_DESCRIPTION = 20
# --flag -> field. The six schedule dates; see dates.py for what a value
# may look like and why precision is derived rather than stored.
DATE_ARGS = [(f.lower().replace(" ", "_"), f) for f in C.DATE_FIELDS]
# Assigning a real sprint, or closing the row, both supersede an intention
# about how soon. Without this the field rots exactly as Next/Future did in
# Sprint Planned - 18 of 45 rows stale and nothing to catch it.
HORIZON_CLEARS_ON = ("Done", "Cancelled")
SPRINT_FIELDS_ON_ITEM = (SPRINT_PLANNED, SPRINT_ADDED, SPRINT_ENDED)
# --flag -> field, the same shape as DATE_ARGS. The fields were in the schema
# and in every register's field order from the start, but nothing could write
# them, so they stood at 0 of 97 rows while `check` validated them, `metrics`
# read them and the dashboard rendered them.
SPRINT_ARGS = [(f.lower().replace(" ", "_"), f) for f in SPRINT_FIELDS_ON_ITEM]
# The sprints a row was committed to again, after Sprint Planned: spillover,
# or the next slice of a deliverable worked across sprints. A list, and the
# only one in the model, because a row can be recommitted more than once and
# each later sprint has to see it. Re-pointing Sprint Planned instead would
# rewrite the earlier sprint's carryover; Sprint Added would report planned
# work as pulled in.
CARRIED = "Sprint Carried"


def carried(row):
    value = row.get(CARRIED) or []
    return [value] if isinstance(value, str) else list(value)


def sprint_ids(row):
    """Every sprint a row names, across the scalar fields and the list."""
    return [row.get(f) for f in SPRINT_FIELDS_ON_ITEM if row.get(f)] + carried(row)


def committed_to(row, sprint):
    """Planned into it at the start, or committed to it again later."""
    return row.get(SPRINT_PLANNED) == sprint or sprint in carried(row)


# What the close-out decided for a row the sprint held and did not finish:
# carried to the next sprint, landed on a named later one, parked in
# the backlog, or dropped. A list, one entry per sprint closed out, because a
# row can leave several sprints unfinished and each keeps its own decision.
# The commitment fields are never touched: they are what each sprint promised.
CLOSEOUTS = "Sprint Closeouts"
OUTCOMES = ("carry", "land", "park", "drop")
OUTCOME_WORDS = {"carry": "carried", "land": "landed", "park": "parked",
                 "drop": "dropped", "undecided": "undecided",
                 "not recorded": "not recorded"}
# Sprints ending from this date, when the closeout came into AKOS, are held
# to the rule. Earlier close-outs decided in their records only, and flagging
# them would bury the real gaps.
CLOSEOUT_RULE_FROM = "2026-11-07"


def closeouts(row):
    return list(row.get(CLOSEOUTS) or [])


def closeout_for(row, sprint):
    return next((c for c in closeouts(row) if c.get("Sprint") == sprint), None)


def held_sprints(row):
    """The sprints a row was committed or pulled into."""
    return [s for s in [row.get(SPRINT_PLANNED)] + carried(row)
            + [row.get(SPRINT_ADDED)] if s]


def sprint_order(data):
    """The calendar's sprint IDs, earliest first."""
    known = sprint_calendar(data)
    return sorted(known, key=lambda s: known[s][0] or s)


def latest_held(data, row):
    order = sprint_order(data)
    held = held_sprints(row)
    return max(held, key=lambda s: (order.index(s), s) if s in order else (-1, s)) if held else None


def open_sprint(data, row):
    """The sprint a row is live in: the latest it was committed or pulled
    into, unless the close-out has already decided where it goes from there."""
    latest = latest_held(data, row)
    return None if latest is None or closeout_for(row, latest) else latest


def closed_out(data, row):
    latest = latest_held(data, row)
    return latest is not None and closeout_for(row, latest) is not None
# Only these levels name a thing rather than an activity, so only these can be
# put in front of a sponsor as a deliverable. Key Deliverable is curation, not
# classification - it marks what earns a line in an executive report, which is
# a smaller set than everything with Class = Product.
DELIVERABLE_LEVELS = ("Deliverable", "Feature")

# Old Type values, which mixed level with artifact kind and with nature.
# Each maps onto the three axes that replaced it.
LEGACY_TYPES = {
    "Enabler":    {"Type": "Feature", "Class": "Enabler"},
    "Feature":    {"Type": "Feature"},
    "Story":      {"Type": "Story"},
    "Tool":       {"Type": "Feature", "Delivers": "Tool"},
    "System":     {"Type": "Feature", "Delivers": "System"},
    "Process":    {"Type": "Feature", "Delivers": "Process"},
    "DocSection": {"Type": "Story",   "Delivers": "Document"},
    "Analysis":   {"Type": "Story",   "Nature": "Analyse"},
    "Improve":    {"Type": "Story",   "Nature": "Improve"},
}


def vocabulary(data, name):
    return (data.get("meta", {}).get("settings", {})
                .get("vocabularies", {}).get(name) or [])


def as_id(value):
    """IDs are integers; keep them that way however they arrived."""
    if value in (None, ""):
        return value
    text = str(value).strip()
    return int(text) if text.lstrip("-").isdigit() else text


def id_key(value):
    """An ID as the one form every comparison and lookup uses.

    Stored IDs are integers (as_id), but an ID also arrives as text from the
    command line and as a Parent written by hand, so 42 and "42" have to meet.
    """
    return str(value)


def same_id(a, b):
    return id_key(a) == id_key(b)


# --------------------------------------------------------------------------- #
# The tree, indexed once per register state. Every question about it (a row by
# its ID, a row's children, its subtree, its leaves, its ancestors) used to
# scan every row, and `check` asks them for every row: 25 s on a 2,000-row
# register (WP219). The index is rebuilt when a row is added (the size
# changes) and on request when a Parent is rewritten in place (reindex).

class Index(object):
    def __init__(self, items):
        self.items, self.size = items, len(items)
        self.by_id, self.children = {}, {}
        for r in items:
            self.by_id.setdefault(id_key(r.get("ID")), r)      # the first wins, as a scan found it
            self.children.setdefault(id_key(r.get("Parent")), []).append(r)


_INDEXES = {}


def index(data):
    items = R.rows(data, ITEMS)
    hit = _INDEXES.get(id(data))
    if hit is None or hit[0] is not data or hit[1].items is not items \
            or hit[1].size != len(items):
        hit = (data, Index(items))
        _INDEXES[id(data)] = hit
    return hit[1]


def reindex(data):
    """After a Parent is rewritten in place, which the size cannot show."""
    _INDEXES.pop(id(data), None)


def find(data, wanted):
    return index(data).by_id.get(id_key(wanted))


def ancestors(data, start):
    """Walk Parent upward, stopping on a cycle rather than looping forever."""
    seen, node = [], find(data, start)
    while node is not None and node.get("Parent") not in (None, ""):
        pid = id_key(node["Parent"])
        if pid in seen:
            break
        seen.append(pid)
        node = find(data, pid)
    return seen


# The fields held to the register's own vocabularies, and the vocabulary each
# reads: the one list `add`, `set` and `check` all use. Two lists had drifted
# apart - Horizon held on a write and not by check, Key Deliverable the
# reverse (WP219).
VOCAB_FIELDS = (("Type", "type"), ("Class", "class"), ("Nature", "nature"),
                ("Delivers", "delivers"), ("Status", "status"),
                ("Priority", "priority"), ("Horizon", "horizon"),
                ("Category", "category"), ("Role", "role"),
                (KEY_DELIVERABLE, "key deliverable"))


def row_problems(data, row, fields=None):
    """Every rule one row breaks, as messages; none, an empty list.

    The field rules live here and nowhere else: `add` and `set` refuse the
    edit on any of them, `check` reports them as errors. `fields` limits the
    vocabulary and Parent rules to the fields an edit writes, so an edit is
    not refused for a value it did not touch. Key Deliverable is always held,
    as it always was on a write.
    """
    touched = lambda f: fields is None or f in fields
    out = []
    for field, name in VOCAB_FIELDS:
        value, allowed = row.get(field), vocabulary(data, name)
        if touched(field) and value and allowed and value not in allowed:
            out.append("%s=%r not in vocabulary (allowed: %s)"
                       % (field, value, ", ".join(allowed)))
    parent = row.get("Parent")
    if touched("Parent") and parent not in (None, ""):
        rid = row.get("ID")
        if find(data, parent) is None:
            out.append("Parent %s does not exist - Parent holds the parent's "
                       "stable ID, never its Code" % parent)
        elif rid is not None and (same_id(parent, rid) or id_key(rid) in ancestors(data, parent)):
            out.append("Parent %s closes a cycle" % parent)
    if row.get(KEY_DELIVERABLE) == "Y" and row.get("Type") not in DELIVERABLE_LEVELS:
        out.append("Key Deliverable=Y on a %s - only a %s names a thing, and an "
                   "activity cannot be reported as a deliverable"
                   % (row.get("Type") or "row with no Type", " or ".join(DELIVERABLE_LEVELS)))
    return out


def refuse(problems, what):
    """Stop an edit that breaks a rule, naming every rule it breaks."""
    if problems:
        sys.exit("%s:\n  %s" % (what, "\n  ".join(problems)))


CLOSED = ("Done", "Cancelled")


def has_children(data, item_id):
    return bool(index(data).children.get(id_key(item_id)))


def subtree_ids(data, item_id):
    """IDs (as id_key) of every row below `item_id`, Cancelled included."""
    kids = index(data).children
    out, stack = set(), [id_key(r.get("ID")) for r in kids.get(id_key(item_id), [])]
    while stack:
        rid = stack.pop()
        if rid in out:
            continue                    # a cycle is check's to report
        out.add(rid)
        stack.extend(id_key(r.get("ID")) for r in kids.get(rid, []))
    return out


def leaves_under(data, item_id):
    """The live (not Cancelled) leaves at or below a row."""
    kids = index(data).children
    live = lambda rid: [r for r in kids.get(id_key(rid), []) if r.get("Status") != "Cancelled"]
    out, stack, seen = [], live(item_id), set()
    while stack:
        r = stack.pop()
        if id_key(r.get("ID")) in seen:
            continue                    # a cycle is check's to report, not ours to loop on
        seen.add(id_key(r.get("ID")))
        below = live(r.get("ID"))
        if below:
            stack.extend(below)
        else:
            out.append(r)
    return out


def estimate_gap(data, row):
    """The 100% rule: a parent's own estimate against its leaves' sum.

    (own, leaves' sum, unestimated leaves) when they disagree, else None. A
    parent's estimate is the top-down figure made before it was broken down,
    so it is compared with the breakdown, never added to it.
    """
    own = row.get(ESTIMATE)
    if not own or not has_children(data, row.get("ID")):
        return None
    leaves = leaves_under(data, row.get("ID"))
    total = round(sum(l.get(ESTIMATE) or 0 for l in leaves), 2)
    unestimated = sum(1 for l in leaves if not l.get(ESTIMATE))
    return None if total == own and not unestimated else (own, total, unestimated)


def check_date(field, value):
    """Reject what cannot be parsed rather than coercing it (R8).

    A date nobody can parse is worse than a blank one: blank is honestly
    unknown, while a silently coerced value looks like an answer.
    """
    if value in (None, ""):
        return
    if D.resolve(value) is None:
        sys.exit("%r is not a date I can read for %s.\n  Use %s."
                 % (value, field, D.FORMS))


def log_schedule(data, item_id, field, before, after, reason):
    rows = data.setdefault(SCHEDULE_LOG, [])
    rows.append({"ID": (max([r.get("ID", 0) for r in rows]) + 1) if rows else 1,
                 "Changed On": date.today().isoformat(),
                 "Item": as_id(item_id), "Field": field,
                 "From": before or "", "To": after or "", "Reason": reason})


# --------------------------------------------------------------------------- #
# What an edit asks of a row, and what it did (WP219). The steps below each
# take (data, row, edit, log): an Edit holds every value they read, built once
# from the command line or directly by a command that edits a row itself
# (split, closeout), so no step reads argparse; a Log collects what changed
# and the advice given, apart, and prints them as one list in order.

class Edit(object):
    FIELDS = ("status", "closure", "reopen", "reason", "milestone", "release", "release_out",
              "sprint_carried",
              "reopen_parent", "in_sprint", "later", "pulled_in", "outside_sprint",
              "register") + tuple(d for d, _ in DATE_ARGS) + tuple(d for d, _ in SPRINT_ARGS)

    def __init__(self, was=None, creating=False, **values):
        unknown = set(values) - set(self.FIELDS)
        if unknown:
            raise TypeError("Edit has no field %s" % ", ".join(sorted(unknown)))
        self.was = was                # the row's Status before this edit
        self.creating = creating      # the row is being added, not changed
        for name in self.FIELDS:
            setattr(self, name, values.get(name))

    @classmethod
    def from_args(cls, args, was=None, creating=False):
        return cls(was=was, creating=creating,
                   **{name: getattr(args, name, None) for name in cls.FIELDS})


class Log(object):
    def __init__(self):
        self.entries = []             # (kind, text), kind "change" or "note"

    def change(self, text):
        self.entries.append(("change", text))

    def note(self, text):
        self.entries.append(("note", text))

    def changes(self):
        return [t for k, t in self.entries if k == "change"]

    def notes(self):
        return [t for k, t in self.entries if k == "note"]

    def __iter__(self):
        return iter(t if k == "change" else "note: " + t for k, t in self.entries)

    def __len__(self):
        return len(self.entries)


def apply_dates(data, row, edit, log):
    """Set the schedule fields, with the three rules that make them mean something.

    A baseline is write-once (R9) - one that can be quietly edited is not a
    baseline, it is just another plan. A parent derives its plan and actuals
    from its children (R16), so setting them there would create a second
    answer the render would ignore. And every move of a planned date is
    logged with a reason (R12), because today's variance says a deliverable
    is late while the log says it has moved right three times, and the
    second is the more useful signal.
    """
    for dest, field in DATE_ARGS:
        value = getattr(edit, dest)
        if value is None:
            continue
        check_date(field, value)
        before = row.get(field)

        if field in C.BASELINE_FIELDS and before and not edit.creating:
            sys.exit("%s is already %r on item %s. A baseline is set once - "
                     "use `wbs.py rebaseline` to move it, which records the "
                     "previous value and why." % (field, before, row.get("ID")))
        if field not in C.BASELINE_FIELDS and not edit.creating \
                and has_children(data, row.get("ID")) and value != "":
            sys.exit("%s is derived on item %s, which has children - it is the "
                     "span of its descendants, computed at render time. Set it "
                     "on the leaves instead. (A baseline may be carried on a "
                     "parent; a plan may not.)" % (field, row.get("ID")))
        # A first plan is not a move: nothing was promised before it, so
        # there is no "why it moved" to log. Asking anyway taught callers to
        # type filler, and refused the whole edit - a planning commit lost
        # its Sprint Planned and baseline with it.
        if field in C.PLANNED_FIELDS and not edit.creating and before not in (None, "")                 and str(before) != str(value):
            if not edit.reason:
                sys.exit("Moving %s needs --reason. The log of why a date moved "
                         "is the point of keeping one." % field)
            log_schedule(data, row.get("ID"), field, before, value, edit.reason)

        if value == "":
            row.pop(field, None)
            log.change("%s cleared" % field)
        else:
            row[field] = value
            log.change("%s=%s" % (field, value))


# Status is the trigger for an actual date - they are two halves of one fact,
# and letting them move apart is how Next/Future rotted in Sprint Planned.
# Stamped rather than asked for, because a date nobody is prompted for is a
# date nobody writes; announced rather than silent, because a wrong one has
# to be correctable.
STATUS_STAMPS = (("Implementing", ACTUAL_START),
                 ("Done", ACTUAL_END), ("Cancelled", ACTUAL_END))


def stamp_actuals(data, row, edit, log):
    if not edit.status:
        return
    if has_children(data, row.get("ID")):
        return                       # a parent's actuals are its children's
    for status, field in STATUS_STAMPS:
        if edit.status != status or row.get(field):
            continue
        if getattr(edit, field.lower().replace(" ", "_")):
            continue                 # an explicit value was passed; leave it
        today = date.today()
        row[field] = "%d-%s-%d" % (today.year, D.MONTHS[today.month - 1], today.day)
        log.change("%s=%s (stamped: Status is now %s; pass --%s to correct)"
                       % (field, row[field], status,
                          field.lower().replace(" ", "-")))


def clear_horizon_on_close(data, row, edit, log):
    """Closing a row settles how soon it was wanted, so the intention goes.

    `check` has always errored on a closed row that still carries a Horizon,
    and HORIZON_CLEARS_ON has always named the statuses - but nothing acted on
    it, so every close of a row with a Horizon produced an error to be fixed by
    hand afterwards. Three of those in two days is the argument for doing it
    here, beside the actual-date stamp it belongs with.
    """
    if edit.status not in HORIZON_CLEARS_ON:
        return
    if row.pop("Horizon", None):
        log.change("Horizon cleared (a %s row supersedes it)" % edit.status)


# A closure note is how a closed row says what happened and whether its AC
# held. A task tracker's closure comment disappears from view once the task is
# completed; the row is what gets read afterwards. Without a rule, almost no
# row gets one: in the register this came from, 1 of 33 closed rows had one.
CLOSURE_MARK = re.compile(r"(^|\n)Closure \d{4}-[A-Z][a-z]{2}-\d{1,2} \(")
# A register that adopts the rule part-way can exempt its history: set
# meta.settings.closure_notes_from to an ISO date, and `check` holds only rows
# closed on or after it. Backfilling older rows is then a choice, made by the
# outcome each delivered, not a sweep.


def apply_closure(data, row, edit, log):
    """Closing a row takes a note, the way moving a date takes a reason.

    Only on the transition: correcting a date on a row that is already Done
    does not ask for a second note. Stamped with the date and the status so
    a later close (a reopened row closing again) reads as its own entry.
    """
    note = edit.closure
    closing = edit.status in HORIZON_CLEARS_ON \
        and edit.was not in HORIZON_CLEARS_ON
    if note is not None and not note.strip():
        sys.exit("--closure is empty. Say what happened and where each "
                 "acceptance criterion stands.")
    if closing and not note:
        ask = ("what happened, where each acceptance criterion stands (with "
               "the reason for any gap) and any follow-up"
               if edit.status == "Done" else
               "why it was dropped and where anything it held went")
        sys.exit("Closing item %s as %s needs --closure. Say %s - the row is "
                 "what gets read afterwards." % (row.get("ID"), edit.status, ask))
    if note and not closing:
        sys.exit("--closure goes with moving a row to Done or Cancelled. To "
                 "add to a row that is already closed, use `wbs.py note`.")
    if not note:
        return
    entry = "Closure %s (%s): %s" % (today_text(), edit.status, one_paragraph(note))
    # Newest first, the order DF version histories keep: a closed row is read
    # for how it ended, so that is what it opens with.
    row["Comments"] = ("%s\n\n%s" % (entry, row.get("Comments") or "")).strip()
    log.change("closure note added at the top of Comments")


def today_text():
    today = date.today()
    return "%d-%s-%d" % (today.year, D.MONTHS[today.month - 1], today.day)


def one_paragraph(text):
    """An entry is one paragraph, so the blank line can separate entries."""
    return re.sub(r"\n\s*\n+", "\n", text.strip())


def add_note(row, text, title=None):
    """Newest entry on top - below any closure note, which stays pinned.

    Comments is a log of dated paragraphs. A closed row is read first for
    how it ended, so a note added after the close goes under the closure
    rather than displacing it; everything older sits beneath. A title, when
    given, sits between the date and the text (`2026-Nov-3 · Title: text`),
    and the dashboard shows it as the entry's heading.
    """
    paras = [p for p in (row.get("Comments") or "").split("\n\n") if p.strip()]
    pinned = 0
    while pinned < len(paras) and CLOSURE_MARK.match(paras[pinned]):
        pinned += 1
    head = "%s · %s" % (today_text(), title.strip()) if title and title.strip() else today_text()
    paras.insert(pinned, "%s: %s" % (head, one_paragraph(text)))
    row["Comments"] = "\n\n".join(paras)
    return pinned


def sprint_calendar(data):
    """Sprint ID -> (starts, ends), from the register's imported calendar."""
    return {s.get("Sprint"): (s.get("Starts"), s.get("Ends"))
            for s in data.get(SPRINTS) or [] if s.get("Sprint")}


def sprint_on(data, stamp):
    """The sprint whose window contains an ISO date, or None.

    A date falls in at most one sprint: the calendar is a partition, seeded
    from a single anchor and length. Outside every window this returns None
    rather than the nearest sprint - a row closed outside the cadence is a
    fact worth seeing, not one worth rounding away.
    """
    for sid, (starts, ends) in sprint_calendar(data).items():
        if starts and ends and starts <= stamp <= ends:
            return sid
    return None


SPRINT_ID = re.compile(r"^S(\d{2})\.Q(\d)\.(\d+)$")


def calendar_end(data):
    """(last sprint ID, its last day), or None for a register with no calendar."""
    order = sprint_order(data)
    if not order:
        return None
    return order[-1], sprint_calendar(data)[order[-1]][1]


def calendar_end_hint(data):
    """Where the calendar ends and the command that extends it: the line a
    refusal at the calendar's end gives, so the stall is fixed on the spot."""
    end = calendar_end(data)
    if not end:
        return "This register has no sprint calendar.\n  run: wbs.py sprints import"
    last, ends = end
    year = int(ends[:4]) if ends else date.today().year
    starts = sprint_calendar(data)[last][0] or ""
    if starts[:4] == str(year):
        year += 1
    return ("The calendar ends on %s (%s, its last sprint). To add %d's sprints:\n"
            "  run: wbs.py sprints extend --year %d   (from the workspace folder, or with --root)"
            % (ends, last, year, year))


def past_calendar(data, value):
    """True when a sprint ID is later than the calendar's last sprint."""
    end, m = calendar_end(data), SPRINT_ID.match(value or "")
    last = SPRINT_ID.match(end[0]) if end else None
    return bool(m and last) and tuple(map(int, m.groups())) > tuple(map(int, last.groups()))


def unknown_sprint(data, value):
    """The refusal for a sprint ID the calendar does not hold."""
    if past_calendar(data, value):
        return "%r is past the end of this register's calendar.\n%s" % (value, calendar_end_hint(data))
    return "%r is not a sprint in this register's calendar." % value


def apply_sprints(data, row, edit, log):
    """Write the sprint fields, refusing an ID the calendar never had.

    Refused here rather than left for `check`, because a mistyped sprint ID
    silently drops the row out of the metrics that sprint is measured by -
    the failure is invisible at exactly the moment it counts.
    """
    known = sprint_calendar(data)
    for dest, field in SPRINT_ARGS:
        value = getattr(edit, dest)
        if value is None:
            continue
        if value == "":                      # explicit clear
            row.pop(field, None)
            log.change("%s cleared" % field)
            continue
        if known and value not in known:
            if past_calendar(data, value):
                sys.exit(unknown_sprint(data, value))
            sys.exit("%r is not a sprint in this register's calendar.\n"
                     "  known: %s" % (value, ", ".join(sorted(known))))
        if not known:
            sys.exit("This register has no sprint calendar to check %r "
                     "against.\n  run: wbs.py sprints import" % value)
        row[field] = value
        log.change("%s=%s" % (field, value))
        # A commitment supersedes an intention, and `check` errors when both
        # stand. Clearing it here is what stops the two drifting apart - the
        # drift that left Next/Future stale in Sprint Planned on 18 of 45 rows.
        if field == SPRINT_PLANNED and row.pop("Horizon", None):
            log.change("Horizon cleared (a sprint supersedes it)")

    # Carried adds to a list rather than replacing, since each recommitment is
    # its own fact. '' clears the list - the way to undo a mistaken entry.
    value = edit.sprint_carried
    if value is None:
        return
    if value == "":
        if row.pop(CARRIED, None) is not None:
            log.change("%s cleared" % CARRIED)
        return
    if not known:
        sys.exit("This register has no sprint calendar to check %r "
                 "against.\n  run: wbs.py sprints import" % value)
    if value not in known:
        if past_calendar(data, value):
            sys.exit(unknown_sprint(data, value))
        sys.exit("%r is not a sprint in this register's calendar.\n"
                 "  known: %s" % (value, ", ".join(sorted(known))))
    if value == row.get(SPRINT_PLANNED):
        sys.exit("%s is this row's Sprint Planned - carried means committed "
                 "again in a later sprint." % value)
    now = carried(row)
    if value in now:
        return
    # Why it did not finish is the part nobody can reconstruct later, and the
    # row is what gets read once the sprint's record is closed - the same
    # bargain as a moved date's --reason and a closure's --closure.
    reason = (edit.reason or "").strip()
    # The close-out settled the why when it carried or landed the row here,
    # so planning does not ask it twice.
    settled = next((c for c in reversed(closeouts(row)) if c.get("Target") == value), None)
    if not reason and settled:
        reason = settled.get("Reason", "")
        log.change("reason taken from the %s close-out" % settled.get("Sprint"))
    if not reason:
        sys.exit("Carrying a row into %s needs --reason: why it did not finish "
                 "where it was committed." % value)
    row[CARRIED] = now + [value]
    add_note(row, "Carried into %s: %s" % (value, reason))
    log.change("%s += %s (reason noted in Comments)" % (CARRIED, value))
    # A parked row groomed back to Next is committed again: the commitment
    # supersedes the intention, as it does for Sprint Planned.
    if row.pop("Horizon", None):
        log.change("Horizon cleared (a sprint supersedes it)")


# Statuses that mean "not committed yet". Committing a row to a sprint ends
# that, so the row moves to Not Started. Without it, planning sets the sprint
# and nothing moves the Status, and a sprint's committed rows go on reading
# Portfolio Backlog.
UNCOMMITTED = ("Portfolio Backlog", "Funnel")


def commit_status(data, row, edit, log):
    """A commitment means Not Started - unless a Status was passed with it.

    Only Sprint Planned and Sprint Carried commit; Sprint Added records work
    pulled in, which normally starts at once and is given its Status then.
    """
    if edit.status:
        return                       # an explicit value was passed; leave it
    if not (edit.sprint_planned
            or edit.sprint_carried):
        return
    if row.get("Status") not in UNCOMMITTED:
        return
    log.change("Status=Not Started (was %s: committing to a sprint means "
                   "Not Started; pass --status to correct)" % row["Status"])
    row["Status"] = "Not Started"


def stamp_sprint_ended(data, row, edit, log):
    """Done closes a row into whatever sprint the calendar was on that day.

    The same bargain as the actual dates: derived from a fact already being
    recorded, so the close-out opens with numbers nobody had to remember to
    write down. Only Done - a cancelled row delivered nothing, and delivery
    is what `metrics` counts.
    """
    if edit.status != "Done" or row.get(SPRINT_ENDED):
        return
    if edit.sprint_ended:
        return                       # an explicit value was passed; leave it
    if has_children(data, row.get("ID")):
        return                       # a parent's membership is its children's
    ended = D.resolve(row.get(ACTUAL_END))
    if not ended:
        return
    sid = sprint_on(data, ended["start"])
    if not sid:
        return
    row[SPRINT_ENDED] = sid
    log.change("Sprint Ended=%s (stamped from Actual End %s; pass "
                   "--sprint-ended to correct)" % (sid, ended["text"]))


# --------------------------------------------------------------------------- #
# A portfolio (project-portfolio-manager, TSP.19) names the projects a command
# runs on, so nobody has to pass the list by hand and miss one.

def sibling(skill):
    """A skill installed beside this one, or None."""
    skills = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
    for path in [os.path.join(skills, skill)] + sorted(glob.glob(os.path.join(skills, "..", "*", skill))):
        if os.path.isdir(path):
            return os.path.abspath(path)
    return None


def portfolio_module():
    """project-portfolio-manager's portfolio.py. It imports nothing that shadows
    this tool's modules."""
    found = sibling("project-portfolio-manager")
    if not found:
        sys.exit("--portfolio needs project-portfolio-manager (TSP.19), not installed beside this tool.")
    scripts = os.path.join(found, "scripts")
    if scripts not in sys.path:
        sys.path.append(scripts)
    import portfolio
    return portfolio


def with_portfolio(args, paths, sprint=None, json_out=False, own=False):
    """The registers a command runs on: those passed, plus, with --portfolio,
    its planned-here members' WBS registers at `sprint`. The portfolio's run
    opens with how many registers it read and names any it did not. How each
    is read (its own tool, this reader, or not at all) goes on args._reads;
    `own` keeps the ones only their own tool can read, for a caller that runs it."""
    paths = list(paths or [])
    if not getattr(args, "portfolio", None):
        return paths
    PF = portfolio_module()
    _pf, members = PF.for_command(args.portfolio, sprint, getattr(args, "project_register", None),
                                  json_out=json_out)
    args._reads = PF.reads_of(members)
    out, seen = [], set()
    for path in paths + PF.wbs_paths(members, own):
        key = os.path.normcase(os.path.realpath(path))
        if key not in seen:
            seen.add(key)
            out.append(path)
    return out


def own_metrics(tool, path, sprint):
    """One register's sprint figures from its project's own copy of this tool,
    or None when that copy can't be run or answers in a shape not known here."""
    try:
        out = subprocess.run([sys.executable, tool, "metrics", path, "--sprint", sprint, "--json"],
                             capture_output=True, text=True, encoding="utf-8",
                             env=dict(os.environ, PYTHONIOENCODING="utf-8"), timeout=120)
        part = json.loads(out.stdout[out.stdout.index("{"):])
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    part = part.get("total", part)
    return part if all(k in part for k in ("committed", "delivered", "carryover", "cycle_time")) else None


def written_elsewhere(register):
    """Why this copy must not write the register, or None. A register is
    written only by the tools installed with it: when its project has its own
    copy of this tool, that copy writes it. Without project-portfolio-manager
    beside this tool, or a Project Register, nothing is checked."""
    if not sibling("project-portfolio-manager"):
        return None
    try:
        PF = portfolio_module()
    except (ImportError, SystemExit):
        return None
    return PF.written_elsewhere(register, __file__, sys.argv[1:])


def portfolio_flags(sub):
    sub.add_argument("--portfolio", metavar="NAME",
                     help="run on the portfolio's planned-here members (project-portfolio-manager), "
                          "as well as any registers given")
    sub.add_argument("--project-register", dest="project_register", metavar="PATH",
                     help="the Project Register holding the portfolio (default: AKOS_PROJECT_REGISTER, "
                          "else the nearest at or above the current folder)")


# --------------------------------------------------------------------------- #
# Confirming a pull-in. Starting or closing work the sprint never committed to
# is either a pull-in, whose effect on committed work is stated there and then
# (the sprint ceremonies' rule), or work outside the sprint. The tool asks; it
# never decides, and it never marks anything by itself.

STARTS_WORK = ("Implementing", "Done")


def current_sprint(data):
    return sprint_on(data, date.today().isoformat())


def committed_now(row, sprint):
    """Planned, carried or pulled into the sprint, by the row's own fields.

    A row owns its sprint: a committed parent does not commit its children,
    since part of a breakdown is often left for later on purpose, and a
    committed child does not commit its parent, whose AC can stay unmet when
    every child is done. The same rule `sprint_populations` counts by, so the
    gate and the metrics agree on what was in the sprint."""
    return committed_to(row, sprint) or row.get(SPRINT_ADDED) == sprint


def closed_chain(data, parent):
    """The parent and every closed row above it, up to the first open one."""
    chain, seen, cur = [], set(), parent
    while cur is not None and cur.get("Status") in CLOSED and id_key(cur.get("ID")) not in seen:
        chain.append(cur)
        seen.add(id_key(cur.get("ID")))
        cur = find(data, cur.get("Parent")) if cur.get("Parent") not in (None, "") else None
    return chain, cur


def reopen(data, row, why, log, status="Implementing", was=None):
    """Back to an open status, its finish undone, the reason noted. The closure
    note stays: closing again adds a second one above it."""
    was = was or row.get("Status")
    row["Status"] = status
    for field in (ACTUAL_END, SPRINT_ENDED):
        row.pop(field, None)
    add_note(row, "Was %s. %s" % (was, why.strip()), "Reopened")
    log.change("item %s reopened (was %s): Actual End and Sprint Ended cleared"
                   % (row.get("ID"), was))


def apply_reopen(data, row, edit, log):
    """A closed row moved back to an open status: the mirror of a close. It
    asks why, as a close asks what happened, and undoes the finish, or the
    roadmap and the sprint metrics go on showing it finished."""
    why = edit.reopen
    if why is not None and not why.strip():
        sys.exit("--reopen is empty. Say why the row is open again.")
    reopening = edit.was in CLOSED and edit.status and edit.status not in CLOSED
    if reopening and not why:
        sys.exit("Reopening item %s (was %s) needs --reopen \"<why>\": what showed "
                 "it was not finished. Its finish date and sprint are cleared."
                 % (row.get("ID"), edit.was))
    if why and not reopening:
        sys.exit("--reopen goes with moving a Done or Cancelled row back to an "
                 "open status; item %s is %s." % (row.get("ID"), edit.was))
    if why:
        reopen(data, row, why, log, edit.status, edit.was)


def place_under_parent(data, row, edit, log):
    """An open row placed under a parent: what that work means.

    Under a closed parent it means the parent did not deliver its outcome, so
    it is reopened, or the row belongs elsewhere. Under a parent committed to
    the running sprint, a row naming no sprint of its own is in the sprint or
    not, and only the user knows which. Either way the new work may widen the
    parent, which only the user can judge, so that is a reminder, not a
    refusal. Returns the sprint record line for a pull-in, else None."""
    why = edit.reopen_parent
    in_sprint, later = edit.in_sprint, edit.later
    parent = find(data, row.get("Parent")) if row.get("Parent") not in (None, "") else None
    if why is not None and not why.strip():
        sys.exit("--reopen-parent is empty. Say why the parent did not deliver its outcome.")
    if parent is None or row.get("Status") in CLOSED:
        if why is not None or in_sprint or later:
            sys.exit("--reopen-parent, --in-sprint and --later answer an open row "
                     "placed under a parent; this edit is not one.")
        return None
    pid = parent.get("ID")
    chain, above = closed_chain(data, parent)
    if chain and why is None:
        elsewhere = ("under %s (the nearest open row above it) or a new row there"
                     % above.get("ID")) if above is not None else "under another parent"
        sys.exit("Item %s is %s. Work under it means one of two things:\n"
                 "  it did not deliver its outcome:  --reopen-parent \"<why>\"\n"
                 "  it did:  file this row elsewhere, %s"
                 % (pid, parent.get("Status"), elsewhere))
    if why is not None and not chain:
        sys.exit("Item %s is %s: there is nothing to reopen." % (pid, parent.get("Status")))
    for closed in chain:
        reopen(data, closed, why, log)

    line = None
    sprint = current_sprint(data)
    asked = bool(sprint) and committed_now(parent, sprint) and not sprint_ids(row)
    pulled = edit.pulled_in
    answers = [a for a in (in_sprint, later, pulled) if a]
    if (in_sprint or later) and not asked:
        sys.exit("--in-sprint and --later answer a row with no sprint placed under a "
                 "parent committed to the running sprint; this one is not.")
    if asked:
        if len(answers) > 1:
            sys.exit("One answer: --in-sprint, --pulled-in or --later.")
        if not answers:
            sys.exit("Item %s is committed to %s. Is this row in the sprint?\n"
                     "  part of %s's committed work:  --in-sprint\n"
                     "  new work taken on now:        --pulled-in \"displaces nothing\"   "
                     "(or \"delays <item>\")\n"
                     "  not this sprint:              --later"
                     % (pid, sprint, pid))
        when = "%d-%s" % (date.today().day, D.MONTHS[date.today().month - 1])
        if in_sprint:
            row[SPRINT_PLANNED] = sprint
            row.pop("Horizon", None)
            if row.get("Status") in UNCOMMITTED:
                row["Status"] = "Not Started"
            add_note(row, "In %s as part of ID %s's commitment." % (sprint, pid))
            log.change("Sprint Planned=%s (part of ID %s's commitment)" % (sprint, pid))
        elif pulled:
            effect = pulled.strip().rstrip(".")
            row[SPRINT_ADDED] = sprint
            add_note(row, "Pulled into %s on %s; effect: %s." % (sprint, when, effect))
            log.change("Sprint Added=%s (pulled in; effect: %s)" % (sprint, pulled))
            line = record_line(edit.register, data, row, effect)
            edit.pulled_in = None            # answered here; the start gate has nothing to ask
        else:
            log.change("no sprint (--later: not part of ID %s's commitment in %s)"
                           % (pid, sprint))
    if not in_sprint:
        log.note("if this widens ID %s, update its description and acceptance "
                       "criteria and note it: wbs.py note --id %s --title \"Scope widened\" \"...\""
                       % (pid, pid))
    return line


def scope_code(data):
    """How a sprint record names this register: its meta.scope."""
    return (data.get("meta", {}).get("scope") or "").strip()


def row_ref(data, row_id):
    return "%s %s" % (scope_code(data), row_id)


def record_line(register_path, data, row, effect):
    """The row's line for the sprint record's Committed items, in its shape.
    `Area` is left for the user: the register does not know which area a
    project serves."""
    hours = row.get(ESTIMATE)
    return "| %s %s | %s |  |  | **pulled in %s**; effect: %s |" % (
        row_ref(data, row["ID"]), row.get("Title", ""),
        ("%gh" % hours) if hours is not None else "",
        "%d-%s" % (date.today().day, D.MONTHS[date.today().month - 1]), effect)


def pull_in_gate(data, row, edit, log):
    """Refuse to start or close an uncommitted row without an answer. Returns
    the record line for a pull-in, else None."""
    pulled, outside = edit.pulled_in, edit.outside_sprint
    status = row.get("Status")
    sprint = current_sprint(data)
    end = calendar_end(data)
    if (status in STARTS_WORK and status != edit.was and not sprint and end
            and end[1] and date.today().isoformat() > end[1]):
        log.note("no sprint runs today, so this was not checked against one. "
                 + calendar_end_hint(data).replace("\n  run:", " Run:"))
    if status not in STARTS_WORK or status == edit.was or not sprint:
        if pulled or outside:
            sys.exit("--pulled-in and --outside-sprint answer a move to Implementing "
                     "or Done in the running sprint; this edit is not one.")
        return None
    if committed_now(row, sprint):
        if pulled or outside:
            sys.exit("Item %s is committed to %s already: no answer is needed."
                     % (row["ID"], sprint))
        return None
    if pulled and outside:
        sys.exit("One answer: --pulled-in or --outside-sprint, not both.")
    when = "%d-%s" % (date.today().day, D.MONTHS[date.today().month - 1])
    if pulled:
        row[SPRINT_ADDED] = sprint
        add_note(row, "Pulled into %s on %s; effect: %s." % (sprint, when, pulled.strip().rstrip(".")))
        log.change("Sprint Added=%s (pulled in; effect: %s)" % (sprint, pulled))
        return record_line(edit.register, data, row, pulled.strip().rstrip("."))
    if outside:
        add_note(row, "Worked outside the sprint (%s), %s: %s." % (sprint, when, outside.strip().rstrip(".")))
        log.change("noted as worked outside %s" % sprint)
        return None
    sys.exit("Item %s is not committed to %s, the sprint running today, so this "
             "is a pull-in or work outside the sprint. Answer one:\n"
             "  --pulled-in \"displaces nothing\"   (or \"delays <the committed item>\")\n"
             "  --outside-sprint \"<why: a correction of past work, or work kept out of the sprint>\""
             % (row["ID"], sprint))


def finish(args, data, note):
    elsewhere = written_elsewhere(args.register)
    if elsewhere:
        sys.exit(elsewhere)
    print(note)
    if getattr(args, "dry_run", False):
        print("\n  dry run - nothing written.")
        return 0
    R.save(args.register, data)
    for name, _reason in R.stale_views(args.register):
        print("  note: %s is now stale - rerun refresh_wbs.py" % name)
    return 0


# --------------------------------------------------------------------------- #

def field_values(args):
    """The plain fields `add` and `set` write, as (field, value) from the flags."""
    return [("Parent", as_id(args.parent)), ("Code", args.code),
            ("Type", args.type), ("Class", args.klass), ("Nature", args.nature),
            ("Delivers", args.delivers), ("Status", args.status),
            ("Priority", args.priority), ("Owner", args.owner),
            (KEY_DELIVERABLE, args.key_deliverable),
            ("Horizon", args.horizon), ("Category", args.category),
            ("Role", args.role)]


def cmd_add(args):
    data = R.load(args.register)
    # next_id returns 0 for an empty collection; IDs here start at 1.
    row = {"ID": R.next_id(data, ITEMS) or 1, "Title": args.title}
    for key, value in field_values(args) + [("Description", args.description)]:
        if value:
            row[key] = value
    row.setdefault("Status", "Portfolio Backlog")
    row.setdefault("Type", "Story")
    row.setdefault("Nature", "Build")
    row.setdefault("Class", "Product")
    refuse(row_problems(data, row), "Not added")
    refuse(owner_gate(data, row, None), "Not added")
    created, edit = Log(), Edit.from_args(args, creating=True)
    apply_closure(data, row, edit, created)
    apply_dates(data, row, edit, created)
    apply_sprints(data, row, edit, created)
    apply_milestone(data, row, edit, created)
    apply_release(data, row, edit, created, "Item")
    commit_status(data, row, edit, created)
    # A row added straight into Implementing or Done takes the same stamps a
    # status change does - adding is just the first write of that status.
    clear_horizon_on_close(data, row, edit, created)
    stamp_actuals(data, row, edit, created)
    stamp_sprint_ended(data, row, edit, created)
    R.add_row(data, ITEMS, row)
    placed = place_under_parent(data, row, edit, created)
    line = pull_in_gate(data, row, edit, created) or placed
    # The 100% rule: work added under a parent that carries its own estimate
    # must fit inside it, or that estimate becomes the original one.
    parent = find(data, args.parent) if args.parent else None
    if parent is not None and parent.get(ESTIMATE):
        created.note("parent %s carries its own estimate (%gh). Its children "
                       "are its estimate now; `check` compares the two"
                       % (parent.get("ID"), parent[ESTIMATE]))
    # Stamped values are announced, as `set` announces them, so a wrong one
    # can be corrected.
    code = finish(args, data, "Added item %s  %s%s" % (
        row["ID"], args.title, "\n  " + "\n  ".join(created) if created else ""))
    if line:
        print("\n  Add to the sprint record's Committed items, today:\n  " + line)
    if not (row.get("Description") or "").strip():
        print("\n  No description yet. Its shape for a %s (references/descriptions.md):\n  %s"
              % (row.get("Type", "row"), description_template(row).replace("\n", "\n  ")))
    # A new row is where its role is decided, as its estimate is: proposed by
    # the agent, validated by the user (operation 4g).
    if vocabulary(data, "role") and not effective_role(data, row["ID"])[0]:
        print("\n  No role, own or inherited. Propose one with the estimate: wbs.py set --id %s --role ... "
              "(roles: %s)" % (row["ID"], ", ".join(vocabulary(data, "role"))))
    return code


# A row's description by its type (references/descriptions.md): one sentence
# on what it delivers or changes, then the labels for its type. Nature picks
# the shape for an Analyse or a Fix; the type does the rest.
DESCRIPTION_LABELS = {
    "Deliverable": ("Purpose", "Not"),
    "Feature": ("Value", "Approach", "Not", "PRD"),
    "Story": ("Problem", "Approach"),
    "Task": (),
}
NATURE_LABELS = {"Analyse": ("Question", "Decides"), "Fix": ("Symptom", "Cause")}


def description_template(row):
    kind = row.get("Type")
    labels = NATURE_LABELS.get(row.get("Nature")) if kind in ("Story", "Task") else None
    labels = labels if labels is not None else DESCRIPTION_LABELS.get(kind, ("Problem",))
    noun = kind in ("Deliverable", "Feature")
    lead = "<what it %s, in one sentence>" % ("is or adds" if noun else "changes")
    return "\n".join([lead] + ["%s: <...>" % l for l in labels])


def cmd_set(args):
    data = R.load(args.register)
    row = find(data, args.id)
    if row is None:
        sys.exit("No item with ID %s." % args.id)
    values = field_values(args)
    values.insert(2, ("Title", args.title))      # after Code, where `set` has always listed it
    edits = [(k, v) for k, v in values if v is not None]
    # The row as this edit would leave it, held to the rules before anything is
    # written - and only for the fields it writes.
    after = dict(row)
    for key, value in edits:
        if value == "":
            after.pop(key, None)
        else:
            after[key] = value
    refuse(row_problems(data, after, fields={k for k, _ in edits}),
           "Item %s not changed" % args.id)
    refuse(owner_gate(data, after, row.get("Status")), "Item %s not changed" % args.id)

    changed = Log()
    was = row.get("Status")
    edit = Edit.from_args(args, was=was)
    for key, value in edits:
        if value == "":                      # explicit clear
            row.pop(key, None)
            changed.change("%s cleared" % key)
        else:
            row[key] = value
            changed.change("%s=%s" % (key, value))
    if any(k == "Parent" for k, _ in edits):
        reindex(data)
    apply_dates(data, row, edit, changed)
    apply_sprints(data, row, edit, changed)
    apply_milestone(data, row, edit, changed)
    apply_release(data, row, edit, changed, "Item")
    commit_status(data, row, edit, changed)
    apply_closure(data, row, edit, changed)
    apply_reopen(data, row, edit, changed)
    clear_horizon_on_close(data, row, edit, changed)
    stamp_actuals(data, row, edit, changed)
    stamp_sprint_ended(data, row, edit, changed)
    placed = place_under_parent(data, row, edit, changed) if args.parent else None
    if not args.parent and (getattr(args, "reopen_parent", None) is not None
                            or args.in_sprint or args.later):
        sys.exit("--reopen-parent, --in-sprint and --later go with --parent: they "
                 "answer what a row placed under a parent means.")
    line = pull_in_gate(data, row, edit, changed) or placed
    if not changed:
        sys.exit("Nothing to change. Pass at least one field.")
    code = finish(args, data, "Item %s: %s" % (args.id, ", ".join(changed)))
    if line:
        print("\n  Add to the sprint record's Committed items, today:\n  " + line)
    reached = reached_now(data, row, was)
    if reached:
        print("\n  " + reached)
    return code


def cmd_note(args):
    data = R.load(args.register)
    row = find(data, args.id)
    if row is None:
        sys.exit("No item with ID %s." % args.id)
    if not args.text.strip():
        sys.exit("The note is empty.")
    title = (args.title or "").strip()
    if ":" in title or "\n" in title:
        sys.exit("A note's title is one line with no colon: the colon ends it. "
                 "Put the rest in the text.")
    pinned = add_note(row, args.text, title)
    return finish(args, data, "Item %s: note added %s" % (
        args.id, "below the closure note" if pinned else "at the top of Comments"))


# --------------------------------------------------------------------------- #
# Splitting partly done work. Carrying a partly done row whole credits
# the hours done in one sprint to the sprint where it closes. A split closes
# what was delivered in its sprint and keeps the rest open, and every piece
# keeps the commitment history, so each sprint still shows what it committed
# and delivered hours count once.

SPLIT_MARK = re.compile(r"\bSplit from ID (\d+)\b")
SPLIT_COPY = ("Class", "Nature", "Delivers", "Priority", "Owner", "Category", "Role",
              SPRINT_PLANNED, SPRINT_ADDED, CARRIED)


def split_piece_of(row):
    """The ID a row was split from, when `split` made it a piece of its parent."""
    hit = SPLIT_MARK.search(row.get("Comments") or "")
    return hit.group(1) if hit and same_id(hit.group(1), row.get("Parent")) else None


def cmd_split(args):
    """Close what was delivered in a sprint and keep the rest open.

    The first split turns the row into the parent of the two pieces: it keeps
    its ID, its sprint commitment, its baseline and its own estimate, which
    the Breakdown then shows as the original. Splitting a piece again closes
    that piece with what was delivered and adds the rest beside it, under the
    same parent: a split cuts by sprint, not by meaning, so it adds no layer.
    """
    data = R.load(args.register)
    row = find(data, args.id)
    if row is None:
        sys.exit("No item with ID %s." % args.id)
    rid = id_key(row.get("ID"))
    if has_children(data, rid):
        sys.exit("Item %s has children: its effort is theirs. Close or carry "
                 "them instead of splitting it." % rid)
    if row.get("Status") in CLOSED:
        sys.exit("Item %s is %s: there is nothing left to split."
                 % (rid, row.get("Status")))
    sprint = args.sprint or next(
        (s for s in reversed([row.get(SPRINT_PLANNED)] + carried(row)
                             + [row.get(SPRINT_ADDED)]) if s), None)
    if not sprint:
        sys.exit("Item %s names no sprint. Pass --sprint: the sprint the "
                 "delivered part closes in." % rid)
    known = sprint_calendar(data)
    if known and sprint not in known:
        sys.exit("%r is not a sprint in this register's calendar." % sprint)
    if sprint not in sprint_ids(row):
        sys.exit("Item %s was never in %s. A split closes the part delivered "
                 "in a sprint the row was in." % (rid, sprint))
    if args.delivered <= 0:
        sys.exit("--delivered is the hours done; with none, carry the row whole.")
    whole = lambda h: int(h) if h is not None and float(h).is_integer() else h
    args.delivered = whole(args.delivered)
    own = row.get(ESTIMATE)
    rest = whole(args.rest_effort if args.rest_effort is not None else (
        round(own - args.delivered, 2) if own else None))
    if rest is None:
        sys.exit("Item %s has no estimate, so the rest cannot be derived. "
                 "Pass --rest-effort." % rid)
    if rest <= 0:
        sys.exit("Nothing is left (%gh estimated, %gh delivered): close the "
                 "row instead, or pass --rest-effort for what remains."
                 % (own or 0, args.delivered))

    piece_of = split_piece_of(row)
    parent = find(data, piece_of) if piece_of else row
    level = row.get("Type") if row.get("Type") in ("Story", "Task") else "Story"
    title = parent.get("Title", "")      # pieces are named from what they split
    changed, made = Log(), []
    when = today_text()

    def piece(title_text, effort):
        new = {"ID": R.next_id(data, ITEMS) or 1, "Parent": parent["ID"],
               "Title": title_text, "Type": level, ESTIMATE: effort}
        for field in SPLIT_COPY:
            if row.get(field):
                new[field] = list(row[field]) if field == CARRIED else row[field]
        if row.get(ACCEPTANCE):
            new[ACCEPTANCE] = row[ACCEPTANCE]
        R.add_row(data, ITEMS, new)
        kids = [r for r in R.rows(data, ITEMS) if same_id(r.get("Parent"), parent["ID"])]
        if parent.get("Code"):
            new["Code"] = "%s.%d" % (parent["Code"], len(kids))
        return new

    if piece_of:
        # A piece split again: it closes as the delivered part, and the rest
        # goes beside it, under the same parent.
        done = row
        done[ESTIMATE] = args.delivered
        done["Title"] = args.done_title or "%s - done in %s" % (title, sprint)
        changed.change("item %s: Estimated Effort %gh -> %gh delivered, retitled"
                       % (rid, own or 0, args.delivered))
    else:
        done = piece(args.done_title or "%s - done in %s" % (title, sprint),
                     args.delivered)
        made.append(done)
        # A parent's plan and actuals are its children's span: they move.
        if row.get(ACTUAL_START):
            done[ACTUAL_START] = row.pop(ACTUAL_START)
    remainder = piece(args.rest_title or "%s - rest after %s" % (title, sprint), rest)
    made.append(remainder)
    for field in ("Planned Start", "Planned End"):
        if row.get(field):
            remainder[field] = row.pop(field)
    if row.get("Tracked Externally"):
        remainder["Tracked Externally"] = row.pop("Tracked Externally")
    if row.get("Description"):
        remainder["Description"] = row["Description"]
    remainder["Status"] = "Not Started"

    # The delivered part keeps only the commitments up to the sprint it closes
    # in: a later carry on it would count finished work as that sprint's
    # carryover. The rest keeps the full history.
    order = sorted(known, key=lambda k: known[k][0] or "") if known else []
    pos = lambda sp: order.index(sp) if sp in order else sp
    after = lambda sp: sp and (pos(sp) > pos(sprint) if (sp in order and sprint in order) else sp > sprint)
    kept = [c for c in carried(done) if not after(c)]
    if carried(done) != kept:
        changed.change("item %s: Sprint Carried %s -> %s (only up to %s)"
                       % (done["ID"], ", ".join(carried(done)), ", ".join(kept) or "none", sprint))
        if kept:
            done[CARRIED] = kept
        else:
            done.pop(CARRIED, None)
    if after(done.get(SPRINT_ADDED)):
        done.pop(SPRINT_ADDED)

    # Close the delivered part in the sprint being closed, not in whichever
    # sprint the close-out happens to run in.
    edit = Edit(status="Done", closure=args.closure, actual_end=args.actual_end,
                was=done.get("Status"))
    done["Status"] = "Done"
    apply_closure(data, done, edit, changed)
    if args.actual_end:
        check_date(ACTUAL_END, args.actual_end)
        done[ACTUAL_END] = args.actual_end
    stamp_actuals(data, done, edit, changed)
    done[SPRINT_ENDED] = sprint
    done.pop("Horizon", None)

    for new in made:
        add_note(new, "Split from ID %s at the %s close-out: %s." % (
            parent["ID"], sprint, "the part delivered there" if new is done
            else "what was left, %gh" % rest))
    if piece_of:
        add_note(done, "Split again at the %s close-out: %gh delivered here, "
                       "%gh left in ID %s." % (sprint, args.delivered, rest,
                                               remainder["ID"]))
    add_note(parent, "Split at the %s close-out: %s%gh delivered in ID %s, %gh "
                     "left in ID %s." % (
                         sprint, "" if piece_of else "%gh estimated; " % (own or 0),
                         args.delivered, done["ID"], rest, remainder["ID"]))

    lines = ["Split item %s in %s" % (rid, sprint)]
    if not piece_of:
        lines.append("item %s is now the parent: its %gh is the original "
                     "estimate, its sprint commitment and baseline stay"
                     % (rid, own or 0))
    lines.append("item %s: %s, Done in %s, %gh" % (done["ID"], done["Title"],
                                                   sprint, args.delivered))
    lines.append("item %s: %s, Not Started, %gh, committed as %s"
                 % (remainder["ID"], remainder["Title"], rest,
                    ", ".join(sprint_ids(remainder)) or "-"))
    lines += changed
    lines.append("Task tracker: the open task for ID %s now serves ID %s, with %gh "
                 "left; planning carries ID %s on with --sprint-carried"
                 % (rid, remainder["ID"], rest, remainder["ID"]))
    return finish(args, data, "\n  ".join(lines))


# --------------------------------------------------------------------------- #
# Closing out unfinished rows. The close-out decides, for each row the
# sprint held and did not finish, where it goes: on to the next sprint, onto a
# named later one, back to the backlog, or out. The decision is recorded on the
# row, not in a tracker, so it reads the same whichever tracker a team uses.

def closeout_line(data, row, entry):
    """The row's line for the record's Carryover table."""
    entry = entry or {}
    return "| %s %s | %s | %s | %s |" % (
        row_ref(data, row["ID"]), row.get("Title", ""),
        entry.get("Outcome") or "**undecided**", entry.get("Target", ""),
        entry.get("Reason", ""))


def cmd_closeout(args):
    """Record where a row the sprint held, and did not finish, goes next.

    One decision per row per sprint, made at the close-out while the why is
    fresh. The row's commitment history stays as it is, so the closed sprint
    still counts it as committed and not delivered; what changes is that the
    row is no longer live in that sprint, so `check` stops asking about it and
    planning finds it only where its target says.
    """
    data = R.load(args.register)
    row = find(data, args.id)
    if row is None:
        sys.exit("No item with ID %s." % args.id)
    rid, sprint, outcome = row.get("ID"), args.sprint, args.outcome
    known = sprint_calendar(data)
    if not known:
        sys.exit("This register has no sprint calendar.\n  run: wbs.py sprints import")
    if sprint not in known:
        sys.exit(unknown_sprint(data, sprint))
    status = row.get("Status")
    if status == "Done":
        sys.exit("Item %s is Done: a finished row is closed, not closed out. Finished "
                 "and never relabelled, it counts as delivered already." % rid)
    if status == "Cancelled":
        sys.exit("Item %s is Cancelled already: there is nothing left to decide." % rid)
    if sprint not in held_sprints(row):
        sys.exit("Item %s was never in %s: neither committed nor pulled in." % (rid, sprint))
    # The close-out belongs on the sprint's last day, but it can start earlier
    # when the day calls for it; only a sprint not yet begun has nothing to
    # close. The first decision is what tells the board the close-out began.
    starts, ends = known[sprint]
    today = date.today().isoformat()
    if starts and today < starts:
        sys.exit("%s starts on %s: there is nothing to close out yet." % (sprint, starts))
    early = bool(ends) and today < ends
    done = closeout_for(row, sprint)
    if done:
        sys.exit("Item %s was closed out of %s already: %s on %s. Its decision stands; "
                 "a later change is the next sprint's." % (rid, sprint, done.get("Outcome"), done.get("On")))
    latest = latest_held(data, row)
    if latest != sprint:
        sys.exit("Item %s is in %s, later than %s: close it out of that one." % (rid, latest, sprint))

    reason = (args.reason or "").strip()
    closure = args.closure
    if outcome == "drop":
        if not (closure or "").strip():
            sys.exit("Dropping item %s needs --closure: why it was dropped and where "
                     "anything it held went. It becomes the row's closure note." % rid)
        if reason:
            sys.exit("--reason goes with carry, land and park; a drop's why is its --closure.")
        reason = closure.strip()
    else:
        if closure is not None:
            sys.exit("--closure goes with --outcome drop.")
        if not reason:
            sys.exit("Closing item %s out of %s needs --reason: why it did not finish there."
                     % (rid, sprint))

    order = sprint_order(data)
    at = order.index(sprint)
    nxt = order[at + 1] if at + 1 < len(order) else None
    target = None
    if outcome == "carry":
        if args.target:
            sys.exit("A carry goes to the next sprint (%s). For a later one: --outcome land "
                     "--target <sprint>." % (nxt or "none in the calendar"))
        if not nxt:
            sys.exit("The calendar holds no sprint after %s.\n%s" % (sprint, calendar_end_hint(data)))
        target = nxt
    elif outcome == "land":
        if not args.target:
            sys.exit("Landing needs --target: the sprint whose planning looks at it again.")
        if args.target not in known:
            sys.exit(unknown_sprint(data, args.target))
        if order.index(args.target) <= at:
            sys.exit("%s is not after %s." % (args.target, sprint))
        if args.target == nxt:
            sys.exit("%s is the next sprint: that is --outcome carry." % nxt)
        target = args.target
    elif args.target:
        sys.exit("--target goes with carry and land: a %s row has no sprint in view." % outcome)

    changed, extra = Log(), ""
    entry = {"Sprint": sprint, "Outcome": outcome}
    if target:
        entry["Target"] = target
    entry["Reason"] = one_paragraph(reason)
    entry["On"] = date.today().isoformat()
    row[CLOSEOUTS] = closeouts(row) + [entry]
    changed.change("%s += %s %s%s" % (CLOSEOUTS, sprint, outcome, " -> %s" % target if target else ""))
    if outcome == "park":
        if row.pop("Horizon", None):
            changed.change("Horizon cleared")
        if status not in UNCOMMITTED:
            row["Status"] = "Portfolio Backlog"
            changed.change("Status=Portfolio Backlog (was %s)" % status)
        # Parked work is not under way. The date goes into the note, so the
        # fact that it was started is kept where it is read.
        if row.get(ACTUAL_START) and not has_children(data, rid):
            extra = " Started %s." % row.pop(ACTUAL_START)
            changed.change("Actual Start cleared (kept in the note)")
    if outcome == "drop":
        edit = Edit(status="Cancelled", closure=closure, was=status)
        row["Status"] = "Cancelled"
        changed.change("Status=Cancelled (was %s)" % status)
        apply_closure(data, row, edit, changed)
        clear_horizon_on_close(data, row, edit, changed)
        stamp_actuals(data, row, edit, changed)
    what = {"carry": "carried to %s" % target, "land": "landed on %s" % target,
            "park": "parked in the backlog", "drop": "dropped"}[outcome]
    add_note(row, "Closed out of %s, %s: %s%s" % (
        sprint, what, "see the closure note." if outcome == "drop" else entry["Reason"], extra))
    changed.change("note added")

    if early:
        changed.change("an early close-out: %s runs until %s" % (sprint, ends))
    code = finish(args, data, "Item %s closed out of %s: %s\n  %s"
                  % (rid, sprint, what, "\n  ".join(changed)))
    print("\n  Add to the sprint record's Carryover table:\n  " + closeout_line(data, row, entry))
    print("  And take its task out of %s in the team's tracker." % sprint)
    return code


def cmd_closeouts(args):
    """A sprint's unfinished rows with what the close-out decided, or the
    rows the close-out sent to a sprint, for its planning to look at again."""
    if bool(args.sprint) == bool(args.target):
        sys.exit("One of --sprint (what a close-out decided) or --target (what "
                 "planning looks at again).")
    paths = (with_portfolio(args, args.registers, args.sprint or args.target, args.json)
             if getattr(args, "portfolio", None)
             else args.registers or wbs_registers(os.path.abspath(args.root or os.getcwd())))
    found = []
    for path in paths:
        data = R.load(path)
        for row in R.rows(data, ITEMS):
            if args.sprint:
                s = args.sprint
                if s not in held_sprints(row):
                    continue
                if row.get("Status") == "Done" and row.get(SPRINT_ENDED) == s:
                    continue
                entry = closeout_for(row, s)
                if entry:
                    state = entry.get("Outcome")
                elif row.get("Status") == "Done":
                    state = "done in %s" % (row.get(SPRINT_ENDED) or "?")
                elif row.get("Status") == "Cancelled":
                    state = "cancelled"
                elif latest_held(data, row) != s:
                    state = "in %s" % latest_held(data, row)
                else:
                    state = "undecided"
            else:
                if row.get("Status") in CLOSED or open_sprint(data, row):
                    continue
                entry = closeout_for(row, latest_held(data, row)) or {}
                if entry.get("Target") != args.target:
                    continue
                state = entry.get("Outcome")
            found.append({"scope": data.get("meta", {}).get("scope", path), "id": row.get("ID"),
                          "ref": "%s %s" % (row_ref(data, row["ID"]), row.get("Title", "")),
                          "state": state, "hours": row.get(ESTIMATE),
                          "entry": entry, "line": closeout_line(data, row, entry)})
    if args.json:
        print(json.dumps([{k: v for k, v in f.items() if k != "line"} for f in found], indent=2))
        return 0
    if args.target:
        if not found:
            print("No row was carried or landed on %s." % args.target)
            return 0
        print("%d row(s) the close-out sent to %s, for its planning:" % (len(found), args.target))
        for f in found:
            e = f["entry"]
            print("  %s  (%s from %s%s): %s" % (
                f["ref"], OUTCOME_WORDS[e["Outcome"]], e["Sprint"],
                ", %gh" % f["hours"] if f["hours"] is not None else "", e.get("Reason", "")))
        return 0
    if not found:
        print("Every row %s held finished there: no carryover to decide." % args.sprint)
        return 0
    undecided = [f for f in found if f["state"] == "undecided"]
    print("%d row(s) %s held did not finish there; %d undecided." % (len(found), args.sprint, len(undecided)))
    print("Carryover table (| Item | Outcome | Target | Why it did not finish |):")
    for f in found:
        decided = f["state"] in OUTCOMES or f["state"] == "undecided"
        print("  " + (f["line"] if decided else "| %s | %s |  |  |" % (f["ref"], f["state"])))
    return 0


# --------------------------------------------------------------------------- #
# Milestones. PMBOK's milestone list, kept beside the WBS rather than in
# it: a named, dated event with no effort, reached when the rows naming it are
# done. A row's one end date cannot tell a deliverable reached in stages - a
# PoC proven in February, production a year later - and a milestone can, for
# several capabilities at once. Its stage comes from the register's own
# vocabulary, so every deliverable in a project reads on the same columns.

MILESTONES = "milestones"
MILESTONE_ID = re.compile(r"^M(\d+)$")


def milestones(data):
    return R.rows(data, MILESTONES) if MILESTONES in data else []


def find_milestone(data, mid):
    return next((m for m in milestones(data) if m.get("ID") == mid), None)


def kids_of(data):
    kids = {}
    for r in R.rows(data, ITEMS):
        if r.get("Parent") not in (None, "") and r.get("Status") != "Cancelled":
            kids.setdefault(id_key(r.get("Parent")), []).append(r)
    return kids


def latest_of(resolved):
    """The resolved date that ends last (dates.latest gives only its end)."""
    resolved = [r for r in resolved if r]
    return max(resolved, key=lambda r: r["end"]) if resolved else None


def as_text(iso):
    y, mo, dd = (int(x) for x in iso.split("-"))
    return "%d-%s-%d" % (y, D.MONTHS[mo - 1], dd)


def landed(row, kids):
    """When a row landed: its own Actual End, or a parent's latest child's."""
    if row.get("Status") == "Cancelled":
        return None
    own = D.resolve(row.get(ACTUAL_END))
    below = kids.get(id_key(row.get("ID")))
    if own or not below:
        return own
    ends = [e for e in (landed(k, kids) for k in below) if e]
    return latest_of(ends) if ends else None


def planned(data, row, kids):
    """When a row is expected to land: a parent's latest child; a Done leaf by
    when it landed; an open leaf by its Planned End, else the end of the sprint
    it is committed to, which the roadmap draws it across anyway."""
    if row.get("Status") == "Cancelled":
        return None
    below = kids.get(id_key(row.get("ID")))
    if below:
        ends = [e for e in (planned(data, k, kids) for k in below) if e]
        return latest_of(ends) if ends else None
    if row.get("Status") == "Done":
        return D.resolve(row.get(ACTUAL_END)) or D.resolve(row.get("Planned End"))
    own = D.resolve(row.get("Planned End"))
    if own:
        return own
    sprint = latest_held(data, row)
    ends = sprint_calendar(data).get(sprint, (None, None))[1] if sprint else None
    return D.resolve(as_text(ends)) if ends else None


def against(base, when):
    """'on plan', 'late' or 'early', at the coarser precision of the two."""
    if not base or not when:
        return None
    amount = D.variance(base, when)["amount"]
    return "late" if amount > 0 else "early" if amount < 0 else "on plan"


def milestone_state(data, m, kids=None):
    """A milestone as derived from its rows: reached, open, no work, or dropped."""
    kids = kids if kids is not None else kids_of(data)
    rows = [r for r in R.rows(data, ITEMS)
            if r.get("Milestone") == m.get("ID") and r.get("Status") != "Cancelled"]
    base = D.resolve(m.get("Baseline"))
    st = {"id": m.get("ID"), "title": m.get("Title", ""), "stage": m.get("Stage"),
          "baseline": base["text"] if base else None,
          "rows": [r["ID"] for r in rows],
          "done": [r["ID"] for r in rows if r.get("Status") == "Done"],
          "actual": None, "plan": None, "against": None}
    if m.get("Status") == "Dropped":
        st["state"] = "dropped"
    elif not rows:
        st["state"] = "no work"
    elif all(r.get("Status") == "Done" for r in rows):
        ends = [e for e in (landed(r, kids) for r in rows) if e]
        actual = latest_of(ends) if ends else None
        st.update(state="reached", actual=actual["text"] if actual else None,
                  against=against(base, actual))
    else:
        ends = [e for e in (planned(data, r, kids) for r in rows) if e]
        plan = latest_of(ends) if ends else None
        started = any(r.get("Status") in ("Implementing", "Done") for r in rows)
        st.update(state="in progress" if started else "open",
                  plan=plan["text"] if plan else None,
                  against=against(base, plan))
        if base and base["end"] < date.today().isoformat():
            st["against"] = "late"
    return st


def journey(data, rid):
    """A row's journey: its direct children by the stages (or the milestones)
    named beneath it. Each cell says how far that child has got at that stage.
    Computed here once; the dashboard and the status report read it."""
    row = find(data, rid)
    if row is None:
        return None
    kids = kids_of(data)
    items = R.rows(data, ITEMS)
    sub = subtree_ids(data, row["ID"])
    beneath = [r for r in items if id_key(r.get("ID")) in sub
               and r.get("Status") != "Cancelled" and r.get("Milestone")]
    named = {r["Milestone"] for r in beneath}
    ms = [m for m in milestones(data) if m.get("ID") in named and m.get("Status") != "Dropped"]
    if not ms:
        return None
    states = {m["ID"]: milestone_state(data, m, kids) for m in ms}
    stages = vocabulary(data, "stage")
    if all(m.get("Stage") for m in ms):
        keys = [s for s in stages if any(m.get("Stage") == s for m in ms)]
        columns = [{"key": s, "label": s, "milestones": [states[m["ID"]] for m in ms if m.get("Stage") == s]}
                   for s in keys]
    else:
        order = sorted(ms, key=lambda m: ((D.resolve(m.get("Baseline")) or {}).get("end") or "9999",
                                          int(MILESTONE_ID.match(m["ID"]).group(1)) if MILESTONE_ID.match(m["ID"]) else 0))
        columns = [{"key": m["ID"], "label": m.get("Title", m["ID"]), "milestones": [states[m["ID"]]]}
                   for m in order]
    out = []
    for child in sorted(kids.get(id_key(row["ID"]), []), key=lambda r: (str(r.get("Code") or ""), r["ID"])):
        below = subtree_ids(data, child["ID"]) | {id_key(child["ID"])}
        under = [r for r in beneath if id_key(r.get("ID")) in below]
        cells = []
        for col in columns:
            ids = {m["id"] for m in col["milestones"]}
            mine = [r for r in under if r.get("Milestone") in ids]
            if not mine:
                cells.append({"state": "none"})
            elif all(r.get("Status") == "Done" for r in mine):
                ends = [e for e in (landed(r, kids) for r in mine) if e]
                cells.append({"state": "done", "date": latest_of(ends)["text"] if ends else None})
            else:
                ends = [e for e in (planned(data, r, kids) for r in mine) if e]
                started = any(r.get("Status") in ("Implementing", "Done") for r in mine)
                cells.append({"state": "in progress" if started else "planned",
                              "date": latest_of(ends)["text"] if ends else None})
        out.append({"id": child["ID"], "title": child.get("Title", ""), "cells": cells})
    return {"row": row["ID"], "title": row.get("Title", ""), "columns": columns, "rows": out}


def apply_milestone(data, row, edit, log):
    value = edit.milestone
    if value is None:
        return
    if value == "":
        if row.pop("Milestone", None) is not None:
            log.change("Milestone cleared")
        return
    m = find_milestone(data, value)
    if m is None:
        sys.exit("%r is not a milestone in this register.\n  known: %s"
                 % (value, ", ".join(x["ID"] for x in milestones(data)) or "none - wbs.py milestone add"))
    if m.get("Status") == "Dropped":
        sys.exit("Milestone %s was dropped; a row cannot reach it." % value)
    # A milestone is the only owner of its rows' release scope, so a
    # row bringing a scope of its own would hold a second answer.
    own = [f for f in (RELEASE, RELEASE_OUT) if row.get(f)] if edit.release is None \
        and edit.release_out is None else []
    if own:
        sys.exit("Item %s has its own %s. A row naming a milestone takes its release scope "
                 "from the milestone: set it there (wbs.py milestone set --id %s --release ...), "
                 "then clear the row's (--release '' / --release-out '' --reason ...)."
                 % (row.get("ID"), " and ".join(own), value))
    row["Milestone"] = value
    log.change("Milestone=%s" % value)


def reached_now(data, row, was):
    """When a row's close reaches its milestone, say so and ask for the evidence."""
    mid = row.get("Milestone")
    if not mid or row.get("Status") != "Done" or was == "Done":
        return None
    m = find_milestone(data, mid)
    st = milestone_state(data, m) if m else None
    if not st or st["state"] != "reached":
        return None
    return ("Milestone %s %s is reached (%s%s). Note how it was shown:\n"
            "  wbs.py milestone note --id %s \"...\""
            % (mid, st["title"], st["actual"] or "date unknown",
               ", %s against %s" % (st["against"], st["baseline"]) if st["against"] else "", mid))


def check_stage(data, stage):
    if stage in (None, ""):
        return
    allowed = vocabulary(data, "stage")
    if stage not in allowed:
        sys.exit("%r is not a stage in this register.\n  stages: %s" % (
            stage, ", ".join(allowed) or "none yet - wbs.py stages <register> \"Proven\" \"Production\""))


def cmd_milestone(args):
    data = R.load(args.register)
    data.setdefault(MILESTONES, [])
    action = args.milestone_command
    if action == "add":
        check_stage(data, args.stage)
        nums = [int(MILESTONE_ID.match(m["ID"]).group(1)) for m in milestones(data)
                if MILESTONE_ID.match(id_key(m.get("ID")))]
        m = {"ID": "M%d" % (max(nums) + 1 if nums else 1), "Title": args.title}
        if args.stage:
            m["Stage"] = args.stage
        if args.baseline:
            check_date("Baseline", args.baseline)
            m["Baseline"] = args.baseline
        if args.description:
            m["Description"] = args.description
        R.add_row(data, MILESTONES, m)
        return finish(args, data, "Added milestone %s  %s%s%s\n  Rows reach it with: wbs.py set --id <n> --milestone %s"
                      % (m["ID"], m["Title"], " | %s" % args.stage if args.stage else "",
                         " | baseline %s" % args.baseline if args.baseline else "", m["ID"]))
    m = find_milestone(data, args.id)
    if m is None:
        sys.exit("No milestone %s." % args.id)
    changed = []
    if action == "set":
        if args.title:
            m["Title"] = args.title
            changed.append("Title=%s" % args.title)
        if args.stage is not None:
            check_stage(data, args.stage)
            if args.stage:
                m["Stage"] = args.stage
            else:
                m.pop("Stage", None)
            changed.append("Stage=%s" % (args.stage or "cleared"))
        if args.description is not None:
            m["Description"] = args.description
            changed.append("Description set")
        if args.baseline:
            # Written once, like a row's: a baseline that can be quietly edited
            # is just another plan.
            if m.get("Baseline"):
                sys.exit("Milestone %s has a baseline (%s). Moving it is: wbs.py milestone "
                         "rebaseline --id %s --baseline <date> --reason \"...\""
                         % (m["ID"], m["Baseline"], m["ID"]))
            check_date("Baseline", args.baseline)
            m["Baseline"] = args.baseline
            changed.append("Baseline=%s" % args.baseline)
        # The milestone decides its rows' release scope.
        scoped = Log()
        apply_release(data, m, Edit(release=args.release, release_out=args.release_out,
                                    reason=args.reason), scoped, "Milestone")
        changed.extend(scoped.changes())
        if not changed:
            sys.exit("Nothing to change.")
    elif action == "rebaseline":
        if not (args.reason or "").strip():
            sys.exit("Moving a baseline needs --reason: the record of why.")
        check_date("Baseline", args.baseline)
        before = m.get("Baseline")
        m["Baseline"] = args.baseline
        log_schedule(data, m["ID"], "Baseline", before, args.baseline, args.reason)
        changed.append("Baseline %s -> %s (logged)" % (before or "none", args.baseline))
    elif action == "note":
        title = (args.title or "").strip()
        if ":" in title or "\n" in title:
            sys.exit("A note's title is one line with no colon.")
        add_note(m, args.text, title)
        changed.append("note added")
    elif action == "drop":
        if not (args.closure or "").strip():
            sys.exit("Dropping a milestone needs --closure: why, and where its rows went.")
        m["Status"] = "Dropped"
        m["Comments"] = ("Closure %s (Dropped): %s\n\n%s" % (today_text(), one_paragraph(args.closure),
                                                            m.get("Comments") or "")).strip()
        named = [r["ID"] for r in R.rows(data, ITEMS)
                 if r.get("Milestone") == m["ID"] and r.get("Status") not in CLOSED]
        changed.append("dropped" + ("; open rows still naming it: %s - move or clear them"
                                    % ", ".join(str(i) for i in named) if named else ""))
    return finish(args, data, "Milestone %s: %s" % (m["ID"], ", ".join(changed)))


def cmd_milestones(args):
    data = R.load(args.register)
    kids = kids_of(data)
    states = [milestone_state(data, m, kids) for m in milestones(data)]
    if args.json:
        print(json.dumps(states, indent=2))
        return 0
    if not states:
        print("No milestones yet. Add one: wbs.py milestone add <register> \"Title\" [--stage S] [--baseline DATE]")
        return 0
    for s in states:
        when = ("reached %s" % s["actual"] if s["state"] == "reached" else
                "plan %s" % s["plan"] if s["plan"] else s["state"])
        print("  %-4s %-12s %s\n       baseline %s | %s%s | %d of %d row(s) done%s"
              % (s["id"], s["stage"] or "-", s["title"], s["baseline"] or "-", when,
                 " (%s)" % s["against"] if s["against"] else "", len(s["done"]), len(s["rows"]),
                 "" if s["state"] in ("reached", "open", "in progress") else " | %s" % s["state"].upper()))
    return 0


def cmd_stages(args):
    data = R.load(args.register)
    vocabs = data.setdefault("meta", {}).setdefault("settings", {}).setdefault("vocabularies", {})
    if not args.names:
        print("Stages: %s" % (", ".join(vocabs.get("stage") or []) or "none set"))
        return 0
    used = {m.get("Stage") for m in milestones(data) if m.get("Stage")}
    lost = sorted(used - set(args.names))
    if lost:
        sys.exit("Milestones use %s, which the new list drops. Keep them, or move "
                 "those milestones first." % ", ".join(lost))
    vocabs["stage"] = list(args.names)
    return finish(args, data, "Stages, in order: %s" % ", ".join(args.names))


# Releases: a scope commitment beside the WBS, not
# a schedule. Rows and milestones record a decision per release - in it
# (Release, one) or out of it (Release Out, a list, each with why) - and every
# other answer is derived: a row naming a milestone is decided by the milestone
# alone; any other row by itself, then its parent, up the tree. For a release
# a row reads In, Moved (out of it, in another), Deferred (out of it, in none)
# or Undecided; a row decided into another release is not in its view at all.
# Counts run over the level scope is decided at: Features, and Deliverables
# with no Feature beneath them.

RELEASES = "releases"
RELEASE_ID = re.compile(r"^R(\d+)$")
RELEASE = "Release"
RELEASE_OUT = "Release Out"
SCOPE_STATES = ("in", "moved", "deferred", "undecided")
UNDECIDED_WINDOW_DAYS = 14


def releases(data):
    return R.rows(data, RELEASES) if RELEASES in data else []


def find_release(data, rid):
    return next((r for r in releases(data) if r.get("ID") == rid), None)


def release_outs(thing):
    outs = thing.get(RELEASE_OUT)
    return outs if isinstance(outs, list) else []


def decision(thing, rid):
    """What a row or milestone itself says about release rid: 'in', 'out',
    ('elsewhere', R) when it is in another release, or None."""
    if any(o.get("Release") == rid for o in release_outs(thing)):
        return "out"
    if thing.get(RELEASE) == rid:
        return "in"
    if thing.get(RELEASE):
        return "elsewhere"
    return None


def scope_walk(data, row):
    """The things that may decide a row's scope, nearest first, each with its
    source: the row (or its milestone), then each parent (or its milestone).
    The walk ends at the first milestone: a milestone answers alone."""
    cur, seen, first = row, set(), True
    while cur is not None and id_key(cur.get("ID")) not in seen:
        seen.add(id_key(cur.get("ID")))
        mid = cur.get("Milestone")
        m = find_milestone(data, mid) if mid else None
        if m is not None:
            yield m, ({"kind": "via", "milestone": mid} if first else
                      {"kind": "from", "id": cur.get("ID"), "milestone": mid})
            return
        yield cur, ({"kind": "own"} if first else {"kind": "from", "id": cur.get("ID")})
        parent = cur.get("Parent")
        cur = find(data, parent) if parent not in (None, "") else None
        first = False


def home_release(data, row):
    """The release a row is in, if any: the nearest Release on its walk that
    no nearer thing was decided out of."""
    outs = set()
    for thing, _src in scope_walk(data, row):
        if thing.get(RELEASE):
            return None if thing[RELEASE] in outs else thing[RELEASE]
        outs |= {o.get("Release") for o in release_outs(thing)}
    return None


def release_scope(data, row, rid):
    """A row's scope for release rid: {'state', 'source', 'home'}. State is
    'in', 'moved', 'deferred', 'undecided', or None when the row was decided
    into another release and so is not in rid's view."""
    said, source, last, outs = None, None, None, set()
    for thing, src in scope_walk(data, row):
        last = src
        said = decision(thing, rid)
        # A parent's release no longer speaks for a row decided out of it.
        if said == "elsewhere" and thing.get(RELEASE) in outs:
            said = None
        if said:
            source = src
            break
        outs |= {o.get("Release") for o in release_outs(thing)}
    home = home_release(data, row)
    if said == "in":
        state = "in"
    elif said == "out":
        state = "moved" if home and home != rid else "deferred"
    elif said == "elsewhere":
        state = None
    else:
        state, source = "undecided", (last if last and last.get("milestone") else None)
    return {"state": state, "source": source, "home": home}


def source_text(source):
    if not source:
        return ""
    if source["kind"] == "own":
        return "own"
    if source["kind"] == "via":
        return "via %s" % source["milestone"]
    if source.get("milestone"):
        return "from ID %s via %s" % (source["id"], source["milestone"])
    return "from ID %s" % source["id"]


def scope_label(data, row, rid):
    """How a row reads for a release: 'R1', 'R1 - Moved · R2', 'R1 - Deferred',
    'R1 - Undecided'; None when it is not in R1's view."""
    s = release_scope(data, row, rid)
    if s["state"] is None:
        return None
    if s["state"] == "in":
        return rid
    if s["state"] == "moved":
        return "%s - Moved · %s" % (rid, s["home"])
    return "%s - %s" % (rid, s["state"].capitalize())


def in_pool(data, row):
    """The level scope is decided at: Product Features, and Product
    Deliverables with no Feature beneath them. Cancelled rows are not counted."""
    if row.get("Status") == "Cancelled" or row.get("Class", "Product") != "Product":
        return False
    if row.get("Type") == "Feature":
        return True
    if row.get("Type") != "Deliverable":
        return False
    sub = subtree_ids(data, row["ID"])
    return not any(r.get("Type") == "Feature" and id_key(r.get("ID")) in sub
                   for r in R.rows(data, ITEMS))


def release_counts(data, rid, rows=None):
    """Per state, the pool rows (and how many of the In ones are Done)."""
    rows = rows if rows is not None else [r for r in R.rows(data, ITEMS) if in_pool(data, r)]
    out = {s: [] for s in SCOPE_STATES}
    for r in rows:
        st = release_scope(data, r, rid)["state"]
        if st == "undecided" and r.get("Status") in CLOSED:
            continue                    # a row already closed is not a decision to make
        if st:
            out[st].append(r["ID"])
    done = [i for i in out["in"] if (find(data, i) or {}).get("Status") == "Done"]
    return out, done


def counts_text(counts, done=None):
    parts = ["%d %s" % (len(counts[s]), s) for s in SCOPE_STATES]
    if done:
        parts[0] += " (%d done)" % len(done)
    return ", ".join(parts)


def release_state(data, rel, kids=None):
    """A release as derived from its In rows: its plan, and on plan or late
    against its baseline; shipped and dropped are recorded, not derived."""
    kids = kids if kids is not None else kids_of(data)
    rid = rel.get("ID")
    base = D.resolve(rel.get("Baseline"))
    pool = [r for r in R.rows(data, ITEMS) if in_pool(data, r)]
    counts, done = release_counts(data, rid, pool)
    st = {"id": rid, "title": rel.get("Title", ""), "baseline": base["text"] if base else None,
          "status": rel.get("Status") or "Planned", "shipped_on": rel.get("Shipped On"),
          "plan": None, "against": None, "counts": counts, "done": done}
    if st["status"] == "Planned":
        ends = [e for e in (planned(data, find(data, i), kids) for i in counts["in"]) if e]
        plan = latest_of(ends) if ends else None
        st.update(plan=plan["text"] if plan else None, against=against(base, plan))
        if base and base["end"] < date.today().isoformat():
            st["against"] = "late"
    elif st["status"] == "Shipped":
        st["against"] = against(base, D.resolve(rel.get("Shipped On")))
    return st


def next_release(data):
    """The planned release due first (by baseline; those without one last)."""
    live = [r for r in releases(data) if not r.get("Status")]
    if not live:
        return None
    return min(live, key=lambda r: ((D.resolve(r.get("Baseline")) or {}).get("end") or "9999",
                                    int(RELEASE_ID.match(r["ID"]).group(1))
                                    if RELEASE_ID.match(str(r.get("ID"))) else 0))


def check_release(data, rid, what):
    rel = find_release(data, rid)
    if rel is None:
        sys.exit("%r is not a release in this register.\n  known: %s"
                 % (rid, ", ".join(r["ID"] for r in releases(data)) or "none - wbs.py release add"))
    if rel.get("Status") and what == "in":
        sys.exit("Release %s is %s; nothing more goes into it." % (rid, rel["Status"].lower()))
    return rel


def apply_release(data, thing, edit, log, label):
    """Record a scope decision on a row or a milestone. Out takes a reason, and
    so does every change that undoes an earlier decision, so a Moved row
    always says why. The why goes into the thing's notes."""
    if edit.release is None and edit.release_out is None:
        return
    if label == "Item" and thing.get("Milestone") and (edit.release or edit.release_out):
        sys.exit("Item %s names milestone %s, which decides its release scope: "
                 "wbs.py milestone set --id %s --release ... / --release-out ... --reason \"...\""
                 % (thing.get("ID"), thing["Milestone"], thing["Milestone"]))
    reason = (edit.reason or "").strip()

    def need_reason(why):
        if not reason:
            sys.exit("%s %s: %s needs --reason, the record of why." % (label, thing.get("ID"), why))

    outs = list(release_outs(thing))
    if edit.release_out is not None:
        if edit.release_out == "":
            if outs:
                need_reason("clearing its Release Out decisions")
                thing.pop(RELEASE_OUT, None)
                add_note(thing, "Release Out cleared (was out of %s): %s"
                         % (", ".join(o.get("Release", "?") for o in outs), reason), "Release scope")
                log.change("Release Out cleared")
                outs = []
        else:
            rid = edit.release_out
            check_release(data, rid, "out")
            if any(o.get("Release") == rid for o in outs):
                sys.exit("%s %s is already out of %s." % (label, thing.get("ID"), rid))
            need_reason("out of %s" % rid)
            outs.append({"Release": rid, "Reason": one_paragraph(reason), "On": date.today().isoformat()})
            thing[RELEASE_OUT] = outs
            if thing.get(RELEASE) == rid:
                thing.pop(RELEASE)
            add_note(thing, "Out of %s: %s" % (rid, reason), "Release scope")
            log.change("out of %s" % rid)
    if edit.release is not None:
        before = thing.get(RELEASE)
        if edit.release == "":
            if before:
                need_reason("clearing Release %s" % before)
                thing.pop(RELEASE)
                add_note(thing, "Release %s cleared: %s" % (before, reason), "Release scope")
                log.change("Release cleared")
        elif edit.release != before:
            rid = edit.release
            check_release(data, rid, "in")
            if before:
                # Moving between releases is deciding out of the first one.
                need_reason("moving from %s to %s" % (before, rid))
                outs.append({"Release": before, "Reason": one_paragraph(reason),
                             "On": date.today().isoformat()})
                add_note(thing, "Moved from %s to %s: %s" % (before, rid, reason), "Release scope")
                log.change("out of %s" % before)
            if any(o.get("Release") == rid for o in outs):
                need_reason("back into %s after it was decided out" % rid)
                outs = [o for o in outs if o.get("Release") != rid]
                add_note(thing, "Back into %s: %s" % (rid, reason), "Release scope")
            if outs:
                thing[RELEASE_OUT] = outs
            else:
                thing.pop(RELEASE_OUT, None)
            thing[RELEASE] = rid
            log.change("Release=%s" % rid)


def cmd_release(args):
    data = R.load(args.register)
    data.setdefault(RELEASES, [])
    action = args.release_command
    if action == "add":
        nums = [int(RELEASE_ID.match(r["ID"]).group(1)) for r in releases(data)
                if RELEASE_ID.match(id_key(r.get("ID")))]
        rel = {"ID": "R%d" % (max(nums) + 1 if nums else 1), "Title": args.title}
        if args.baseline:
            check_date("Baseline", args.baseline)
            rel["Baseline"] = args.baseline
        if args.description:
            rel["Description"] = args.description
        R.add_row(data, RELEASES, rel)
        return finish(args, data, "Added release %s  %s%s\n  Rows and milestones go into it with "
                      "--release %s; out of it with --release-out %s --reason \"...\""
                      % (rel["ID"], rel["Title"], " | baseline %s" % args.baseline if args.baseline else "",
                         rel["ID"], rel["ID"]))
    rel = find_release(data, args.id)
    if rel is None:
        sys.exit("No release %s." % args.id)
    changed = []
    if action == "set":
        if args.title:
            rel["Title"] = args.title
            changed.append("Title=%s" % args.title)
        if args.description is not None:
            rel["Description"] = args.description
            changed.append("Description set")
        if args.baseline:
            if rel.get("Baseline"):
                sys.exit("Release %s has a baseline (%s). Moving it is: wbs.py release rebaseline "
                         "--id %s --baseline <date> --reason \"...\"" % (rel["ID"], rel["Baseline"], rel["ID"]))
            check_date("Baseline", args.baseline)
            rel["Baseline"] = args.baseline
            changed.append("Baseline=%s" % args.baseline)
        if not changed:
            sys.exit("Nothing to change.")
    elif action == "rebaseline":
        if not (args.reason or "").strip():
            sys.exit("Moving a baseline needs --reason: the record of why.")
        check_date("Baseline", args.baseline)
        before = rel.get("Baseline")
        rel["Baseline"] = args.baseline
        log_schedule(data, rel["ID"], "Baseline", before, args.baseline, args.reason)
        changed.append("Baseline %s -> %s (logged)" % (before or "none", args.baseline))
    elif action == "note":
        title = (args.title or "").strip()
        if ":" in title or "\n" in title:
            sys.exit("A note's title is one line with no colon.")
        add_note(rel, args.text, title)
        changed.append("note added")
    elif action == "ship":
        if rel.get("Status"):
            sys.exit("Release %s is already %s." % (rel["ID"], rel["Status"].lower()))
        # Like the sprint close-out: every open row still in the release is
        # decided before it ships - moved to a later one, or out.
        still = [r for r in R.rows(data, ITEMS) if r.get("Status") not in CLOSED
                 and release_scope(data, r, rel["ID"])["state"] == "in"]
        if still:
            lines = ["  %s %s (%s)" % (r["ID"], r.get("Title", ""),
                                       source_text(release_scope(data, r, rel["ID"])["source"]))
                     for r in still]
            sys.exit("Release %s has %d open row(s) still in it. Decide each where its scope is set "
                     "(own, or the row or milestone named), then ship:\n%s\n"
                     "  move:  wbs.py set --id N --release R<later> --reason \"...\"\n"
                     "  out:   wbs.py set --id N --release-out %s --reason \"...\""
                     % (rel["ID"], len(still), "\n".join(lines), rel["ID"]))
        on = args.on or today_text()
        check_date("Shipped On", on)
        rel["Status"] = "Shipped"
        rel["Shipped On"] = on
        changed.append("shipped %s" % on)
    elif action == "drop":
        if not (args.closure or "").strip():
            sys.exit("Dropping a release needs --closure: why, and where its scope went.")
        rel["Status"] = "Dropped"
        rel["Comments"] = ("Closure %s (Dropped): %s\n\n%s" % (today_text(), one_paragraph(args.closure),
                                                              rel.get("Comments") or "")).strip()
        named = [str(t.get("ID")) for t in R.rows(data, ITEMS) + milestones(data)
                 if t.get(RELEASE) == rel["ID"] and t.get("Status") not in CLOSED + ("Dropped",)]
        changed.append("dropped" + ("; still in it: %s - move them, or clear them with a reason"
                                    % ", ".join(named) if named else ""))
    return finish(args, data, "Release %s: %s" % (rel["ID"], ", ".join(changed)))


def cmd_releases(args):
    data = R.load(args.register)
    kids = kids_of(data)
    states = [release_state(data, r, kids) for r in releases(data)]
    if args.json:
        print(json.dumps(states, indent=2))
        return 0
    if not states:
        print("No releases yet. Add one: wbs.py release add <register> \"Title\" [--baseline DATE]")
        return 0
    for s in states:
        when = ("shipped %s" % s["shipped_on"] if s["status"] == "Shipped" else
                "dropped" if s["status"] == "Dropped" else
                "plan %s" % s["plan"] if s["plan"] else "no plan yet")
        print("  %-4s %s\n       baseline %s | %s%s\n       %s"
              % (s["id"], s["title"], s["baseline"] or "-", when,
                 " (%s)" % s["against"] if s["against"] else "", counts_text(s["counts"], s["done"])))
    return 0


def cmd_scope(args):
    data = R.load(args.register)
    rid = args.release
    if find_release(data, rid) is None:
        sys.exit("No release %s." % rid)
    rows = [r for r in R.rows(data, ITEMS) if r.get("Status") != "Cancelled"
            and (args.all or in_pool(data, r))]
    out = []
    for r in rows:
        s = release_scope(data, r, rid)
        if s["state"] is None or (args.state and s["state"] != args.state):
            continue
        if s["state"] == "undecided" and r.get("Status") in CLOSED and not args.all:
            continue
        out.append({"id": r["ID"], "code": r.get("Code"), "title": r.get("Title", ""),
                    "type": r.get("Type"), "status": r.get("Status"), "priority": r.get("Priority"),
                    "state": s["state"], "label": scope_label(data, r, rid),
                    "source": source_text(s["source"]), "home": s["home"]})
    counts, done = release_counts(data, rid)
    if args.json:
        print(json.dumps({"release": rid, "counts": {k: len(v) for k, v in counts.items()},
                          "done": len(done), "rows": out}, indent=2))
        return 0
    rel = find_release(data, rid)
    print("%s %s: %s" % (rid, rel.get("Title", ""), counts_text(counts, done)))
    print("  (counted: Features, and Deliverables with no Feature beneath them)\n")
    for o in out:
        why = " (%s)" % o["source"] if o["source"] else ""
        if o["state"] == "undecided" and o["source"].startswith(("via", "from ID")):
            why = " (%s has no decision about %s)" % (o["source"].split()[-1], rid)
        print("  %-6s %-9s %-12s %s%s" % (o["id"], o["state"], o["status"] or "-", o["title"], why))
    return 0


# A project's categories: its own list, in order, which add,
# set and check hold Category to. Without a list Category is free text. A row
# without one takes its nearest categorised ancestor's, so categorising the
# deliverables is enough; it is computed wherever it is read, never stored.

def inherited(data, rid, field):
    """(value, the ID it comes from) for a row: its own `field`, else its
    nearest ancestor's that has one; (None, None) when none above it does."""
    cur, seen = find(data, rid), set()
    while cur is not None and id_key(cur.get("ID")) not in seen:
        seen.add(id_key(cur.get("ID")))
        if cur.get(field):
            return cur[field], cur.get("ID")
        cur = find(data, cur.get("Parent")) if cur.get("Parent") not in (None, "") else None
    return None, None


def effective_category(data, rid):
    """(category, the ID it comes from): its own, else its nearest categorised ancestor's."""
    return inherited(data, rid, "Category")


# Roles: who would traditionally do a row's work - the product
# manager, the tech lead, the backend engineer - as against Owner, who did it.
# The register keeps its own list, seeded from a template by project type;
# without one Role is free text. Like Category, a row without a role takes its
# nearest ancestor's, so tagging the deliverables and features is usually
# enough, and the inherited value is computed where it is read, never stored.

ROLE_TEMPLATES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                              "references", "role-templates.json")


def role_templates():
    with open(ROLE_TEMPLATES, encoding="utf-8") as f:
        return json.load(f)["templates"]


# A role's colour, the same in the dashboard and every report: the palette's
# fixed order (validated for colour-blind separation in this order) follows the
# role list's order. Past eight roles the rest share a grey; untagged work is a
# lighter grey. Colour follows the role, never its rank in a chart.
ROLE_PALETTE = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"]
OTHER_ROLE_COLOUR, NO_ROLE_COLOUR = "#8a8984", "#d6d5ce"


def role_colours(datas):
    """{role: colour} over the registers' role lists, in order, first register first."""
    order = []
    for data in datas:
        for role in vocabulary(data, "role"):
            if role not in order:
                order.append(role)
        for r in data.get(ITEMS, []):
            if r.get("Role") and r["Role"] not in order:
                order.append(r["Role"])
    out = {r: (ROLE_PALETTE[i] if i < len(ROLE_PALETTE) else OTHER_ROLE_COLOUR) for i, r in enumerate(order)}
    out[NO_ROLE] = NO_ROLE_COLOUR
    return out


def effective_role(data, rid):
    """(role, the ID it comes from): its own, else its nearest ancestor's."""
    return inherited(data, rid, "Role")


def team(data, active_only=True):
    return [m for m in data.get(TEAM) or []
            if m.get("Name") and not (active_only and m.get("Status") == "Left")]


def effective_owner(data, rid):
    """(owner, where it comes from) for a row.

    Its own Owner, else its nearest ancestor's, else the team's only active
    member: a one-person register should not need every row typed with the
    same name. Derived where it is read and never written, so adding a second
    person to the team stops the fallback without rows to clean up.
    """
    owner, src = inherited(data, rid, "Owner")
    if owner:
        return owner, ("own" if same_id(src, rid) else "from ID %s" % src)
    members = team(data)
    if len(members) == 1:
        return members[0]["Name"], "the only team member"
    return None, None


def owner_gate(data, after, was):
    """Starting work in a team of more than one needs someone to own it.

    The people figures credit work to its owner, and a row started by nobody
    in particular would be credited to nobody. One person needs nothing: the
    fallback names them. Refused, with the answer, as an unstated pull-in is.
    """
    if after.get("Status") != "Implementing" or was == "Implementing":
        return []
    members = team(data)
    if len(members) < 2 or after.get("Owner"):
        return []
    if after.get("Parent") not in (None, "") and inherited(data, after["Parent"], "Owner")[0]:
        return []
    return ["Status=Implementing with no owner, and the team has %d people: pass --owner "
            "(on the team: %s)" % (len(members), ", ".join(m["Name"] for m in members))]


def untagged(data):
    """Open Features and Deliverables with no role of their own or above,
    Musts first, each with its open leaves that inherit nothing either."""
    live = [r for r in R.rows(data, ITEMS) if r.get("Status") != "Cancelled"]
    parents = parent_ids(live)
    rank = {"Must": 0, "Should": 1, "Could": 2, "Won't": 3}
    out = []
    for r in live:
        if r.get("Type") not in DELIVERABLE_LEVELS or r.get("Status") in CLOSED \
                or effective_role(data, r.get("ID"))[0]:
            continue
        leaves = [x for x in (find(data, i) for i in subtree_ids(data, r.get("ID")))
                  if x is not None and x.get("Status") not in CLOSED
                  and x.get("Status") != "Cancelled" and id_key(x.get("ID")) not in parents
                  and not effective_role(data, x.get("ID"))[0]]
        out.append({"id": r.get("ID"), "title": r.get("Title", ""), "type": r.get("Type"),
                    "priority": r.get("Priority") or "", "open_leaves": len(leaves),
                    "h": round(sum(x.get(ESTIMATE) or 0 for x in leaves), 2)})
    out.sort(key=lambda x: (rank.get(x["priority"], 4), x["type"] != "Deliverable", -x["h"]))
    return out


def cmd_categories(args):
    data = R.load(args.register)
    vocabs = data.setdefault("meta", {}).setdefault("settings", {}).setdefault("vocabularies", {})
    if not args.names:
        print("Categories: %s" % (", ".join(vocabs.get("category") or []) or "none set (Category is free text)"))
        return 0
    lost = sorted({id_key(r.get("ID")) for r in data.get(ITEMS, [])
                   if r.get("Category") and r["Category"] not in args.names}, key=int)
    if lost:
        sys.exit("Rows %s have a category the new list drops. Move them first "
                 "(wbs.py set --id N --category ...), or keep it in the list." % ", ".join(lost))
    vocabs["category"] = list(args.names)
    return finish(args, data, "Categories, in order: %s" % ", ".join(args.names))


def cmd_roles(args):
    data = R.load(args.register)
    vocabs = data.setdefault("meta", {}).setdefault("settings", {}).setdefault("vocabularies", {})
    have = vocabs.get("role") or []
    if args.template:
        templates = role_templates()
        if args.template not in templates:
            sys.exit("No role template %r. Templates: %s" % (args.template, ", ".join(templates)))
        if args.names:
            sys.exit("Pass a template or names, not both: seed from the template, then edit the list.")
        if have:
            sys.exit("The register already has roles (%s). A template only seeds an empty list; "
                     "edit it with wbs.py roles <register> <names>." % ", ".join(have))
        names = list(templates[args.template]["roles"])
    elif args.names:
        names = list(args.names)
    elif args.untagged:
        rows = untagged(data)
        if not rows:
            print("Every open Feature and Deliverable has a role, own or inherited.")
            return 0
        print("%d open Feature(s) and Deliverable(s) with no role, Musts first. Tagging one tags its work:" % len(rows))
        for x in rows:
            print("  %-5s %-11s %-6s %s  (%d open leaves, %gh)" % (x["id"], x["type"], x["priority"] or "-",
                                                                   x["title"], x["open_leaves"], x["h"]))
        return 0
    else:
        print("Roles: %s" % (", ".join(have) or "none set (Role is free text)"))
        if not have:
            print("  templates: %s" % ", ".join(role_templates()))
        return 0
    lost = sorted({id_key(r.get("ID")) for r in data.get(ITEMS, [])
                   if r.get("Role") and r["Role"] not in names}, key=int)
    if lost:
        sys.exit("Rows %s have a role the new list drops. Move them first "
                 "(wbs.py set --id N --role ...), or keep it in the list." % ", ".join(lost))
    vocabs["role"] = names
    return finish(args, data, "Roles, in order: %s" % ", ".join(names))


def cmd_team(args):
    """The register's core team: who Owner names, and each one's default
    capacity per sprint (hours without AI). The sprint record's figure for a
    sprint comes first; this is what is used when the record has none."""
    data = R.load(args.register)
    members = R.rows(data, TEAM)
    if args.action == "list" or not args.name:
        if not members:
            print("No team yet: wbs.py team add <register> <name> [--capacity H]")
            return 0
        for m in members:
            print("  %-20s %-14s %s" % (m["Name"], "%gh/sprint" % m["Capacity"] if m.get("Capacity") else "no default",
                                       "left %s" % m.get("Left On", "") if m.get("Status") == "Left" else "active"))
        return 0
    found = [m for m in members if m.get("Name") == args.name]
    if args.action == "add":
        if found:
            sys.exit("%s is already on the team." % args.name)
        row = {"Name": args.name}
        if args.capacity is not None:
            row["Capacity"] = args.capacity
        R.add_row(data, TEAM, row)
        return finish(args, data, "Team: %s added%s" % (
            args.name, " (%gh per sprint)" % args.capacity if args.capacity is not None else ""))
    if not found:
        sys.exit("%s is not on the team. On it: %s" % (args.name, ", ".join(m["Name"] for m in members) or "nobody"))
    m, said = found[0], []
    if args.capacity is not None:
        if args.capacity:
            m["Capacity"] = args.capacity
            said.append("capacity %gh per sprint" % args.capacity)
        else:
            m.pop("Capacity", None)
            said.append("no default capacity")
    if args.left is not None:
        if args.left:
            check_date("Left On", args.left)
            m["Status"], m["Left On"] = "Left", args.left
            said.append("left %s" % args.left)
        else:
            m.pop("Status", None)
            m.pop("Left On", None)
            said.append("active again")
    if not said:
        sys.exit("Nothing to change: pass --capacity or --left.")
    return finish(args, data, "Team: %s - %s" % (args.name, ", ".join(said)))


def cmd_journey(args):
    data = R.load(args.register)
    j = journey(data, args.id)
    if args.json:
        print(json.dumps(j, indent=2))
        return 0
    if not j:
        print("Item %s has no milestones beneath it." % args.id)
        return 0
    word = lambda c: ("done %s" % c["date"] if c["state"] == "done" else
                      "-" if c["state"] == "none" else
                      "%s%s" % (c["state"], " %s" % c["date"] if c.get("date") else ""))
    head = ["%s (%s)" % (c["label"], ", ".join("%s %s" % (m["id"], m["state"] if m["state"] != "reached"
                                                            else "reached %s" % m["actual"])
                                                for m in c["milestones"])) for c in j["columns"]]
    print("Journey of %s %s" % (j["row"], j["title"]))
    print("  | %s | %s |" % ("Item", " | ".join(head)))
    for r in j["rows"]:
        print("  | %s %s | %s |" % (r["id"], r["title"], " | ".join(word(c) for c in r["cells"])))
    return 0


def cmd_check(args):
    if getattr(args, "portfolio", None):
        paths = with_portfolio(args, [args.register] if args.register else [])
        worst = 0
        for path in paths:
            print("%s" % path)
            worst = max(worst, cmd_check(argparse.Namespace(register=path, portfolio=None)))
            print("")
        return worst
    if not args.register:
        sys.exit("Pass the register, or --portfolio <name>.")
    data = R.load(args.register)
    items = R.rows(data, ITEMS)
    known_sprints = {s.get("Sprint") for s in data.get(SPRINTS) or []}
    sprint_window = {s.get("Sprint"): (s.get("Starts"), s.get("Ends"))
                     for s in data.get(SPRINTS) or []}
    errors, warnings = [], []
    team_names = {m["Name"] for m in team(data, active_only=False)}
    running, role_list = current_sprint(data), vocabulary(data, "role")

    seen = {}
    for row in items:
        rid = row.get("ID")
        if rid in seen:
            errors.append("duplicate ID %s" % rid)
        seen[rid] = row

    for row in items:
        rid = row.get("ID")
        # The field rules a write is held to, read from the same place.
        problems = row_problems(data, row)
        errors.extend("item %s: %s" % (rid, p) for p in problems)

        parent = row.get("Parent")
        if parent not in (None, ""):
            above = find(data, parent)
            if above is not None and not any(p.startswith("Parent ") for p in problems)                     and row.get("Status") not in CLOSED and above.get("Status") in CLOSED:
                warnings.append("item %s: open under closed item %s - reopen %s or move %s"
                                % (rid, parent, parent, rid))
        elif row.get("Type") not in DELIVERABLE_LEVELS and row.get("Type"):
            warnings.append("item %s: %s with no Parent" % (rid, row.get("Type")))

        # Open parents only: on a closed one the difference is history, which
        # the dashboard shows; a warning there would have nothing left to decide.
        gap = estimate_gap(data, row) if row.get("Status") not in HORIZON_CLEARS_ON else None
        if gap:
            own, total, unest = gap
            why = ("scope grew, or the estimate was optimistic" if total > own else
                   "the breakdown is incomplete" + (" (%d leaf/leaves unestimated)" % unest if unest else ""))
            warnings.append("item %s: its own estimate is %gh, its children sum to %gh - %s. "
                            "The children are the estimate now; the parent's is the original"
                            % (rid, own, total, why))

        if not row.get("Type"):
            warnings.append("item %s: no Type" % rid)

        # Owner names a team member once the register has a team; a spelling
        # of its own would count the same person's work twice.
        if row.get("Owner") and team_names and row["Owner"] not in team_names:
            warnings.append("item %s: Owner %r is not on the team (%s)"
                            % (rid, row["Owner"], ", ".join(sorted(team_names))))

        # The running sprint's rows are the ones whose figures are being made
        # now: each needs a role, and in a team an owner (operation 4g).
        # Past sprints are history, so they stay quiet.
        if running and committed_now(row, running) and row.get("Status") not in CLOSED:
            if role_list and not effective_role(data, rid)[0]:
                warnings.append("item %s: in %s with no role, own or inherited" % (rid, running))
            if len(team(data)) > 1 and not effective_owner(data, rid)[0]:
                warnings.append("item %s: in %s with no owner, and the team has %d people"
                                % (rid, running, len(team(data))))

        # Horizon is an intention about how soon. A real sprint, or a closed
        # row, settles the question and the intention has to go.
        horizon = row.get("Horizon")
        if horizon:
            if row.get("Status") in HORIZON_CLEARS_ON:
                errors.append("item %s: Horizon=%s on a %s row - closing the "
                              "row supersedes it" % (rid, horizon, row.get("Status")))
            # A closed-out row is no longer live in its sprint: a parked one
            # may be groomed Next again.
            if row.get(SPRINT_PLANNED) and not closed_out(data, row):
                errors.append("item %s: Horizon=%s and Sprint Planned=%s - a "
                              "commitment supersedes an intention"
                              % (rid, horizon, row.get(SPRINT_PLANNED)))

        # Sprint fields hold calendar IDs and nothing else. Silent until the
        # register has a calendar: with no sprints imported there is nothing
        # to check against, and guessing would be worse than saying nothing.
        for field in SPRINT_FIELDS_ON_ITEM:
            value = row.get(field)
            if value and known_sprints and value not in known_sprints:
                errors.append("item %s: %s=%r is not a sprint in the calendar"
                              % (rid, field, value))
        raw = row.get(CARRIED)
        if raw is not None and not isinstance(raw, list):
            errors.append("item %s: %s must be a list of sprint IDs, not %r"
                          % (rid, CARRIED, raw))
        for value in carried(row):
            if known_sprints and value not in known_sprints:
                errors.append("item %s: %s holds %r, not a sprint in the calendar"
                              % (rid, CARRIED, value))
            if value == row.get(SPRINT_PLANNED):
                errors.append("item %s: %s repeats Sprint Planned %s"
                              % (rid, CARRIED, value))
        raw = row.get(CLOSEOUTS)
        if raw is not None and not isinstance(raw, list):
            errors.append("item %s: %s must be a list, not %r" % (rid, CLOSEOUTS, raw))
        for entry in closeouts(row):
            if not isinstance(entry, dict):
                errors.append("item %s: %s holds %r, not an entry" % (rid, CLOSEOUTS, entry))
                continue
            if entry.get("Outcome") not in OUTCOMES:
                errors.append("item %s: closed out of %s as %r, not one of %s"
                              % (rid, entry.get("Sprint"), entry.get("Outcome"), ", ".join(OUTCOMES)))
            for field in ("Sprint", "Target"):
                value = entry.get(field)
                if value and known_sprints and value not in known_sprints:
                    errors.append("item %s: a closeout's %s %r is not a sprint in the calendar"
                                  % (rid, field, value))
            if entry.get("Outcome") in ("carry", "land") and not entry.get("Target"):
                errors.append("item %s: closed out of %s as %s with no Target"
                              % (rid, entry.get("Sprint"), entry.get("Outcome")))

        # Schedule dates. Two answers to whether something finished is one
        # too many, so the dates and the Status have to agree.
        resolved = {}
        for field in C.DATE_FIELDS:
            value = row.get(field)
            if not value:
                continue
            got = D.resolve(value)
            if got is None:
                errors.append("item %s: %s=%r is not a readable date (%s)"
                              % (rid, field, value, D.FORMS))
            else:
                resolved[field] = got

        status = row.get("Status")
        if row.get(ACTUAL_END) and status not in ("Done", "Cancelled"):
            errors.append("item %s: Actual End is set but Status is %r"
                          % (rid, status or "unset"))
        if row.get(ACTUAL_START) and status in ("Not Started", "Portfolio Backlog",
                                                  "Funnel"):
            errors.append("item %s: Actual Start is set but Status is %r"
                          % (rid, status))
        gone = closed_out(data, row)
        if status in UNCOMMITTED and (row.get(SPRINT_PLANNED) or carried(row)) and not gone:
            warnings.append("item %s: committed to %s but Status is %r - a "
                            "commitment means Not Started"
                            % (rid, (carried(row) or [row.get(SPRINT_PLANNED)])[-1],
                               status))
        # The close-out decides where each unfinished row goes. An open row
        # still live in a sprint that has ended was not looked at.
        live = latest_held(data, row)
        if live and status not in CLOSED and not gone and live in sprint_window:
            ends = sprint_window[live][1]
            if ends and CLOSEOUT_RULE_FROM <= ends < date.today().isoformat():
                warnings.append("item %s: in %s, which ended %s, with no closeout - "
                                "decide where it goes: wbs.py closeout --id %s --sprint %s "
                                "--outcome carry|land|park|drop" % (rid, live, ends, rid, live))
        # A committed parent counts as an item and takes its hours
        # from its children in the sprint, so with none of them there the
        # work that finishes it is not named - a refinement gap.
        latest = (carried(row) or [row.get(SPRINT_PLANNED)])[-1]
        if latest and status not in CLOSED and has_children(data, rid) and not gone:
            sub = subtree_ids(data, rid)        # once, not once per row it is tested against
            below = [r for r in items if id_key(r.get("ID")) in sub
                     and r.get("Status") != "Cancelled"]
            if not any(committed_to(r, latest) or latest in (r.get(SPRINT_ADDED),
                                                             r.get(SPRINT_ENDED))
                       for r in below):
                warnings.append("item %s: committed to %s with none of its children "
                                "in it - commit the remaining work under it"
                                % (rid, latest))
        # Work that keeps sliding is a planning problem. A split's
        # rest inherits the commitment history, so this catches it too.
        if status not in CLOSED and len(carried(row)) >= 2:
            warnings.append("item %s: carried into %d sprints (%s) - re-scope it, "
                            "break it down, or drop it out loud"
                            % (rid, len(carried(row)), ", ".join(carried(row))))
        if not has_children(data, rid):
            if status == "Done" and not row.get(ACTUAL_END):
                warnings.append("item %s: Done with no Actual End - the "
                                "roadmap cannot place it" % rid)
            if status == "Implementing" and not row.get(ACTUAL_START):
                warnings.append("item %s: Implementing with no Actual Start"
                                % rid)
        for start_field, end_field in C.DATE_PAIRS:
            a, b = resolved.get(start_field), resolved.get(end_field)
            if a and b and b["end"] < a["start"]:
                errors.append("item %s: %s (%s) ends before %s (%s) begins"
                              % (rid, end_field, b["text"], start_field, a["text"]))

        # A parent's plan and actuals are the span of its descendants, so a
        # stored value there is a second answer the render ignores.
        if has_children(data, rid):
            stored = [f for f in C.PLANNED_FIELDS + C.ACTUAL_FIELDS if row.get(f)]
            if stored:
                warnings.append("item %s: %s stored on a parent - derived at "
                                "render time, so the stored value is ignored"
                                % (rid, ", ".join(stored)))

        # Usually a stale field rather than a mistake, so a warning (R22).
        # A closed-out row has moved on from the sprint it was planned into.
        planned = resolved.get("Planned End")
        sprint_id = row.get(SPRINT_PLANNED)
        if planned and sprint_id and sprint_id in sprint_window and not closeouts(row):
            window = sprint_window[sprint_id]
            if window[1] and (planned["end"] < window[0] or planned["start"] > window[1]):
                warnings.append("item %s: Sprint Planned %s (%s..%s) and Planned "
                                "End %s do not overlap"
                                % (rid, sprint_id, window[0], window[1], planned["text"]))

    if not known_sprints and any(sprint_ids(row) for row in items):
        warnings.append("sprint IDs are in use but the register has no "
                        "calendar - run: wbs.py sprints import")

    # And the inverse, which is the quieter failure: a calendar sits imported
    # and nothing points at it, so `metrics` answers every sprint with
    # "nothing references this sprint yet" and reads as a tooling fault
    # rather than an empty field.
    if known_sprints and not any(sprint_ids(row) for row in items):
        warnings.append("the register has a sprint calendar (%d sprints) but "
                        "no row references any of them - sprint metrics stay "
                        "empty until planning stamps Sprint Planned"
                        % len(known_sprints))

    # `set` refuses a close without a note, so one of these means the row was
    # closed by hand-edit - or before the register adopted the rule.
    rule_from = ((data.get("meta") or {}).get("settings") or {}).get("closure_notes_from")
    def closed_since_rule(r):
        ended = D.resolve(r.get(ACTUAL_END))
        return bool(ended) and (not rule_from or ended["start"] >= rule_from)
    unnoted = [id_key(r.get("ID")) for r in items
               if r.get("Status") in HORIZON_CLEARS_ON and closed_since_rule(r)
               and not CLOSURE_MARK.search(r.get("Comments") or "")]
    if unnoted:
        warnings.append("%d closed row(s)%s have no closure note: %s"
                        % (len(unnoted), " since %s" % rule_from if rule_from else "",
                           ", ".join(unnoted)))

    # Milestones: each named one exists, its stage is the register's,
    # and a live one has work tied to it and has not quietly passed its date.
    known_ms = {}
    for m in milestones(data):
        mid = m.get("ID")
        if not MILESTONE_ID.match(str(mid)) or mid in known_ms:
            errors.append("milestone %r: an ID is M1, M2... and unique" % mid)
        known_ms[mid] = m
        if m.get("Stage") and m["Stage"] not in vocabulary(data, "stage"):
            errors.append("milestone %s: Stage %r is not one of the register's stages" % (mid, m["Stage"]))
    kids = kids_of(data)
    for row in items:
        mid = row.get("Milestone")
        if mid and mid not in known_ms:
            errors.append("item %s: Milestone %s does not exist" % (row.get("ID"), mid))
        elif mid and known_ms[mid].get("Status") == "Dropped" and row.get("Status") not in CLOSED:
            warnings.append("item %s: names milestone %s, which was dropped - move or clear it"
                            % (row.get("ID"), mid))
    for m in known_ms.values():
        st = milestone_state(data, m, kids)
        if st["state"] == "no work":
            warnings.append("milestone %s: no row reaches it - tie its work with set --milestone %s"
                            % (m.get("ID"), m.get("ID")))
        elif st["state"] in ("open", "in progress") and st["baseline"] \
                and D.resolve(m.get("Baseline"))["end"] < date.today().isoformat():
            warnings.append("milestone %s: baseline %s has passed and it is not reached - "
                            "rebaseline it with a reason, or drop it" % (m.get("ID"), st["baseline"]))

    # Releases: each decision names a release that exists, a row naming
    # a milestone leaves its scope to the milestone, and nothing is both in and
    # out of one release. Then the scope still to settle.
    known_rel = {}
    for rel in releases(data):
        rid = rel.get("ID")
        if not RELEASE_ID.match(str(rid)) or rid in known_rel:
            errors.append("release %r: an ID is R1, R2... and unique" % rid)
        known_rel[rid] = rel
    scoped = [("item", r) for r in items] + [("milestone", m) for m in milestones(data)]
    for kind, thing in scoped:
        tid = thing.get("ID")
        rel = thing.get(RELEASE)
        outs = thing.get(RELEASE_OUT)
        if outs is not None and not isinstance(outs, list):
            errors.append("%s %s: Release Out must be a list of {Release, Reason, On}" % (kind, tid))
            outs = []
        if rel and rel not in known_rel:
            errors.append("%s %s: Release %s does not exist" % (kind, tid, rel))
        for o in outs or []:
            if o.get("Release") not in known_rel:
                errors.append("%s %s: Release Out names %r, which does not exist" % (kind, tid, o.get("Release")))
            if not (o.get("Reason") or "").strip():
                errors.append("%s %s: out of %s with no reason" % (kind, tid, o.get("Release")))
            if rel and o.get("Release") == rel:
                errors.append("%s %s: both in and out of %s" % (kind, tid, rel))
        if kind == "item" and thing.get("Milestone") and (rel or outs):
            errors.append("item %s: names milestone %s and has its own release scope - "
                          "set it on the milestone and clear the row's" % (tid, thing["Milestone"]))
    for rid, rel in known_rel.items():
        if not rel.get("Status"):
            base = D.resolve(rel.get("Baseline"))
            if base and base["end"] < date.today().isoformat():
                warnings.append("release %s: baseline %s has passed and it has not shipped - "
                                "ship it, rebaseline it with a reason, or drop it" % (rid, base["text"]))
            continue
        stuck = [r for r in items if r.get("Status") not in CLOSED
                 and release_scope(data, r, rid)["state"] == "in"]
        if stuck:
            warnings.append("release %s is %s but %d open row(s) are still in it (%s) - move them "
                            "or decide them out" % (rid, rel["Status"].lower(), len(stuck),
                                                    ", ".join(str(r["ID"]) for r in stuck[:8])))
    nxt = next_release(data)
    if nxt is not None:
        rid = nxt["ID"]
        silent = [m["ID"] for m in milestones(data) if m.get("Status") != "Dropped"
                  and decision(m, rid) is None and any(r.get("Milestone") == m["ID"]
                                                       and r.get("Status") not in CLOSED for r in items)]
        if silent:
            warnings.append("milestone(s) %s have open rows and no decision about the next release, %s - "
                            "wbs.py milestone set --id M --release %s, or --release-out %s --reason"
                            % (", ".join(silent), rid, rid, rid))
        base = D.resolve(nxt.get("Baseline"))
        soon = base and base["end"] <= (date.today() + timedelta(days=UNDECIDED_WINDOW_DAYS)).isoformat()
        if soon:
            must = [r["ID"] for r in items if in_pool(data, r) and r.get("Priority") == "Must"
                    and r.get("Status") not in CLOSED
                    and release_scope(data, r, rid)["state"] == "undecided"]
            if must:
                warnings.append("release %s (baseline %s): %d Must row(s) still undecided (%s) - "
                                "wbs.py scope --release %s --state undecided"
                                % (rid, base["text"], len(must), ", ".join(str(i) for i in must), rid))

    if "key_deliverables" in data:
        warnings.append("register still carries a key_deliverables collection "
                        "- run migrate")

    for line in errors:
        print("  ERROR   %s" % line)
    for line in warnings[:20]:
        print("  warn    %s" % line)
    if len(warnings) > 20:
        print("  warn    ... and %d more" % (len(warnings) - 20))
    print("\n  %d item(s), %d error(s), %d warning(s)"
          % (len(items), len(errors), len(warnings)))
    return 1 if errors else 0


def cmd_migrate(args):
    """Bring a register onto the three-axis schema. Dry run unless --apply."""
    data = R.load(args.register)
    items = R.rows(data, ITEMS)
    notes = []

    for row in items:
        legacy = row.get("Type")
        if legacy in LEGACY_TYPES:
            mapped = LEGACY_TYPES[legacy]
            if mapped.get("Type") != legacy or len(mapped) > 1:
                row.update(mapped)
                notes.append("item %s: Type %s -> %s"
                             % (row.get("ID"), legacy,
                                ", ".join("%s=%s" % kv for kv in mapped.items())))
        row.setdefault("Nature", "Build")
        row.setdefault("Class", "Product")

    # Next/Future were living in Sprint Planned, mirroring the task tracker's labels.
    # They are a horizon, not a commitment, and the wrong home is why 18 of
    # 45 went stale unnoticed - a field nothing validates cannot rot loudly.
    # Closing the row settles the question, so those are dropped, not moved.
    for row in items:
        horizon = row.get(SPRINT_PLANNED)
        if horizon not in ("Next", "Future"):
            continue
        del row[SPRINT_PLANNED]
        if row.get("Status") in HORIZON_CLEARS_ON:
            notes.append("item %s: Sprint Planned=%s dropped - row is %s"
                         % (row.get("ID"), horizon, row.get("Status")))
        else:
            row["Horizon"] = horizon
            notes.append("item %s: Sprint Planned=%s -> Horizon"
                         % (row.get("ID"), horizon))

    # Planned Release and Released On fold into the six-field schedule.
    # Eight overlapping date fields would let a row hold two answers to
    # when it shipped - the duplication the three-axis Type work removed.
    for row in items:
        for old_field, new_field in (("Planned Release", "Planned End"),
                                     ("Released On", ACTUAL_END)):
            if old_field not in row:
                continue
            value = row.pop(old_field)
            if not value:
                continue
            if D.resolve(value) is None:
                notes.append("!! item %s: %s=%r is not a readable date and was "
                             "left in Comments rather than dropped"
                             % (row.get("ID"), old_field, value))
                row["Comments"] = ("%s [%s was %s]" % (row.get("Comments", ""),
                                                       old_field, value)).strip()
            elif row.get(new_field):
                notes.append("!! item %s: %s=%r dropped - %s already holds %r"
                             % (row.get("ID"), old_field, value, new_field,
                                row[new_field]))
            else:
                row[new_field] = value
                notes.append("item %s: %s -> %s (%s)"
                             % (row.get("ID"), old_field, new_field, value))

    # Parent from Code, which is the only place the hierarchy exists today.
    by_code = {str(r.get("Code")): r for r in items if r.get("Code") not in (None, "")}
    for row in items:
        if row.get("Parent") not in (None, ""):
            continue
        code = str(row.get("Code") or "")
        if "." not in code:
            continue
        parent = by_code.get(code.rsplit(".", 1)[0])
        if parent is not None:
            row["Parent"] = parent["ID"]
            notes.append("item %s: Parent <- %s (from Code %s)"
                         % (row.get("ID"), parent["ID"], code))
    reindex(data)                     # Parent rewritten in place: the size cannot show it

    settings = data.setdefault("meta", {}).setdefault("settings", {})
    vocabs = settings.setdefault("vocabularies", {})
    # A register's vocabulary is the standard one plus any values the project
    # added itself. Migrating adds what the standard has and the register lacks,
    # and renames a value the standard renamed; it never drops one the project
    # added, which would turn every row using it into an error.
    for name, values, renames in (("type", C.TYPES, {}), ("class", C.CLASSES, {}),
                                  ("nature", C.NATURES, {}), ("horizon", C.HORIZONS, {}),
                                  ("delivers", C.DELIVERS, {}), ("key deliverable", C.YESNO, {}),
                                  ("status", C.STATUSES, {"Backlog": "Portfolio Backlog"})):
        have = vocabs.get(name)
        if not have:
            vocabs[name] = list(values)
            notes.append("vocabulary %r registered" % name)
            continue
        renamed = [renames.get(v, v) for v in have]
        added = [v for v in values if v not in renamed]
        merged = [v for v in values] + [v for v in renamed if v not in values]
        if added or renamed != have:
            vocabs[name] = merged
            notes.append("vocabulary %r: %s%s" % (
                name, "added " + ", ".join(added) if added else "",
                ("; " if added else "") + "renamed " + ", ".join(
                    "%s -> %s" % (a, b) for a, b in renames.items() if a in have) if renamed != have else ""))
        own = [v for v in renamed if v not in values]
        if own and (added or renamed != have):
            notes.append("vocabulary %r keeps the register's own: %s" % (name, ", ".join(own)))
    for row in items:
        if row.get("Status") == "Backlog":
            row["Status"] = "Portfolio Backlog"
            notes.append("item %s: Status Backlog -> Portfolio Backlog" % row.get("ID"))
    # The stage vocabulary starts empty and is the project's own, so it is
    # registered once and never filled from a standard.
    if "stage" not in vocabs:
        vocabs["stage"] = list(C.STAGES)
        notes.append("vocabulary 'stage' registered (empty: wbs.py stages sets it)")
    # The role list is the project's own too, seeded later from a template.
    if "role" not in vocabs:
        vocabs["role"] = []
        notes.append("vocabulary 'role' registered (empty: wbs.py roles sets it)")
    for name, spec in ((SPRINTS, C.SPRINT_FIELDS),
                       (SCHEDULE_LOG, C.SCHEDULE_LOG_FIELDS),
                       (MILESTONES, C.MILESTONE_FIELDS),
                       (RELEASES, C.RELEASE_FIELDS),
                       (TEAM, C.TEAM_FIELDS)):
        if name not in data:
            data[name] = []
            notes.append("%s collection added" % name)
        if settings.setdefault("fields", {}).get(name) != spec:
            settings["fields"][name] = spec
            notes.append("%s field order registered" % name)
    if settings.get("fields", {}).get("items") != C.ITEM_FIELDS:
        settings.setdefault("fields", {})["items"] = C.ITEM_FIELDS
        notes.append("item field order updated")

    if "key_deliverables" in data:
        rows = data["key_deliverables"]
        if rows:
            notes.append("!! %d key_deliverables row(s) still present - fold them "
                         "into items as Feature rows with Key Deliverable=Y "
                         "before this collection can be dropped" % len(rows))
        else:
            settings.get("fields", {}).pop("key_deliverables", None)
            del data["key_deliverables"]
            notes.append("empty key_deliverables collection dropped")

    for line in notes:
        print("  %s" % line)
    print("\n  %d change(s)" % len(notes))
    if not args.apply:
        print("\n  dry run - nothing written. Pass --apply to write.")
        return 0
    R.save(args.register, data)
    print("  written to %s" % args.register)
    return 0


def cmd_rebaseline(args):
    """Move a baseline deliberately, recording what it was and why (R10).

    Re-baselining is a real project event, not an edit. Making it its own
    verb is what lets `set` refuse a baseline outright: there is somewhere
    else to go, so the refusal costs nothing and the record survives.
    """
    data = R.load(args.register)
    row = find(data, args.id)
    if row is None:
        sys.exit("No item with ID %s." % args.id)
    wanted = [(f, getattr(args, f.lower().replace(" ", "_")))
              for f in C.BASELINE_FIELDS]
    wanted = [(f, v) for f, v in wanted if v is not None]
    if not wanted:
        sys.exit("Pass at least one of --baseline-start / --baseline-end.")

    changed = []
    for field, value in wanted:
        check_date(field, value)
        before = row.get(field)
        if str(before or "") == str(value):
            continue
        log_schedule(data, row.get("ID"), field, before, value, args.reason)
        if value == "":
            row.pop(field, None)
            changed.append("%s cleared (was %s)" % (field, before))
        else:
            row[field] = value
            changed.append("%s %s -> %s" % (field, before or "unset", value))
    if not changed:
        sys.exit("The baseline already reads that. Nothing recorded.")
    return finish(args, data, "Rebaselined item %s: %s\n  reason: %s"
                  % (args.id, "; ".join(changed), args.reason))


# --------------------------------------------------------------------------- #
# Sprint metrics. The retro asks these, and the register is what can answer
# them: it holds sprint membership, status, effort and the actual dates.
# The task tracker holds the same work as labels, but nothing enforces that the two
# agree, so it verifies rather than computes.

def parent_ids(rows):
    """IDs (as strings) of the rows with a live child among `rows`."""
    return {id_key(r.get("Parent")) for r in rows
            if r.get("Parent") not in (None, "") and r.get("Status") != "Cancelled"}


def hours(rows, parents=frozenset()):
    """Effort over the leaves among `rows`.

    A parent's own estimate is the top-down figure its children replaced (the
    100% rule), so a committed parent adds no hours: its hours in a sprint are
    its children's there, already counted as leaves. It still counts as an
    item - committing it is the promise that the deliverable lands.
    """
    return round(sum(r.get(ESTIMATE) or 0 for r in rows
                     if id_key(r.get("ID")) not in parents), 2)


def estimated(rows, parents=frozenset()):
    """The leaves among `rows` that carry an estimate; a parent needs none."""
    return [r for r in rows
            if id_key(r.get("ID")) not in parents and r.get(ESTIMATE)]


def leaf_count(rows, parents):
    return sum(1 for r in rows if id_key(r.get("ID")) not in parents)


def cycle_days(row):
    """Calendar days from starting a row to finishing it, or None.

    Only possible since the actual dates existed; a task tracker has no
    equivalent. Uses each date's own resolved span, so a month-precision
    actual measures from the start of that month, not a guessed day in it.
    """
    began, ended = D.resolve(row.get(ACTUAL_START)), D.resolve(row.get(ACTUAL_END))
    if not began or not ended:
        return None
    return (date.fromisoformat(ended["end"]) - date.fromisoformat(began["start"])).days


def sprint_populations(rows, sprint):
    """Committed, pulled in and delivered: which rows a sprint holds.

    The one definition of sprint membership. `metrics` counts these and the
    dashboard's Current Sprint board draws them, so the board and the retro
    cannot disagree about what was in the sprint. The caller chooses the rows:
    `metrics` leaves Cancelled out, the board keeps them for its toggle.
    """
    committed = [r for r in rows if committed_to(r, sprint)]
    pulled = [r for r in rows if r.get(SPRINT_ADDED) == sprint
              and not committed_to(r, sprint)]
    delivered = [r for r in rows if r.get(SPRINT_ENDED) == sprint
                 and r.get("Status") == "Done"]
    return committed, pulled, delivered


def sprint_board(rows, sprint):
    """The sprint's cards, each with how it is in the sprint and what it is for.

    One card per row the sprint holds (`sprint_populations`), with:
    - `role`: Committed, Carried in, Pulled in, or Closed here (delivered in
      the sprint without having been committed or pulled into it);
    - `lane`: the ID of the nearest Deliverable at or above the row, else its
      root ancestor, else None - a row with no parent has nothing to serve;
    - `path`: the titles between the lane and the row, top first;
    - `hours`: a leaf's own estimate; a parent's is its leaves' among the
      sprint's cards, since its own estimate covers the whole deliverable.
      `parent` says which it is.

    The WBS dashboard's Current Sprint tab draws from this, and so should any
    report that shows the sprint as a board, so a card sits in the same lane,
    with the same hours, wherever it is shown.
    """
    by_id = {r.get("ID"): r for r in rows}
    committed, pulled, delivered = sprint_populations(rows, sprint)
    role = {}
    for r in delivered:
        role[r.get("ID")] = "Closed here"
    for r in pulled:
        role[r.get("ID")] = "Pulled in"
    for r in committed:
        role[r.get("ID")] = "Carried in" if sprint in carried(r) else "Committed"

    kids = {}
    for r in rows:
        if r.get("Status") != "Cancelled" and r.get("Parent") not in (None, ""):
            kids.setdefault(id_key(r.get("Parent")), []).append(r)

    def card_hours(rid):
        if str(rid) not in kids:
            return by_id[rid].get(ESTIMATE)
        total, stack, seen = 0, list(kids[str(rid)]), set()
        while stack:
            r = stack.pop()
            if id_key(r.get("ID")) in seen:
                continue
            seen.add(id_key(r.get("ID")))
            if id_key(r.get("ID")) in kids:
                stack.extend(kids[id_key(r.get("ID"))])
            elif r.get("ID") in role:
                total += r.get(ESTIMATE) or 0
        return round(total, 2)

    kids = {}
    for r in rows:
        if r.get("Status") != "Cancelled" and r.get("Parent") not in (None, ""):
            kids.setdefault(id_key(r.get("Parent")), []).append(r)

    def card_hours(rid):
        if id_key(rid) not in kids:
            return by_id[rid].get(ESTIMATE)
        total, stack, seen = 0, list(kids[id_key(rid)]), set()
        while stack:
            r = stack.pop()
            if id_key(r.get("ID")) in seen:
                continue
            seen.add(id_key(r.get("ID")))
            if id_key(r.get("ID")) in kids:
                stack.extend(kids[id_key(r.get("ID"))])
            elif r.get("ID") in role:
                total += r.get(ESTIMATE) or 0
        return round(total, 2)

    cards = []
    for rid, how in role.items():
        row, chain = by_id[rid], []
        cur, seen = row, {rid}
        while cur.get("Parent") in by_id and cur.get("Parent") not in seen:
            cur = by_id[cur.get("Parent")]
            seen.add(cur.get("ID"))
            chain.append(cur)                # nearest first
        if row.get("Type") == "Deliverable":
            lane, path = rid, []
        else:
            hit = next((n for n, a in enumerate(chain) if a.get("Type") == "Deliverable"), None)
            if hit is None and chain:
                hit = len(chain) - 1         # no Deliverable above: the root
            lane = chain[hit].get("ID") if hit is not None else None
            path = [a.get("Title", "") for a in reversed(chain[:hit])] if hit else []
        cards.append({"id": rid, "role": how, "lane": lane, "path": path,
                      "hours": card_hours(rid), "parent": id_key(rid) in kids})
    return cards


def sprint_metrics(data, sprint):
    """The four populations, and what each one is worth.

    Committed and pulled-in are kept apart because the difference is where
    over-commitment shows: a sprint that delivered its plan and absorbed
    more is not the same as one that merely hit its number.
    """
    # A row dropped at this sprint's close-out was committed here and not
    # delivered: dropping it must not raise the sprint's completion after the
    # fact. Every other sprint leaves it out, as any Cancelled row.
    live = [r for r in R.rows(data, ITEMS) if r.get("Status") != "Cancelled"
            or (closeout_for(r, sprint) or {}).get("Outcome") == "drop"]
    committed, pulled, delivered = sprint_populations(live, sprint)
    carried = [r for r in committed if r not in delivered]
    unfinished = [r for r in pulled if r not in delivered]
    spans = sorted(d for d in (cycle_days(r) for r in delivered) if d is not None)
    scope = data.get("meta", {}).get("scope", "?")
    # Hours come from leaves only: a parent counts as an item.
    parents = parent_ids(live)
    ends = sprint_calendar(data).get(sprint, (None, None))[1]
    unset = "undecided" if not ends or ends >= CLOSEOUT_RULE_FROM else "not recorded"

    def by_outcome(rows):
        out = {}
        for r in rows:
            key = (closeout_for(r, sprint) or {}).get("Outcome", unset)
            out[key] = out.get(key, 0) + 1
        return out

    return {
        "sprint": sprint,
        "scope": scope,
        "committed": {"n": len(committed), "h": hours(committed, parents),
                      "leaves": leaf_count(committed, parents),
                      "estimated": len(estimated(committed, parents))},
        "pulled_in": {"n": len(pulled), "h": hours(pulled, parents)},
        "delivered": {"n": len(delivered), "h": hours(delivered, parents),
                      "leaves": leaf_count(delivered, parents),
                      "estimated": len(estimated(delivered, parents))},
        # IDs are unique within a register, not across them, so a combined
        # report has to say which project each one belongs to.
        "carryover": {"n": len(carried), "h": hours(carried, parents),
                      "ids": ["%s#%s" % (scope, r.get("ID")) for r in carried],
                      "by_outcome": by_outcome(carried)},
        # Pull-ins count as commitment, so the close-out decides theirs too;
        # they keep their own line, as pulled_in keeps its own from committed.
        "pulled_unfinished": {"n": len(unfinished), "h": hours(unfinished, parents),
                              "ids": ["%s#%s" % (scope, r.get("ID")) for r in unfinished],
                              "by_outcome": by_outcome(unfinished)},
        "cycle_time": {"median_days": median_of(spans), "measured": len(spans),
                       "of": len(delivered), "days": spans},
    }


# --------------------------------------------------------------------------- #
# People, roles and leverage. Who did the work, in which roles,
# against the hours they had. The hours are the ones sprint_metrics counts as
# delivered - leaves only, at their estimate without AI - each given to its
# effective owner and role, so the per-person figures add up to the sprint's
# delivered hours exactly. Leverage is those hours over capacity: how much
# traditional work one hour of the person's time turned into.

def delivered_leaves(data, sprint):
    """The leaves sprint_metrics counts as delivered in `sprint`, with owner and role."""
    live = [r for r in R.rows(data, ITEMS) if r.get("Status") != "Cancelled"
            or (closeout_for(r, sprint) or {}).get("Outcome") == "drop"]
    _committed, _pulled, delivered = sprint_populations(live, sprint)
    parents = parent_ids(live)
    return [attributed(data, r) for r in delivered if id_key(r.get("ID")) not in parents]


def attributed(data, r):
    owner, osrc = effective_owner(data, r.get("ID"))
    role, rsrc = effective_role(data, r.get("ID"))
    return {"scope": data.get("meta", {}).get("scope", "?"), "id": r.get("ID"),
            "title": r.get("Title", ""), "h": r.get(ESTIMATE) or 0,
            "owner": owner or UNASSIGNED, "owner_from": osrc,
            "role": role or NO_ROLE, "role_from": None if rsrc is None else
            ("own" if same_id(rsrc, r.get("ID")) else "from ID %s" % rsrc)}


def team_capacity(datas, names=None):
    """{name: default hours per sprint} across registers, for `names` (all by default).

    Capacity is the person's, not the project's, so it is counted once
    however many registers they work in. Two registers giving the same person
    different defaults cannot both be right, and picking one would be a guess.
    """
    seen = {}
    for data in datas:
        scope = data.get("meta", {}).get("scope", "?")
        for m in team(data):
            if m.get("Capacity") and (names is None or m["Name"] in names):
                seen.setdefault(m["Name"], {})[scope] = m["Capacity"]
    out, clash = {}, []
    for name, by_scope in seen.items():
        if len(set(by_scope.values())) > 1:
            clash.append("%s: %s" % (name, ", ".join("%gh in %s" % (v, s) for s, v in sorted(by_scope.items()))))
        else:
            out[name] = list(by_scope.values())[0]
    if clash:
        raise ValueError("Different default capacities for the same person, and no figure "
                         "for the sprint to settle it:\n    " + "\n    ".join(clash))
    return out


def people_figures(datas, sprint, capacity=None, total=None, defaults=True):
    """Per person: delivered hours by role, roles played, capacity and leverage.

    `capacity` is the sprint's own figures, {name: hours}, from its record; a
    person without one falls back to the team default, then to none - their
    hours and roles still show, leverage does not. `total` is a solo record's
    one capacity line: it is the only person's when exactly one did the work.
    """
    capacity = dict(capacity or {})
    leaves = [x for data in datas for x in delivered_leaves(data, sprint)]
    named = {x["owner"] for x in leaves if x["owner"] != UNASSIGNED}
    if total and not capacity and len(named) == 1:
        capacity = {named.pop(): total}
    unsettled = [n for n in {x["owner"] for x in leaves} if n not in capacity]
    defaults = team_capacity(datas, set(unsettled)) if unsettled and defaults else {}
    people = {}
    for x in leaves:
        p = people.setdefault(x["owner"], {"name": x["owner"], "h": 0.0, "roles": {}, "items": []})
        p["h"] += x["h"]
        p["roles"][x["role"]] = p["roles"].get(x["role"], 0.0) + x["h"]
        p["items"].append("%s#%s" % (x["scope"], x["id"]))
    for name in capacity:
        people.setdefault(name, {"name": name, "h": 0.0, "roles": {}, "items": []})
    out = []
    for p in people.values():
        p["h"] = round(p["h"], 2)
        p["roles"] = [{"role": k, "h": round(v, 2)}
                      for k, v in sorted(p["roles"].items(), key=lambda kv: (kv[0] == NO_ROLE, -kv[1], kv[0]))]
        p["roles_played"] = sum(1 for r in p["roles"] if r["role"] != NO_ROLE and r["h"] > 0)
        p["no_role_h"] = sum(r["h"] for r in p["roles"] if r["role"] == NO_ROLE)
        if p["name"] in capacity:
            p["capacity"], p["capacity_from"] = capacity[p["name"]], "record"
        elif p["name"] in defaults:
            p["capacity"], p["capacity_from"] = defaults[p["name"]], "team default"
        else:
            p["capacity"], p["capacity_from"] = None, None
        p["leverage"] = round(p["h"] / p["capacity"], 1) if p["capacity"] else None
        out.append(p)
    out.sort(key=lambda p: (p["name"] == UNASSIGNED, -p["h"], p["name"]))
    return {"sprint": sprint, "scopes": [d.get("meta", {}).get("scope", "?") for d in datas],
            "delivered_h": round(sum(x["h"] for x in leaves), 2), "people": out}


def backlog_by_role(datas):
    """The open leaves' hours by role: the team the remaining work would
    traditionally need. Leaves only, as everywhere hours are added up."""
    roles = {}
    for data in datas:
        live = [r for r in R.rows(data, ITEMS) if r.get("Status") != "Cancelled"]
        parents = parent_ids(live)
        for r in live:
            if r.get("Status") in CLOSED or id_key(r.get("ID")) in parents:
                continue
            x = attributed(data, r)
            e = roles.setdefault(x["role"], {"role": x["role"], "h": 0.0, "n": 0, "unestimated": 0})
            e["h"] += x["h"]
            e["n"] += 1
            e["unestimated"] += 0 if x["h"] else 1
    out = sorted(roles.values(), key=lambda e: (e["role"] == NO_ROLE, -e["h"], e["role"]))
    for e in out:
        e["h"] = round(e["h"], 2)
    return {"scopes": [d.get("meta", {}).get("scope", "?") for d in datas],
            "open_h": round(sum(e["h"] for e in out), 2), "roles": out}


def person_line(p, leverage=True):
    """`Ana: 251h across 4 roles (Engineer 140h, ...) against 40h, 6.3x` - the
    one sentence the close-out and the reports carry for each person. Without
    leverage, the project-level form: hours and roles only."""
    roles = ", ".join("%s %gh" % (r["role"], r["h"]) for r in p["roles"])
    cap = ("" if not leverage else
           " against %gh (%s), %gx" % (p["capacity"], p["capacity_from"], p["leverage"])
           if p.get("capacity") else ", no capacity known")
    return "%s: %gh across %d role%s%s%s" % (
        p["name"], p["h"], p["roles_played"], "" if p["roles_played"] == 1 else "s",
        " (%s)" % roles if roles else "", cap)


def parse_capacity(values):
    """--capacity "Ana=40" (repeatable, or comma-separated) as ({name: hours}, total).
    A bare number is a solo record's one line: the total, the only person's."""
    out, total = {}, None
    for value in values or []:
        for part in value.split(","):
            if not part.strip():
                continue
            if re.match(r"^\s*\d+(\.\d+)?\s*$", part):
                total = float(part)
                continue
            name, sep, hrs = part.rpartition("=")
            try:
                out[name.strip()] = float(hrs)
            except ValueError:
                sep = ""
            if not sep or not name.strip():
                sys.exit("--capacity takes NAME=HOURS, e.g. \"Ana=40\", or a solo sprint's "
                         "hours alone; got %r" % part)
    return out, total


def cmd_people(args):
    args.register = with_portfolio(args, args.register, args.sprint, args.json)
    if not args.register:
        sys.exit("Pass the registers, or --portfolio <name>.")
    datas = [R.load(p) for p in args.register]
    if args.backlog:
        b = backlog_by_role(datas)
        if args.json:
            print(json.dumps(b, indent=2, ensure_ascii=False))
            return 0
        print("Open work by role, %s: %gh" % (", ".join(b["scopes"]), b["open_h"]))
        for e in b["roles"]:
            print("  %-22s %7gh  %3d item(s)%s" % (e["role"], e["h"], e["n"],
                                                  "  (%d unestimated)" % e["unestimated"] if e["unestimated"] else ""))
        return 0
    if not args.sprint:
        sys.exit("Pass --sprint S, or --backlog.")
    for data in datas:
        known = {s.get("Sprint") for s in data.get(SPRINTS) or []}
        if known and args.sprint not in known:
            sys.exit("%r is not a sprint in %s's calendar." % (args.sprint, data.get("meta", {}).get("scope", "?")))
    try:
        named, total = parse_capacity(args.capacity)
        f = people_figures(datas, args.sprint, named, total)
    except ValueError as err:
        sys.exit(str(err))
    if args.json:
        print(json.dumps(f, indent=2, ensure_ascii=False))
        return 0
    print("%s, %s: %gh delivered" % (f["sprint"], ", ".join(f["scopes"]), f["delivered_h"]))
    for p in f["people"]:
        print("  " + person_line(p))
        if p["no_role_h"]:
            print("    %gh of it has no role yet: tag the deliverables and features (wbs.py set --role)" % p["no_role_h"])
    return 0


def median_of(spans):
    if not spans:
        return None
    ordered = sorted(spans)
    mid = len(ordered) // 2
    return ordered[mid] if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) / 2


def combine(parts):
    """One sprint's figures across several registers.

    A sprint is planned across whatever projects are in play, and capacity is
    the person's, not the project's - so the totals are the meaningful
    numbers and the per-project split is the detail. Cycle time is combined
    from the raw spans: the median of two medians is not a median.
    """
    total = {"sprint": parts[0]["sprint"], "scope": "combined",
             "parts": [p["scope"] for p in parts]}
    for group in ("committed", "pulled_in", "delivered"):
        total[group] = {k: round(sum(p[group].get(k, 0) for p in parts), 2)
                        for k in parts[0][group]}
    for group in ("carryover", "pulled_unfinished"):
        outcomes = {}
        for p in parts:
            for k, n in p[group]["by_outcome"].items():
                outcomes[k] = outcomes.get(k, 0) + n
        total[group] = {
            "n": sum(p[group]["n"] for p in parts),
            "h": round(sum(p[group]["h"] for p in parts), 2),
            "ids": [i for p in parts for i in p[group]["ids"]],
            "by_outcome": outcomes}
    days = [d for p in parts for d in p["cycle_time"]["days"]]
    total["cycle_time"] = {"median_days": median_of(days), "measured": len(days),
                           "of": sum(p["cycle_time"]["of"] for p in parts),
                           "days": sorted(days)}
    return total


def pct(part, whole):
    return None if not whole else round(part / whole * 100)


def outcome_text(counts):
    """`carried 2, parked 1, undecided 3`: the close-out's decisions, in order."""
    order = list(OUTCOMES) + ["undecided", "not recorded"]
    return ", ".join("%s %d" % (OUTCOME_WORDS.get(k, k), counts[k])
                     for k in sorted(counts, key=lambda k: order.index(k) if k in order else 99))


def cmd_metrics(args):
    """One sprint, across however many projects it spanned.

    Planning is often cross-project, and capacity belongs to the person
    rather than to any one register - so the totals are what a close-out
    actually needs, with the per-project split kept visible underneath.
    """
    args.register = with_portfolio(args, args.register, args.sprint, args.json, own=True)
    if not args.register:
        sys.exit("Pass the registers, or --portfolio <name>.")
    parts, windows = [], {}
    reads = getattr(args, "_reads", {})
    for path in args.register:
        # Read in three steps: the project's own tool where it is trusted, then
        # this reader for a format it knows, else not read.
        r = reads.get(os.path.normcase(os.path.realpath(path))) or {}
        if r.get("step") == "own tool" and os.path.normcase(os.path.realpath(r["tool"])) != \
                os.path.normcase(os.path.realpath(__file__)):
            part = own_metrics(r["tool"], path, args.sprint)
            if part is not None:
                part["read_by"] = "own tool"
                parts.append(part)
                continue
            if r.get("format", 1) > R.FORMAT_VERSION:
                print("  not read: %s - its own tool could not run, and its format is newer than this "
                      "reader's" % path, file=sys.stderr if args.json else sys.stdout)
                continue
        data = R.load(path)
        known = {s.get("Sprint"): (s.get("Starts"), s.get("Ends"))
                 for s in data.get(SPRINTS) or []}
        scope = data.get("meta", {}).get("scope", path)
        if known and args.sprint not in known:
            sys.exit("%r is not a sprint in %s's calendar.\n  known: %s"
                     % (args.sprint, scope, ", ".join(sorted(known)) or "(none)"))
        if args.sprint in known:
            windows[scope] = known[args.sprint]
        part = sprint_metrics(data, args.sprint)
        part["read_by"] = "portfolio reader" if getattr(args, "portfolio", None) else "this tool"
        parts.append(part)
    if not parts:
        sys.exit("No register could be read for %s." % args.sprint)

    # Two registers can hold the same sprint ID over different dates if their
    # calendars were seeded from different anchors. Adding those together
    # would report one sprint that never happened.
    if len(set(windows.values())) > 1:
        sys.exit("%s means different dates in different registers, so they "
                 "cannot be added together:\n%s\n  Reseed from one anchor, or "
                 "report them separately."
                 % (args.sprint, "\n".join("    %-22s %s -> %s" % (k, v[0], v[1])
                                           for k, v in sorted(windows.items()))))

    m = combine(parts) if len(parts) > 1 else parts[0]

    if args.json:
        import json
        print(json.dumps({"total": m, "by_project": parts}
                         if len(parts) > 1 else m, indent=2))
        return 0

    c, p, dl, co, ct = (m["committed"], m["pulled_in"], m["delivered"],
                        m["carryover"], m["cycle_time"])
    if len(parts) > 1:
        print("Sprint %s across %d projects: %s\n"
              % (args.sprint, len(parts), ", ".join(m["parts"])))
    else:
        print("Sprint %s\n" % args.sprint)
    own_read = [p_["scope"] for p_ in parts if p_.get("read_by") == "own tool"]
    if own_read:
        print("  Read by          its own tool: %s; the rest by this reader\n" % ", ".join(own_read))
    if not (c["n"] or dl["n"] or p["n"]):
        print("  Nothing references this sprint yet - no row names it as planned, "
              "added or ended.")
        return 0
    print("  Velocity        %d item(s) delivered, %gh" % (dl["n"], dl["h"]))
    if c["n"]:
        print("  Completion      %s%% of items (%d of %d), %s%% of hours (%gh of %gh)"
              % (pct(dl["n"], c["n"]), dl["n"], c["n"],
                 pct(dl["h"], c["h"]) if c["h"] else "-", dl["h"], c["h"]))
        print("  Committed/del.  %gh committed, %gh delivered  (%+gh)"
              % (c["h"], dl["h"], round(dl["h"] - c["h"], 2)))
    else:
        # An invented denominator is the same mistake as an invented baseline.
        print("  Completion      no denominator - nothing carries Sprint Planned "
              "= %s, so what\n                  was committed is unrecorded. The "
              "next planning session fixes it." % args.sprint)
    # Only meaningful against a commitment. With Sprint Planned empty the
    # whole sprint looks pulled in, which says nothing about the sprint and
    # everything about the missing field - and it double-counts the
    # delivered rows, which were also added.
    if p["n"] and c["n"]:
        print("  Pulled in       %d item(s) added after planning, %gh - scope beyond "
              "the commitment" % (p["n"], p["h"]))
    elif p["n"]:
        print("  Pulled in       not distinguishable - with nothing committed, all %d "
              "item(s) added" % p["n"])
        print("                  to this sprint look unplanned, including the "
              "delivered ones")
    if co["n"]:
        print("  Carryover       %d item(s), %gh  (IDs %s)"
              % (co["n"], co["h"], ", ".join(str(i) for i in co["ids"])))
        print("                  %s" % outcome_text(co["by_outcome"]))
    elif c["n"]:
        print("  Carryover       none")
    pu = m["pulled_unfinished"]
    if pu["n"]:
        print("  Pulled in, open %d item(s), %gh not finished  (IDs %s)"
              % (pu["n"], pu["h"], ", ".join(str(i) for i in pu["ids"])))
        print("                  %s" % outcome_text(pu["by_outcome"]))
    if ct["measured"]:
        print("  Cycle time      %g days median, over %d of %d delivered item(s)"
              % (ct["median_days"], ct["measured"], ct["of"]))
    elif dl["n"]:
        print("  Cycle time      not measurable - no delivered item carries both "
              "an Actual Start and End")

    # A rate over rows that mostly lack an estimate is a different claim from
    # one where they all have it, and the retro should know which it has.
    # Parents are counted as items but carry no hours, so coverage is over
    # leaves: a parent is never "unestimated".
    gaps = []
    c_leaves, dl_leaves = c.get("leaves", c["n"]), dl.get("leaves", dl["n"])
    if c_leaves and c["estimated"] < c_leaves:
        gaps.append("%d of %d committed" % (c_leaves - c["estimated"], c_leaves))
    if dl_leaves and dl["estimated"] < dl_leaves:
        gaps.append("%d of %d delivered" % (dl_leaves - dl["estimated"], dl_leaves))
    if c["n"] > c_leaves or dl["n"] > dl_leaves:
        print("\n  Parents         %d committed, %d delivered: counted as items, "
              "with their children's hours"
              % (c["n"] - c_leaves, dl["n"] - dl_leaves))
    if gaps:
        print("\n  Coverage        no effort estimate on %s - the hour figures "
              "cover only the rest." % "; ".join(gaps))

    if len(parts) > 1:
        print("\n  By project")
        for part in parts:
            print("    %-22s %d delivered (%gh)  |  %d committed (%gh)  |  "
                  "%d carried"
                  % (part["scope"], part["delivered"]["n"], part["delivered"]["h"],
                     part["committed"]["n"], part["committed"]["h"],
                     part["carryover"]["n"]))
    return 0


# --------------------------------------------------------------------------- #
# The sprint calendar. The ceremonies own the convention; these two commands seed a
# project's copy of it and pull it into a register. Nothing here decides what
# a sprint is - it only arithmetic on an anchor the ceremony supplies.

def sprint_series(year, anchor, length):
    """Every sprint starting in `year`, as (id, start, end) triples.

    `anchor` is any real sprint start date, not 1 January: the cadence is
    whatever the ceremonies have actually been running, and rounding it to the
    calendar year moved the one recorded 2026 sprint by three days. A sprint
    belongs to the quarter it starts in and keeps its length at the boundary,
    so the quarters hold uneven counts and the last sprint of the year runs
    into the next one. Both are correct, not artefacts to square off.
    """
    step = timedelta(days=length)
    start = anchor
    while start - step >= date(year, 1, 1):
        start -= step
    while start < date(year, 1, 1):
        start += step
    series, counts = [], {}
    while start.year == year:
        q = (start.month - 1) // 3 + 1
        counts[q] = counts.get(q, 0) + 1
        series.append(("S%02d.Q%d.%d" % (year % 100, q, counts[q]),
                       start, start + timedelta(days=length - 1)))
        start += step
    return series


def cmd_sprints_seed(args):
    if os.path.exists(args.output) and not args.force:
        sys.exit("%s already exists. Pass --force to regenerate it - but a "
                 "stored calendar outranks a derived one the moment a ceremony "
                 "has actually moved." % args.output)
    anchor = date.fromisoformat(args.anchor)
    series = sprint_series(args.year, anchor, args.length)
    data = R.new("agile-conventions", args.scope,
                 {"sprints": [{"Sprint": sid, "Starts": a.isoformat(),
                               "Ends": b.isoformat()} for sid, a, b in series]},
                 settings={"fields": {"sprints": C.SPRINT_FIELDS},
                           "cadence": {"anchor": args.anchor,
                                       "length_days": args.length,
                                       "seeded_for": args.year}})
    R.save(args.output, data)
    counts = {}
    for sid, _a, _b in series:
        q = sid.split(".")[1]
        counts[q] = counts.get(q, 0) + 1
    print("Seeded %s with %d sprint(s): %s"
          % (args.output, len(series),
             ", ".join("%s %d" % kv for kv in sorted(counts.items()))))
    print("  %s %s -> %s (last)" % (series[-1][0], series[-1][1], series[-1][2]))
    print("\n  This is a seed. Once a ceremony moves, edit the row - the stored "
          "date is\n  the record and regenerating would discard it.")
    return 0


# --------------------------------------------------------------------------- #
# Planning readiness: read-only questions a grooming or planning session asks
# before it commits. Each reports what is absent; none of them decides.

def cmd_deliverables(args):
    """The open Key Deliverables, and which of them planning has to talk about.

    Read-only, across every register given, because deliverables span
    projects the way sprints do. Three questions, each a finding rather than
    a verdict: is the baseline already lost (or lost before --by), is anything
    scheduling the row at all, and - with --sprint - does anything under it
    sit in that sprint or the one being groomed. A deliverable nothing touches
    is a question for planning, not a surprise for the next close-out.
    """
    today = date.today().isoformat()
    by = D.resolve(args.by) if args.by else None
    if args.by and not by:
        sys.exit("--by %r is not a readable date (%s)" % (args.by, D.FORMS))
    horizon_end = by["end"] if by else today
    args.registers = with_portfolio(args, args.registers, args.sprint)
    if not args.registers:
        sys.exit("Pass the registers, or --portfolio <name>.")

    total = flagged = 0
    for path in args.registers:
        data = R.load(path)
        scope = data.get("meta", {}).get("scope", "?")
        items = R.rows(data, ITEMS)
        kids = {}
        for r in items:
            kids.setdefault(r.get("Parent"), []).append(r)

        def subtree(row):
            out, todo = [], list(kids.get(row.get("ID"), []))
            while todo:
                r = todo.pop()
                out.append(r)
                todo.extend(kids.get(r.get("ID"), []))
            return out

        open_kd = [r for r in items if str(r.get(KEY_DELIVERABLE) or "").upper() == "Y"
                   and r.get("Status") not in ("Done", "Cancelled")]
        if not open_kd:
            continue
        print("%s - %d open Key Deliverable(s)" % (scope, len(open_kd)))
        for row in open_kd:
            total += 1
            notes = []
            base = D.resolve(row.get("Baseline End"))
            if not base:
                notes.append("no baseline")
            elif base["end"] < today:
                notes.append("baseline %s already passed" % base["text"])
            elif base["end"] < horizon_end:
                notes.append("baseline %s falls before %s" % (base["text"], by["text"]))
            tree = [row] + subtree(row)
            scheduled = any(r.get("Planned End") or r.get("Horizon") or sprint_ids(r)
                            for r in tree)
            if not scheduled:
                notes.append("nothing schedules it - no Planned End, Horizon or sprint "
                             "on it or below it")
            if args.sprint:
                touched = any(committed_to(r, args.sprint) or r.get("Horizon") == "Next"
                              for r in tree)
                if not touched:
                    notes.append("nothing in it is committed to %s or staged Next"
                                 % args.sprint)
            if notes:
                flagged += 1
            print("  %s#%-4s %-44s %s" % (scope, row.get("ID"), str(row.get("Title"))[:44],
                                         "; ".join(notes) if notes else "ok"))
        print("")
    if not total:
        print("No open Key Deliverables in the register(s) given.")
        return 0
    print("%d of %d need a word at planning. Nothing was changed: commit, rebaseline "
          "with a reason, or accept - each is the session's call." % (flagged, total))
    return 0


# --------------------------------------------------------------------------- #
# The project's Execution folder. The standard layout needs no declaration; a
# project whose folders differ declares the difference in meta.execution, so
# the skill stays cross-project and the deviation is written down once, where
# the convention is read.
#   folder        the Execution folder, relative to the register's own folder
#   inputs        the folder for material received from outside
#   deliverables  the folder for what was handed over, as sent

EXECUTION_STANDARD = {"folder": "1. Execution", "inputs": "Inputs",
                      "deliverables": "Deliverables"}


def execution_layout(data, register_path=None):
    """The register's Execution layout: names, resolved path, and deviations.

    `path` is None when no folder is declared - guessing where a project keeps
    its work would be worse than asking. `deviations` lists only the names that
    differ from the standard, which is what the dashboard shows.
    """
    declared = data.get("meta", {}).get("execution") or {}
    layout = dict(EXECUTION_STANDARD)
    for key in EXECUTION_STANDARD:
        if str(declared.get(key) or "").strip():
            layout[key] = str(declared[key]).strip()
    layout["path"] = None
    if declared.get("folder") and register_path:
        base = os.path.dirname(os.path.abspath(register_path))
        layout["path"] = os.path.normpath(os.path.join(base, layout["folder"]))
    shown = dict(layout, folder=os.path.basename(os.path.normpath(layout["folder"])))
    layout["deviations"] = [(key, shown[key]) for key in EXECUTION_STANDARD
                            if shown[key] != EXECUTION_STANDARD[key]]
    return layout


def cmd_refined(args):
    """Is a candidate refined enough to commit to?

    A different question from whether a row and its tasks agree, which is
    reconciliation and belongs to the project's own tracker. This asks whether
    the row itself is ready: it states the problem (Description), what good
    looks like (Acceptance Criteria) and an effort guess, and a candidate
    missing any of them will be refined during planning instead of before it,
    which is what grooming exists to prevent.

    Deliberately not a verdict. A Task may reasonably have no spec and a small
    Story no action plan; what counts as ready is the session's call. This
    reports what is absent.
    """
    data = R.load(args.register)
    rows = {id_key(r.get("ID")): r for r in R.rows(data, ITEMS)}
    wanted = [i.strip() for i in args.ids.split(",") if i.strip()]

    # Open RAID items bearing on a candidate. The reference lives on the RAID
    # entry and points here - one direction is enough, unlike a task tracker, because
    # both registers are local and a scan costs nothing. Most entries carry no
    # reference and should: a capacity risk is not about a deliverable.
    threats = {}
    if args.raid:
        raid = R.load(args.raid)
        scope = str(data.get("meta", {}).get("scope") or "")
        for entry in R.rows(raid, "entries"):
            ref = str(entry.get("WBS Ref") or "").strip()
            if "#" not in ref:
                continue
            where, _, rid = ref.rpartition("#")
            if where.strip() != scope or str(entry.get("Status")) == "Closed":
                continue
            threats.setdefault(rid, []).append(
                "%s R.%s %s" % (entry.get("Type"), entry.get("RAID.ID"),
                                str(entry.get("Detail"))[:40]))

    specs = {}
    execution = args.execution or execution_layout(data, args.register)["path"]
    if execution and not os.path.isdir(execution):
        sys.exit("No Execution folder at %s - check meta.execution.folder or "
                 "--execution." % execution)
    if execution:
        for base, _dirs, files in os.walk(execution):
            for name in files:
                if not name.lower().endswith(".md"):
                    continue
                path = os.path.join(base, name)
                try:
                    text = open(path, encoding="utf-8", errors="ignore").read(4000)
                except IOError:
                    continue
                for found in re.findall(r"\bID\s*(\d+)", text, re.I):
                    specs.setdefault(found, set()).add(name)

    print("Refinement of %d candidate(s) in %s\n"
          % (len(wanted), data.get("meta", {}).get("scope", "?")))
    missing_any = 0
    for rid in wanted:
        row = rows.get(rid)
        if row is None:
            print("  ID %-4s [%-13s] %-38s | %s"
                  % (rid, "-", "-", "no such row in this register"))
            missing_any += 1
            continue
        gaps = []
        # The ready rule's first half: the problem the row addresses. A
        # description too short to say one has not stated it.
        description = str(row.get("Description") or "").strip()
        if not description:
            gaps.append("no description (no problem stated)")
        elif len(description) < THIN_DESCRIPTION:
            gaps.append("description too thin to state a problem")
        if not str(row.get(ACCEPTANCE) or "").strip():
            gaps.append("no acceptance criteria")
        below = subtree_ids(data, rid)
        if below:
            # A parent takes its hours from its children in the
            # sprint, so it needs no estimate of its own - it needs the work
            # that finishes it among the candidates.
            open_below = {i for i in below if rows[i].get("Status") not in CLOSED}
            if not open_below:
                gaps.append("no open work under it (close it, or add what finishes it)")
            elif not open_below & set(wanted):
                gaps.append("none of its open work is a candidate (name what finishes it)")
        elif not row.get(ESTIMATE):
            gaps.append("no estimate")
        if row.get("Parent") in (None, ""):
            gaps.append("no parent")
        if not str(row.get("Type") or "").strip():
            gaps.append("no Type")
        if not str(row.get("Action Plan") or "").strip():
            gaps.append("no action plan")
        if execution and rid not in specs:
            gaps.append("no spec naming it")
        for threat in threats.get(rid, []):
            gaps.append("open " + threat)
        state = ", ".join(gaps) if gaps else "ready"
        if gaps:
            missing_any += 1
        print("  ID %-4s [%-13s] %-38s | %s"
              % (rid, str(row.get("Status"))[:13], str(row.get("Title"))[:38], state))

    print("")
    if not missing_any:
        print("  Every candidate carries what planning needs.")
    else:
        print("  %d of %d have a gap. A gap is a flag, not a veto - if an item is\n"
              "  to be prioritised it is to be prioritised, and the close-out records\n"
              "  what it was committed without." % (missing_any, len(wanted)))
    print("  Whether rows and their tasks agree is reconciliation, which depends on\n"
          "  the project's tracker and is deliberately not part of this tool.")
    return 0


def cmd_sprints_import(args):
    data = R.load(args.register)
    src = R.load(args.source)
    kind = src.get("meta", {}).get("kind")
    if kind != "agile-conventions":
        sys.exit("%s is a %r, not an agile-conventions file. The calendar comes "
                 "from the project's agile conventions file."
                 % (args.source, kind))

    current = {s.get("Sprint"): s for s in data.get(SPRINTS) or []}
    incoming = {s.get("Sprint"): s for s in src.get("sprints") or []}
    added = [k for k in incoming if k not in current]
    removed = [k for k in current if k not in incoming]
    changed = [k for k in incoming if k in current and incoming[k] != current[k]]

    in_use = {sid for row in R.rows(data, ITEMS) for sid in sprint_ids(row)}
    orphaned = sorted(s for s in removed if s in in_use)

    for k in sorted(added):
        print("  +   %s  %s -> %s" % (k, incoming[k].get("Starts"), incoming[k].get("Ends")))
    for k in sorted(changed):
        print("  ~   %s  %s -> %s  (was %s -> %s)"
              % (k, incoming[k].get("Starts"), incoming[k].get("Ends"),
                 current[k].get("Starts"), current[k].get("Ends")))
    for k in sorted(removed):
        print("  -   %s%s" % (k, "   IN USE" if k in in_use else ""))
    if not (added or changed or removed):
        print("  calendar already matches - nothing to do.")
        return 0
    print("\n  %d added, %d changed, %d removed" % (len(added), len(changed), len(removed)))

    if orphaned and not args.force:
        sys.exit("\n  Refusing: %s %s referenced by items and would be dropped.\n"
                 "  Fix the conventions file, or pass --force to leave those "
                 "references dangling." % (", ".join(orphaned),
                                           "is" if len(orphaned) == 1 else "are"))
    if args.dry_run:
        print("\n  dry run - nothing written.")
        return 0
    data[SPRINTS] = [dict(incoming[k]) for k in sorted(incoming)]
    data.setdefault("meta", {}).setdefault("settings", {}) \
        .setdefault("fields", {})[SPRINTS] = \
        src.get("meta", {}).get("settings", {}).get("fields", {}).get("sprints")
    return finish(args, data, "  imported from %s" % args.source)


def conventions_files(root):
    """Every agile-conventions file under a root."""
    found = []
    for here, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for name in sorted(files):
            if name.endswith(".json"):
                path = os.path.join(here, name)
                try:
                    with open(path, encoding="utf-8") as fh:
                        if json.load(fh).get("meta", {}).get("kind") == "agile-conventions":
                            found.append(path)
                except (IOError, ValueError):
                    pass
    return found


def nearest(path, candidates):
    """The candidate sharing the longest folder path with `path`; None on a tie
    that would make the choice a guess."""
    here = os.path.normcase(os.path.dirname(os.path.abspath(path)))
    scored = []
    for c in candidates:
        there = os.path.normcase(os.path.dirname(os.path.abspath(c)))
        try:
            common = os.path.commonpath([here, there])
        except ValueError:
            continue
        scored.append((len(common), c))
    if not scored:
        return None
    scored.sort(reverse=True)
    if len(scored) > 1 and scored[0][0] == scored[1][0]:
        return None
    return scored[0][1]


def extend_conventions(path, year):
    """The conventions file with `year`'s sprints added from its own cadence:
    (data, [added sprint rows]), or a refusal. Sprints already there are never
    changed; a year that would leave a gap after the calendar's end is refused."""
    data = R.load(path)
    rows = data.get("sprints") or []
    if not rows:
        sys.exit("%s holds no sprints to continue from: seed it first (wbs.py sprints seed)." % path)
    last = max(rows, key=lambda r: r.get("Starts") or "")
    cadence = data.get("meta", {}).get("settings", {}).get("cadence", {})
    length = int(cadence.get("length_days") or 14)
    have = {r.get("Sprint") for r in rows}
    series = [x for x in sprint_series(year, date.fromisoformat(last["Starts"]), length) if x[0] not in have]
    if series and series[0][1] > date.fromisoformat(last["Ends"]) + timedelta(days=1):
        sys.exit("%s ends on %s: extending to %d would leave a gap. Extend %d first."
                 % (path, last["Ends"], year, int(last["Ends"][:4]) + (0 if last["Ends"][:4] != last["Starts"][:4] else 1)))
    added = [{"Sprint": sid, "Starts": a.isoformat(), "Ends": b.isoformat()} for sid, a, b in series]
    data["sprints"] = rows + added
    seeded = cadence.get("seeded_for")
    seeded = seeded if isinstance(seeded, list) else ([seeded] if seeded else [])
    if added and year not in seeded:
        data.setdefault("meta", {}).setdefault("settings", {}).setdefault("cadence", {})["seeded_for"] = sorted(seeded + [year])
    return data, added


def cmd_sprints_extend(args):
    """Add a year's sprints to every conventions file under a root, and import
    them into every register there that runs in sprints: each from the
    conventions file nearest it. Adds only; a sprint already in a calendar is
    never changed, and a register with no calendar is not run agile and is left
    alone. With --portfolio: every register the portfolio plans, each from its
    project's own conventions file, else the portfolio's."""
    if getattr(args, "portfolio", None):
        return extend_portfolio(args)
    root = args.root or os.getcwd()
    convs = conventions_files(root)
    if not convs:
        sys.exit("No agile-conventions file under %s: seed one first (wbs.py sprints seed)." % root)
    plan = {c: [] for c in convs}
    for reg in wbs_registers(root):
        if not (R.load(reg).get(SPRINTS) or []):
            continue
        source = nearest(reg, convs)
        if not source:
            print("  %s: two conventions files are equally near - import it by hand." % os.path.relpath(reg, root))
            continue
        plan[source].append(reg)
    written = 0
    for source in convs:
        conv, added = extend_conventions(source, args.year)
        name = os.path.relpath(source, root)
        if added:
            print("%s: + %d sprint(s), %s -> %s" % (name, len(added), added[0]["Sprint"], added[-1]["Sprint"]))
        else:
            print("%s: holds %d already" % (name, args.year))
        if added and not args.dry_run:
            R.save(source, conv)
        incoming = {r["Sprint"]: r for r in conv["sprints"]}
        for reg in plan[source]:
            label = os.path.relpath(reg, root)
            if written_elsewhere(reg):
                print("  %s: written by its own tools - not written here" % label)
                continue
            data = R.load(reg)
            have = {r.get("Sprint") for r in data.get(SPRINTS) or []}
            new = [incoming[k] for k in sorted(incoming, key=lambda k: incoming[k]["Starts"]) if k not in have]
            if not new:
                print("  %s: calendar already holds them" % label)
                continue
            print("  %s: + %d sprint(s)" % (label, len(new)))
            if args.dry_run:
                continue
            data[SPRINTS] = sorted((data.get(SPRINTS) or []) + [dict(r) for r in new],
                                   key=lambda r: r.get("Starts") or "")
            R.save(reg, data)
            written += 1
            for vname, _reason in R.stale_views(reg):
                print("    note: %s is now stale - rerun refresh_wbs.py" % vname)
    print("\n  dry run - nothing written." if args.dry_run else "\n  %d register(s) extended." % written)
    return 0


def extend_portfolio(args):
    PF = portfolio_module()
    _data, prj_path = PF.load(args.project_register)
    pf, members = PF.for_command(args.portfolio, None, args.project_register)
    shared = PF.rel_path(prj_path, pf.get("Conventions"))
    plan = {}                                   # conventions path -> [registers]
    for m in members:
        regs = PF.wbs_paths([m])
        if not regs:
            continue
        own = conventions_files(m["prjmgm"]) if m.get("prjmgm") else []
        source = own[0] if own else shared
        if not source or not os.path.isfile(source):
            print("  %s: no conventions file of its own and none on the portfolio - skipped." % m.get("name"))
            continue
        plan.setdefault(os.path.normpath(source), []).extend(regs)
    written = 0
    for source in sorted(plan):
        conv, added = extend_conventions(source, args.year)
        if added:
            print("%s: + %d sprint(s), %s -> %s" % (source, len(added), added[0]["Sprint"], added[-1]["Sprint"]))
        else:
            print("%s: holds %d already" % (source, args.year))
        if added and not args.dry_run:
            R.save(source, conv)
        incoming = {r["Sprint"]: r for r in conv["sprints"]}
        for reg in plan[source]:
            if written_elsewhere(reg):
                print("  %s: written by its own tools - not written here" % reg)
                continue
            data = R.load(reg)
            have = {r.get("Sprint") for r in data.get(SPRINTS) or []}
            new = [incoming[k] for k in sorted(incoming, key=lambda k: incoming[k]["Starts"]) if k not in have]
            if not new:
                print("  %s: calendar already holds them" % reg)
                continue
            print("  %s: + %d sprint(s)" % (reg, len(new)))
            if args.dry_run:
                continue
            data[SPRINTS] = sorted((data.get(SPRINTS) or []) + [dict(r) for r in new],
                                   key=lambda r: r.get("Starts") or "")
            R.save(reg, data)
            written += 1
            for vname, _reason in R.stale_views(reg):
                print("    note: %s is now stale - rerun refresh_wbs.py" % vname)
    print("\n  dry run - nothing written." if args.dry_run else "\n  %d register(s) extended." % written)
    return 0


# --------------------------------------------------------------------------- #
# The daily check: rows pulled into the sprint that its record does not name
# yet. Every WBS register under a root, found by meta.kind, so one created
# mid-sprint is included.

SKIP_DIRS = ("PreviousV", "Reports", "AuxMat", ".git", "__pycache__", "node_modules")
IDS = re.compile(r"^\s*#?\s*((?:\d+\s*(?:,|and|&|-|–)?\s*)*)(.*)$")
PAREN_IDS = re.compile(r"\(\s*(\d+(?:\s*(?:,|and|&)\s*\d+)*)\s*\)")


def wbs_registers(root):
    found = []
    for here, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for name in sorted(files):
            if not name.endswith(".json"):
                continue
            path = os.path.join(here, name)
            try:
                if json.load(open(path, encoding="utf-8")).get("meta", {}).get("kind") == "wbs-register":
                    found.append(path)
            except (IOError, ValueError):
                pass
    return found


def find_record(root, sprint):
    """The sprint's record under root: `<sprint>.md` whose first line starts
    `# Sprint `, as the sprint ceremonies find their records. None if absent."""
    for here, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        if sprint + ".md" in files:
            path = os.path.join(here, sprint + ".md")
            with open(path, encoding="utf-8") as fh:
                if fh.readline().startswith("# Sprint "):
                    return path
    return None


def record_refs(path, scopes):
    """{(scope, id)} for every row the record's Committed items names. An item
    names a row as `<scope> <ID> <title>`, or `<scope> 3, 4 <title>` for
    several, or with the IDs in brackets after the title."""
    if not path or not os.path.exists(path):
        return None
    scopes = sorted(scopes, key=len, reverse=True)
    out, inside = set(), False
    for line in open(path, encoding="utf-8").read().split("\n"):
        if line.startswith("#"):
            inside = line.strip().lstrip("#").strip().lower() == "committed items"
            continue
        if not inside or not line.startswith("|"):
            continue
        item = line.strip().strip("|").split("|")[0].strip().replace("**", "")
        if item.startswith("~~"):
            continue
        code = next((sc for sc in scopes if sc and item.lower().startswith(sc.lower())), None)
        if code is None:
            continue
        m = IDS.match(item[len(code):])
        ids = m.group(1) or ""
        if not ids.strip():
            paren = PAREN_IDS.search(m.group(2) or "")
            ids = paren.group(1) if paren else ""
        for a, b in re.findall(r"(\d+)(?:\s*[-–]\s*(\d+))?", ids):
            lo, hi = int(a), int(b) if b else int(a)
            for n in (range(lo, hi + 1) if 0 <= hi - lo <= 50 else (lo, hi)):
                out.add((code, n))
    return out


def pullin_sets(args, root):
    """[(regs, record path or None, sprint)]: one per portfolio in the Project
    Register, its planned-here members' registers and its record; with no
    portfolios, every register under the root and the record found there."""
    sets = []
    PF = None
    if getattr(args, "portfolio", None) or args.project_register:
        PF = portfolio_module()
    elif sibling("project-portfolio-manager"):
        PF = portfolio_module()
    reg_path = args.project_register or (PF.default_register(root) if PF else None)
    if PF and reg_path and os.path.isfile(reg_path):
        data, path = PF.load(reg_path)
        names = [args.portfolio] if getattr(args, "portfolio", None) else [
            pf.get("Name") for pf in data.get(PF.COLLECTION) or []]
        for name in names:
            pf = PF.find(data, name)
            sprint = args.sprint or PF.current_sprint(pf, path)
            members = PF.members_of(data, path, pf, sprint, (PF.PLANNED,))
            for line in PF.reach_lines(pf, members, sprint):
                print(line)
            records = args.records or PF.rel_path(path, pf.get("Records"))
            sets.append(([(p, R.load(p)) for p in PF.wbs_paths(members)],
                         os.path.join(records, sprint + ".md") if records and sprint else None, sprint))
    elif getattr(args, "portfolio", None):
        sys.exit("No Project Register found: pass --project-register, set AKOS_PROJECT_REGISTER, "
                 "or run from a folder at or below the portfolio's.")
    if not sets:
        regs = [(p, R.load(p)) for p in wbs_registers(root)]
        if not regs:
            print("No WBS register under %s." % root)
            return []
        sprint = args.sprint or next((current_sprint(d) for _p, d in regs if current_sprint(d)), None)
        record = (os.path.join(args.records, sprint + ".md") if args.records and sprint
                  else find_record(root, sprint) if sprint else None)
        sets.append((regs, record, sprint))
    return sets


def cmd_pullins(args):
    root = os.path.abspath(args.root or os.getcwd())
    worst = 0
    for regs, record, sprint in pullin_sets(args, root):
        worst = max(worst, pullins_in(regs, record, sprint))
    return worst


def pullins_in(regs, record, sprint):
    if not sprint:
        print("No sprint runs today in any register's calendar: nothing to check.")
        today = date.today().isoformat()
        ended = [d for _p, d in regs if calendar_end(d)]
        if ended and all(calendar_end(d)[1] and calendar_end(d)[1] < today for d in ended):
            print(calendar_end_hint(max(ended, key=lambda d: calendar_end(d)[1])))
        return 0
    named = record_refs(record, [scope_code(d) for _p, d in regs])
    missing = []
    for path, data in regs:
        code = scope_code(data)
        for row in R.rows(data, ITEMS):
            if row.get(SPRINT_ADDED) != sprint or row.get("Status") == "Cancelled":
                continue
            cur, seen, hit = row, set(), False
            while cur is not None and id_key(cur.get("ID")) not in seen:
                if named and (code, int(cur["ID"])) in named:
                    hit = True
                    break
                seen.add(id_key(cur.get("ID")))
                cur = find(data, cur.get("Parent")) if cur.get("Parent") is not None else None
            if not hit:
                effect = re.search(r"effect:\s*([^.\n]+)", row.get("Comments") or "")
                missing.append(record_line(path, data, row, effect.group(1).strip() if effect else "?"))
    if named is None:
        print("%s has no sprint record yet: %d pulled-in row(s) to add once it exists." % (sprint, len(missing)))
    if not missing:
        print("No pull-in into %s is missing from its record." % sprint)
        return 0
    print("%d row(s) pulled into %s that the record does not name. Add to Committed items:" % (len(missing), sprint))
    for line in missing:
        print("  " + line)
    return 0


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    subs = p.add_subparsers(dest="command")

    def fields(sub):
        sub.add_argument("--parent", help="parent item's stable ID")
        sub.add_argument("--code")
        sub.add_argument("--type")
        sub.add_argument("--class", dest="klass")
        sub.add_argument("--nature")
        sub.add_argument("--delivers")
        sub.add_argument("--status")
        sub.add_argument("--priority")
        sub.add_argument("--owner")
        sub.add_argument("--key-deliverable", choices=["Y", "N"])
        sub.add_argument("--horizon", help="Next / Future, or '' to clear")
        sub.add_argument("--category", help="one of the register's categories (wbs.py categories), "
                                            "or '' to clear; its rows below inherit it")
        sub.add_argument("--role", help="one of the register's roles (wbs.py roles): who would "
                                        "traditionally do this work; '' to clear; its rows below inherit it")
        for dest, field in SPRINT_ARGS:
            sub.add_argument("--" + dest.replace("_", "-"), dest=dest,
                             metavar="SPRINT",
                             help="%s - a sprint ID from the register's "
                                  "calendar, or '' to clear" % field)
        sub.add_argument("--sprint-carried", dest="sprint_carried", metavar="SPRINT",
                         help="add a sprint this row is committed to again, after "
                              "Sprint Planned (spillover or the next slice), or '' "
                              "to clear the list")
        for dest, field in DATE_ARGS:
            sub.add_argument("--" + dest.replace("_", "-"), dest=dest,
                             metavar="DATE", help="%s (%s)" % (field, D.FORMS))
        sub.add_argument("--reason", help="why a planned date moved; required "
                                          "when one does")
        sub.add_argument("--closure", metavar="NOTE",
                         help="what happened and where each AC stands; "
                              "required when a row moves to Done or Cancelled")
        sub.add_argument("--pulled-in", metavar="EFFECT",
                         help="starting or closing a row the running sprint never committed "
                              "to: it is pulled in, with its effect ('displaces nothing', "
                              "'delays <item>'). Sets Sprint Added and prints the record line")
        sub.add_argument("--outside-sprint", metavar="REASON",
                         help="...or it is work outside the sprint, with why. Noted, nothing marked")
        sub.add_argument("--reopen-parent", metavar="WHY",
                         help="placing an open row under a closed parent: the parent did not "
                              "deliver its outcome, so it and every closed row above it reopen")
        sub.add_argument("--in-sprint", action="store_true",
                         help="a row with no sprint under a parent committed to the running "
                              "sprint is part of that commitment: sets Sprint Planned")
        sub.add_argument("--later", action="store_true",
                         help="...or it is not in this sprint: no sprint is set")
        sub.add_argument("--milestone", metavar="M",
                         help="the milestone this row reaches (M1...), or '' to clear")
        release_flags(sub)
        sub.add_argument("--dry-run", action="store_true")

    def release_flags(sub, reason=False):
        sub.add_argument("--release", metavar="R",
                         help="the release this is in (R1...); moving from another needs --reason; "
                              "'' clears, with --reason")
        sub.add_argument("--release-out", dest="release_out", metavar="R",
                         help="decided out of this release, with --reason (Deferred, or Moved "
                              "with --release); '' clears every out, with --reason")
        if reason:
            sub.add_argument("--reason", help="why: required for an out, a move, or a clear")

    s = subs.add_parser("add", help="add an item, claiming the next ID")
    s.add_argument("register")
    s.add_argument("title")
    s.add_argument("--description")
    fields(s)
    s.set_defaults(func=cmd_add)

    s = subs.add_parser("set", help="change fields on an item")
    s.add_argument("register")
    s.add_argument("--id", required=True)
    s.add_argument("--title")
    fields(s)
    s.add_argument("--reopen", metavar="WHY",
                   help="moving a Done or Cancelled row back to an open status: why. "
                        "Clears its Actual End and Sprint Ended")
    s.set_defaults(func=cmd_set)

    s = subs.add_parser("note", help="add a dated entry to Comments, newest on "
                                     "top (below any closure note)")
    s.add_argument("register")
    s.add_argument("--id", required=True)
    s.add_argument("text")
    s.add_argument("--title", help="a few words the dashboard shows as the "
                                   "entry's heading; one line, no colon")
    s.add_argument("--dry-run", action="store_true")
    s.set_defaults(func=cmd_note)

    s = subs.add_parser("split", help="close the part of a row delivered in a "
                                      "sprint and keep the rest open")
    s.add_argument("register")
    s.add_argument("--id", required=True)
    s.add_argument("--delivered", type=float, required=True,
                   help="hours delivered in the sprint")
    s.add_argument("--rest-effort", type=float,
                   help="hours left (default: the estimate less --delivered)")
    s.add_argument("--sprint", metavar="SPRINT",
                   help="the sprint the delivered part closes in (default: the "
                        "row's latest)")
    s.add_argument("--done-title")
    s.add_argument("--rest-title")
    s.add_argument("--closure", required=True, metavar="NOTE",
                   help="the delivered part's closure note: what happened, AC")
    s.add_argument("--actual-end", metavar="DATE",
                   help="when the delivered part finished (default: today)")
    s.add_argument("--dry-run", action="store_true")
    s.set_defaults(func=cmd_split)

    s = subs.add_parser("closeout", help="at the close-out: where a row the sprint held, "
                                         "and did not finish, goes next")
    s.add_argument("register")
    s.add_argument("--id", required=True)
    s.add_argument("--sprint", required=True, metavar="SPRINT",
                   help="the sprint being closed out")
    s.add_argument("--outcome", required=True, choices=OUTCOMES,
                   help="carry: the next sprint. land: a later one, --target. "
                        "park: back to the backlog. drop: Cancelled, --closure")
    s.add_argument("--target", metavar="SPRINT",
                   help="land only: the sprint whose planning looks at it again")
    s.add_argument("--reason", help="why it did not finish (carry, land, park)")
    s.add_argument("--closure", metavar="NOTE",
                   help="drop only: why it was dropped and where anything it held went")
    s.add_argument("--dry-run", action="store_true")
    s.set_defaults(func=cmd_closeout)

    s = subs.add_parser("closeouts", help="a sprint's unfinished rows and their outcomes, "
                                          "or the rows sent to a sprint")
    s.add_argument("registers", nargs="*",
                   help="default: every WBS register in the workspace")
    s.add_argument("--sprint", metavar="ID", help="the close-out's view: what it decided")
    s.add_argument("--target", metavar="ID", help="planning's view: what to look at again")
    s.add_argument("--root", help="the folder whose WBS registers are read (default: the current one)")
    s.add_argument("--json", action="store_true")
    portfolio_flags(s)
    s.set_defaults(func=cmd_closeouts)

    mp = subs.add_parser("milestone", help="add, change, rebaseline, note or drop a milestone")
    mps = mp.add_subparsers(dest="milestone_command")
    s = mps.add_parser("add", help="a named, dated event rows reach")
    s.add_argument("register")
    s.add_argument("title")
    s.add_argument("--stage", help="one of the register's stages (wbs.py stages)")
    s.add_argument("--baseline", metavar="DATE", help="the committed date (%s)" % D.FORMS)
    s.add_argument("--description")
    s.add_argument("--dry-run", action="store_true")
    s.set_defaults(func=cmd_milestone)
    s = mps.add_parser("set", help="change a milestone's title, stage, description, or first baseline")
    s.add_argument("register")
    s.add_argument("--id", required=True)
    s.add_argument("--title")
    s.add_argument("--stage", help="'' clears")
    s.add_argument("--baseline", metavar="DATE", help="the first baseline only; later moves are rebaseline")
    s.add_argument("--description")
    release_flags(s, reason=True)
    s.add_argument("--dry-run", action="store_true")
    s.set_defaults(func=cmd_milestone)
    s = mps.add_parser("rebaseline", help="move a milestone's baseline, recording why")
    s.add_argument("register")
    s.add_argument("--id", required=True)
    s.add_argument("--baseline", required=True, metavar="DATE")
    s.add_argument("--reason", required=True)
    s.add_argument("--dry-run", action="store_true")
    s.set_defaults(func=cmd_milestone)
    s = mps.add_parser("note", help="a dated note: how a milestone was shown to be reached")
    s.add_argument("register")
    s.add_argument("--id", required=True)
    s.add_argument("text")
    s.add_argument("--title")
    s.add_argument("--dry-run", action="store_true")
    s.set_defaults(func=cmd_milestone)
    s = mps.add_parser("drop", help="abandon a milestone, with why")
    s.add_argument("register")
    s.add_argument("--id", required=True)
    s.add_argument("--closure", required=True, metavar="NOTE")
    s.add_argument("--dry-run", action="store_true")
    s.set_defaults(func=cmd_milestone)

    s = subs.add_parser("milestones", help="each milestone with its stage, baseline and derived state")
    s.add_argument("register")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_milestones)

    rp = subs.add_parser("release", help="add, change, rebaseline, note, ship or drop a release")
    rps = rp.add_subparsers(dest="release_command")
    s = rps.add_parser("add", help="a release: a scope commitment rows and milestones go into")
    s.add_argument("register")
    s.add_argument("title")
    s.add_argument("--baseline", metavar="DATE", help="the target date (%s)" % D.FORMS)
    s.add_argument("--description")
    s.add_argument("--dry-run", action="store_true")
    s.set_defaults(func=cmd_release)
    s = rps.add_parser("set", help="change a release's title, description, or first baseline")
    s.add_argument("register")
    s.add_argument("--id", required=True)
    s.add_argument("--title")
    s.add_argument("--baseline", metavar="DATE", help="the first baseline only; later moves are rebaseline")
    s.add_argument("--description")
    s.add_argument("--dry-run", action="store_true")
    s.set_defaults(func=cmd_release)
    s = rps.add_parser("rebaseline", help="move a release's baseline, recording why")
    s.add_argument("register")
    s.add_argument("--id", required=True)
    s.add_argument("--baseline", required=True, metavar="DATE")
    s.add_argument("--reason", required=True)
    s.add_argument("--dry-run", action="store_true")
    s.set_defaults(func=cmd_release)
    s = rps.add_parser("note", help="a dated note on a release")
    s.add_argument("register")
    s.add_argument("--id", required=True)
    s.add_argument("text")
    s.add_argument("--title")
    s.add_argument("--dry-run", action="store_true")
    s.set_defaults(func=cmd_release)
    s = rps.add_parser("ship", help="mark a release shipped; refused while open rows are still in it")
    s.add_argument("register")
    s.add_argument("--id", required=True)
    s.add_argument("--on", metavar="DATE", help="when it shipped (default: today)")
    s.add_argument("--dry-run", action="store_true")
    s.set_defaults(func=cmd_release)
    s = rps.add_parser("drop", help="abandon a release, with why")
    s.add_argument("register")
    s.add_argument("--id", required=True)
    s.add_argument("--closure", required=True, metavar="NOTE")
    s.add_argument("--dry-run", action="store_true")
    s.set_defaults(func=cmd_release)

    s = subs.add_parser("releases", help="each release with its baseline, plan, state and scope counts")
    s.add_argument("register")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_releases)

    s = subs.add_parser("scope", help="a release's scope: each row in, moved, deferred or undecided")
    s.add_argument("register")
    s.add_argument("--release", required=True, metavar="R")
    s.add_argument("--state", choices=SCOPE_STATES)
    s.add_argument("--all", action="store_true",
                   help="every row, not only Features and Deliverables without Features")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_scope)

    s = subs.add_parser("stages", help="the register's stages, in order; with names, set them")
    s.add_argument("register")
    s.add_argument("names", nargs="*")
    s.add_argument("--dry-run", action="store_true")
    s.set_defaults(func=cmd_stages)

    s = subs.add_parser("categories", help="the register's categories, in order; with names, set them")
    s.add_argument("register")
    s.add_argument("names", nargs="*")
    s.add_argument("--dry-run", action="store_true")
    s.set_defaults(func=cmd_categories)

    s = subs.add_parser("roles", help="the register's roles, in order; with names, set them; "
                                      "--template seeds an empty list by project type")
    s.add_argument("register")
    s.add_argument("names", nargs="*")
    s.add_argument("--template", help="software, renovation, content, consulting or generic")
    s.add_argument("--untagged", action="store_true", help="the open Features and Deliverables with no role, Musts first")
    s.add_argument("--dry-run", action="store_true")
    s.set_defaults(func=cmd_roles)

    s = subs.add_parser("team", help="the register's core team and each one's default capacity per sprint")
    s.add_argument("action", choices=["list", "add", "set"])
    s.add_argument("register")
    s.add_argument("name", nargs="?")
    s.add_argument("--capacity", type=float, help="default hours per sprint, without AI; 0 clears it")
    s.add_argument("--left", metavar="DATE", help="the date they left the team; '' to make them active again")
    s.add_argument("--dry-run", action="store_true")
    s.set_defaults(func=cmd_team)

    s = subs.add_parser("journey", help="a row's children by the stages or milestones beneath it")
    s.add_argument("register")
    s.add_argument("--id", required=True)
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_journey)

    s = subs.add_parser("check", help="validate IDs, parents and vocabularies")
    s.add_argument("register", nargs="?", help="the register (or --portfolio)")
    portfolio_flags(s)
    s.set_defaults(func=cmd_check)

    s = subs.add_parser("migrate", help="bring a register onto the current schema")
    s.add_argument("register")
    s.add_argument("--apply", action="store_true",
                   help="write the changes (default is a dry run)")
    s.set_defaults(func=cmd_migrate)

    s = subs.add_parser("rebaseline", help="move a baseline, recording why")
    s.add_argument("register")
    s.add_argument("--id", required=True)
    s.add_argument("--reason", required=True,
                   help="why the commitment moved; this is the record")
    for _dest, _field in [(d, f) for d, f in DATE_ARGS if f in C.BASELINE_FIELDS]:
        s.add_argument("--" + _dest.replace("_", "-"), dest=_dest, metavar="DATE")
    s.add_argument("--dry-run", action="store_true")
    s.set_defaults(func=cmd_rebaseline)

    s = subs.add_parser("metrics", help="what one sprint delivered against what it took on")
    s.add_argument("register", nargs="*",
                   help="one or more; a cross-project sprint takes all of them (or --portfolio)")
    s.add_argument("--sprint", required=True, metavar="ID", help='e.g. "S26.Q3.5"')
    s.add_argument("--json", action="store_true",
                   help="emit the same figures as a structure, for a caller to consume")
    portfolio_flags(s)
    s.set_defaults(func=cmd_metrics)

    s = subs.add_parser("people", help="per person: delivered hours by role, roles played, capacity "
                                       "and leverage for a sprint; or the open work by role")
    s.add_argument("register", nargs="*", help="one or more; capacity is counted once across them (or --portfolio)")
    s.add_argument("--sprint", metavar="ID")
    s.add_argument("--backlog", action="store_true", help="the open work's hours by role instead")
    s.add_argument("--capacity", action="append", metavar="NAME=HOURS",
                   help="the sprint's capacity from its record; repeatable or comma-separated")
    s.add_argument("--json", action="store_true")
    portfolio_flags(s)
    s.set_defaults(func=cmd_people)

    s = subs.add_parser("pullins", help="rows pulled into the running sprint that its record does not name yet")
    s.add_argument("--sprint", help="default: the sprint running today")
    s.add_argument("--root", help="the folder whose WBS registers and sprint record are read (default: the current one)")
    s.add_argument("--records", help="the sprint records folder (default: each portfolio's, else the "
                                     "record found under --root)")
    portfolio_flags(s)
    s.set_defaults(func=cmd_pullins)

    s = subs.add_parser("refined",
                        help="whether candidates carry what planning needs")
    s.add_argument("register")
    s.add_argument("--ids", required=True, metavar="N,N,N",
                   help="the candidates, as the grooming draft names them")
    s.add_argument("--execution", metavar="DIR",
                   help="also check whether a spec in this folder names each one "
                        "(default: the register's meta.execution.folder)")
    s.add_argument("--raid", metavar="REGISTER",
                   help="also name open RAID items whose WBS Ref points at each one")
    s.set_defaults(func=cmd_refined)

    s = subs.add_parser("deliverables",
                        help="open Key Deliverables: lost baselines, unscheduled, uncovered")
    s.add_argument("registers", nargs="*", help="one or more (or --portfolio)")
    s.add_argument("--by", metavar="DATE",
                   help="also flag baselines falling before this date - usually the "
                        "end of the sprint being planned (%s)" % D.FORMS)
    s.add_argument("--sprint", metavar="ID",
                   help="flag deliverables with nothing committed to this sprint "
                        "or staged Next")
    portfolio_flags(s)
    s.set_defaults(func=cmd_deliverables)

    sp = subs.add_parser("sprints", help="seed or import the sprint calendar")
    sps = sp.add_subparsers(dest="sprints_command")

    s = sps.add_parser("seed", help="generate a default series into a "
                                    "conventions file")
    s.add_argument("output", help="the project's agile conventions file")
    s.add_argument("--scope", required=True, help='e.g. "Project name"')
    s.add_argument("--year", type=int, required=True)
    s.add_argument("--anchor", required=True, metavar="YYYY-MM-DD",
                   help="a real sprint start date, from the ceremony record")
    s.add_argument("--length", type=int, default=14, metavar="DAYS")
    s.add_argument("--force", action="store_true")
    s.set_defaults(func=cmd_sprints_seed)

    s = sps.add_parser("import", help="read a conventions file into the register")
    s.add_argument("register")
    s.add_argument("--from", dest="source", required=True)
    s.add_argument("--force", action="store_true",
                   help="drop sprints even when items still reference them")
    s.add_argument("--dry-run", action="store_true")
    s.set_defaults(func=cmd_sprints_import)

    s = sps.add_parser("extend", help="add a year's sprints to every conventions file "
                                      "and register under a folder")
    s.add_argument("--year", type=int, required=True)
    s.add_argument("--root", help="the folder whose conventions files and registers are "
                                  "extended (default: the current one)")
    s.add_argument("--dry-run", action="store_true")
    portfolio_flags(s)
    s.set_defaults(func=cmd_sprints_extend)

    args = p.parse_args()
    if not getattr(args, "func", None):
        p.print_help()
        return 2
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
