# -*- coding: utf-8 -*-
"""Project Register schema.

The register is JSON - see `registry.py` for the envelope. Four collections:

    projects    one row per project ever numbered, open or closed
    reviews     one row per review of a project (quick or full)
    change_log  one row per write, with the reason it was made
    portfolios  one row per portfolio: a selection over the projects, each
                member with its mark (planned here, plans itself, watched);
                its fields and rules are `portfolio.py`'s

A project's `Folder` is its location: relative to `map_root` (the register's
own folder unless set), or absolute for
a project kept elsewhere, with who controls it (`Controller`), whether its own
tools are run from it (`Trusted`) and where they are (`Tools`). A project
whose team took it into a register of its own is `Handed over`, its `Home`
the reference there; its row stays, and so does its number.

Its area (`Primary Area`, `Other Areas`) is free text: the part of the work
it belongs to. `Task Project` names its project in the task tool the TD names.

What a project *has* - its folder, a WBS, a RAID, an Action Tracker, a Project
Brief - is not stored here. It is read from disk each
time (`derive.py`), because a stored flag goes wrong the day a folder moves.
"""
import datetime as dt

import portfolio as PF

KIND = "project-register"

PROJECTS = "projects"
REVIEWS = "reviews"
CHANGES = "change_log"
PORTFOLIOS = PF.COLLECTION

FIELDS = {
    PROJECTS: ["ID", "Name", "Status", "Primary Area", "Other Areas", "Outcome",
               "Serves", "Urgency", "Importance", "Task Project", "Folder",
               "Controller", "Trusted", "Tools", "Home", "Home Since",
               "Raised", "Last Reviewed", "Next Review", "Planned End",
               "Current Planned End", "Closed", "Closure", "Description",
               "Notes"],
    REVIEWS: ["ID", "Project", "Date", "Type", "Status", "Urgency",
              "Importance", "Note"],
    CHANGES: ["ID", "Changed On", "Project", "Change", "Reason"],
    PORTFOLIOS: PF.FIELDS,
}

VOCABULARIES = {
    "status": ["Active", "On Hold", "Someday Maybe", "Finished", "Dropped", "Handed over"],
    "review_type": ["quick", "full"],
    "mark": PF.MARKS,
    "goal_levels": PF.GOAL_LEVELS,
}

OPEN = ("Active", "On Hold")          # projects the reviews look at
CLOSED = ("Finished", "Dropped")      # a closure note and a Closed date

DATE_FIELDS = ("Raised", "Last Reviewed", "Next Review", "Planned End",
               "Current Planned End", "Closed", "Home Since")
HANDED_OVER = "Handed over"           # managed in another register now: Home says where
SCORE_FIELDS = ("Urgency", "Importance")

REVIEW_DAYS = 31                      # an open project is due a review monthly


def clean(value):
    if value is None:
        return ""
    text = str(value).strip()
    return "" if text in ("-", "N/A", "None") else text


def score(row):
    """The priority score, 0-100: urgency weighs 1.5x importance.

    Derived, never stored. None when neither value is set, so an unscored
    project reads as unscored rather than as zero priority.
    """
    u, i = row.get("Urgency"), row.get("Importance")
    if u in (None, "") and i in (None, ""):
        return None
    return int(round((1.5 * float(u or 0) + float(i or 0)) / 12.5 * 100))


def parse_date(value, field="date"):
    """ISO date string, or SystemExit. Rejected rather than coerced."""
    text = clean(value)
    try:
        return dt.date.fromisoformat(text).isoformat()
    except ValueError:
        raise SystemExit("%s %r is not a date - use YYYY-MM-DD." % (field, value))


def is_open(row):
    return clean(row.get("Status")) in OPEN


def vocabulary(data, name):
    vocab = data.get("meta", {}).get("settings", {}).get("vocabularies", {})
    return vocab.get(name) or VOCABULARIES.get(name, [])


def review_days(data):
    return data.get("meta", {}).get("settings", {}).get("review_days", REVIEW_DAYS)


def migrate(data):
    """Bring a register onto the current schema: missing collections, field
    lists and vocabulary terms are added; nothing is removed or renamed.
    Returns the change lines, empty when it is already current."""
    changes = []
    settings = data.setdefault("meta", {}).setdefault("settings", {})
    for name in FIELDS:
        if name not in data:
            data[name] = []
            changes.append("added the %s collection" % name)
    fields = settings.setdefault("fields", {})
    for name, wanted in FIELDS.items():
        have = fields.setdefault(name, [])
        new = [f for f in wanted if f not in have]
        if new:
            # In the schema's order, so the dashboard's columns read the same.
            fields[name] = [f for f in wanted if f in have or f in new] + [f for f in have if f not in wanted]
            changes.append("%s fields: + %s" % (name, ", ".join(new)))
    vocab = settings.setdefault("vocabularies", {})
    for name, terms in VOCABULARIES.items():
        have = vocab.setdefault(name, [])
        new = [t for t in terms if t not in have]
        if new:
            have.extend(new)
            changes.append("%s vocabulary: + %s" % (name, ", ".join(new)))
    return changes
