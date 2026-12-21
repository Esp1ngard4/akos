#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Read and write the Project Register.

    python prj.py list       <register> [--status open|all|<Status>] [--area "<area>"]
    python prj.py show       <register> --id 12
    python prj.py review     <register> [--on YYYY-MM-DD]
    python prj.py add        <register> "Name" --primary-area "<area>" --folder "<folder>" --reason "..."
    python prj.py set        <register> --id 12 --serves G1 --reason "..."
    python prj.py log-review <register> --id 12 --type full --note "..."
    python prj.py check      <register>
    python prj.py audit      <register>
    python prj.py close-check <register> --id 12
    python prj.py migrate    <register> [--apply]
    python prj.py portfolio add    <register> "Delivery" --owner "<name>" --reason "..."
    python prj.py portfolio set    <register> --portfolio Delivery --records "<folder>" --reason "..."
    python prj.py portfolio member <register> --portfolio Delivery --ref P.12 [--mark watched] [--since S27.Q1.2] --reason "..."
    python prj.py portfolio member <register> --portfolio Delivery --ref "Alpha#PF.1" --only-mine --area "<area>" --reason "..."
    python prj.py portfolio member <register> --portfolio Delivery --ref "Contracts" --folder "<path>" --area "<area>" --reason "..."
    python prj.py install    <register> --name Alpha --project-register "<path>" --reason "..."

Every write goes through here: values are validated, and each write
appends a change log row with its reason. No row is ever deleted - a project
that stops is Finished or Dropped, and its number stays spent.
"""
import argparse
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import derive                                                   # noqa: E402
import portfolio as PF                                          # noqa: E402
import registry as R                                            # noqa: E402
import schema as S                                              # noqa: E402

def area_label(value, width=None):
    """An area as written, cut to width."""
    text = value or ""
    return text[:width] if width else text

# CLI option -> field. Everything settable by `add` and `set`.
OPTIONS = [
    ("name", "Name"), ("status", "Status"), ("primary_area", "Primary Area"),
    ("other_areas", "Other Areas"), ("outcome", "Outcome"), ("serves", "Serves"),
    ("urgency", "Urgency"), ("importance", "Importance"),
    ("task_project", "Task Project"), ("folder", "Folder"), ("controller", "Controller"),
    ("trusted", "Trusted"), ("tools", "Tools"), ("home", "Home"), ("raised", "Raised"),
    ("next_review", "Next Review"), ("planned_end", "Planned End"),
    ("current_planned_end", "Current Planned End"), ("closed", "Closed"),
    ("closure", "Closure"), ("description", "Description"), ("notes", "Notes"),
]


def today(value=None):
    return S.parse_date(value, "--on") if value else dt.date.today().isoformat()


def find(data, pid):
    for row in R.rows(data, S.PROJECTS):
        if row.get("ID") == pid:
            return row
    sys.exit("No project P%s in the register." % pid)


def coerce(data, field, value):
    """Validate one value for one field. "" means clear. Exits on a bad value."""
    if value == "":
        return ""
    if field == "Status":
        if value not in S.vocabulary(data, "status"):
            sys.exit("Status %r is not one of: %s" % (value, ", ".join(S.vocabulary(data, "status"))))
    elif field == "Primary Area":
        return value.strip()
    elif field == "Other Areas":
        return [a.strip() for a in value.split(",") if a.strip()]
    elif field in S.SCORE_FIELDS:
        try:
            num = int(value)
        except ValueError:
            num = -1
        if not 0 <= num <= 5:
            sys.exit("%s must be a whole number 0-5, not %r." % (field, value))
        return num
    elif field in S.DATE_FIELDS:
        return S.parse_date(value, field)
    elif field == "Folder":
        # Relative to map_root, or absolute for a project kept elsewhere.
        value = value.replace("\\", "/").rstrip("/")
        return value if os.path.isabs(value) else value.strip("/")
    elif field == "Tools":
        return value.replace("\\", "/").strip("/")
    elif field == "Trusted" and value != "Y":
        sys.exit("Trusted is Y, or '' to clear - not %r." % value)
    return value


def describe(field, old, new):
    show = lambda v: ", ".join(v) if isinstance(v, list) else ("" if v is None else str(v))
    return "%s: %s -> %s" % (field, show(old) or "(none)", show(new) or "(none)")


def log_change(data, pid, changes, reason, on):
    log = R.rows(data, S.CHANGES)
    log.append({"ID": (max([c.get("ID", 0) for c in log] or [0]) + 1),
                "Changed On": on, "Project": pid,
                "Change": "; ".join(changes), "Reason": reason})


def apply(data, row, values, on, creating=False):
    """Apply {field: value} to a row with the rules attached. Returns change lines."""
    changes = []
    status_to = values.get("Status")
    closing = status_to in S.CLOSED and (creating or row.get("Status") not in S.CLOSED)
    reopening = status_to in S.OPEN and not creating and row.get("Status") in S.CLOSED

    if "Planned End" in values and row.get("Planned End") and values["Planned End"] != row["Planned End"]:
        sys.exit("Planned End is the original commitment and is set once (P%s: %s). "
                 "Use --current-planned-end for the current expectation."
                 % (row.get("ID"), row["Planned End"]))
    if closing:
        if not (values.get("Closure") or row.get("Closure")):
            sys.exit("Closing P%s as %s needs --closure: what happened, in a line." % (row.get("ID"), status_to))
        values.setdefault("Closed", on)
    if reopening:
        values.setdefault("Closed", "")
        values.setdefault("Closure", "")
    if status_to == S.HANDED_OVER and row.get("Status") != S.HANDED_OVER:
        if not (values.get("Home") or row.get("Home")):
            sys.exit("Handing P%s over needs --home: its reference in the register that manages it now "
                     "(Alpha#T7)." % row.get("ID"))
        values.setdefault("Home Since", on)

    for field, value in values.items():
        old = row.get(field)
        if value == "" or value == []:
            if field in row:
                del row[field]
                changes.append(describe(field, old, None))
        elif old != value:
            row[field] = value
            changes.append(describe(field, old, value))
    return changes


def finish(args, data, message):
    print(message)
    if args.dry_run:
        print("\n  dry run - nothing written.")
        return 0
    R.save(args.register, data)
    errors, warnings = check(data, args.register)
    print("\n  check   %d error(s), %d warning(s)" % (len(errors), len(warnings)))
    for msg in errors[:5]:
        print("          ERROR %s" % msg)
    for name, _ in R.stale_views(args.register):
        print("  note: %s is now stale - rerun refresh_prj.py" % name)
    return 0


# --- writes -------------------------------------------------------------------

def cmd_add(args):
    data = R.load(args.register)
    projects = R.rows(data, S.PROJECTS)
    if args.id is not None:
        if any(p.get("ID") == args.id for p in projects):
            sys.exit("P%s is already in the register. A project's number is never reused." % args.id)
        pid = args.id
    else:
        # Gaps are numbers a project once had, or never got. Never fill them.
        pid = max([p.get("ID", 0) for p in projects] or [0]) + 1
    if any(S.clean(p.get("Name")).lower() == args.name.lower() and S.is_open(p) for p in projects):
        sys.exit("An open project is already called %r - check before adding a second." % args.name)

    on = today(args.on)
    values = {"Name": args.name, "Status": args.status or "Active"}
    for opt, field in OPTIONS:
        value = getattr(args, opt, None)
        if value is not None and field not in ("Name", "Status"):
            values[field] = coerce(data, field, value)
    values["Status"] = coerce(data, "Status", values["Status"])
    if args.id is None:
        values.setdefault("Raised", on)
    values = dict((k, v) for k, v in values.items() if v not in ("", []))

    row = {"ID": pid}
    apply(data, row, values, on, creating=True)
    projects.append(row)
    projects.sort(key=lambda p: p.get("ID", 0))
    log_change(data, pid, ["added as %s" % row["Status"]], args.reason or "Project added.", on)
    return finish(args, data, "Added P%s  %s  [%s]" % (pid, args.name, row["Status"]))


def cmd_set(args):
    data = R.load(args.register)
    row = find(data, args.id)
    values = {}
    for opt, field in OPTIONS:
        value = getattr(args, opt, None)
        if value is not None:
            values[field] = coerce(data, field, value)
    if not values:
        sys.exit("Nothing to set.")
    on = today(args.on)
    changes = apply(data, row, values, on)
    if not changes:
        print("P%s already holds those values - nothing written." % args.id)
        return 0
    log_change(data, args.id, changes, args.reason, on)
    return finish(args, data, "P%s  %s\n  %s" % (args.id, row.get("Name"), "\n  ".join(changes)))


def cmd_log_review(args):
    """A review: what was looked at, what changed, when the next one is due."""
    data = R.load(args.register)
    row = find(data, args.id)
    on = today(args.on)
    values = {"Last Reviewed": on}
    for opt, field in (("status", "Status"), ("urgency", "Urgency"),
                       ("importance", "Importance"), ("closure", "Closure"),
                       ("serves", "Serves"), ("current_planned_end", "Current Planned End")):
        value = getattr(args, opt, None)
        if value is not None:
            values[field] = coerce(data, field, value)
    still_open = values.get("Status", row.get("Status")) in S.OPEN
    if args.next:
        values["Next Review"] = S.parse_date(args.next, "--next")
    elif still_open:
        values["Next Review"] = (dt.date.fromisoformat(on)
                                 + dt.timedelta(days=S.review_days(data))).isoformat()
    else:
        values["Next Review"] = ""
    changes = apply(data, row, values, on)

    reviews = R.rows(data, S.REVIEWS)
    entry = {"ID": max([r.get("ID", 0) for r in reviews] or [0]) + 1,
             "Project": args.id, "Date": on, "Type": args.type,
             "Status": row.get("Status")}
    for field in S.SCORE_FIELDS:
        if row.get(field) is not None:
            entry[field] = row[field]
    if args.note:
        entry["Note"] = args.note
    reviews.append(entry)
    log_change(data, args.id, changes, "Review (%s)%s" % (args.type, ": " + args.note if args.note else ""), on)
    return finish(args, data, "Reviewed P%s  %s (%s)\n  %s"
                  % (args.id, row.get("Name"), args.type, "\n  ".join(changes)))


# --- reads ----------------------------------------------------------------------

def check(data, register_path=None):
    """(errors, warnings) for the register alone. `audit` adds the disk.

    The portfolios' rules are portfolio.py's (register_findings); their
    Conventions and Records paths are checked when the register's path is known."""
    errors, warnings = [], []
    for sev, msg in PF.register_findings(data, register_path):
        (errors if sev == "error" else warnings).append(msg)
    if S.PORTFOLIOS not in data:
        warnings.append("no portfolios collection - run prj.py migrate")
    seen = set()
    statuses = S.vocabulary(data, "status")
    for row in R.rows(data, S.PROJECTS):
        pid = row.get("ID")
        tag = "P%s" % pid
        if not isinstance(pid, int):
            errors.append("%s: ID must be an integer" % tag)
        elif pid in seen:
            errors.append("%s: duplicate ID" % tag)
        seen.add(pid)
        if not S.clean(row.get("Name")):
            errors.append("%s: no Name" % tag)
        if row.get("Status") not in statuses:
            errors.append("%s: Status %r not in vocabulary" % (tag, row.get("Status")))
        if row.get("Other Areas") is not None and not isinstance(row["Other Areas"], list):
            errors.append("%s: Other Areas must be a list" % tag)
        for field in S.SCORE_FIELDS:
            if field in row and not (isinstance(row[field], int) and 0 <= row[field] <= 5):
                errors.append("%s: %s must be 0-5" % (tag, field))
        for field in S.DATE_FIELDS:
            if field in row:
                try:
                    dt.date.fromisoformat(str(row[field]))
                except ValueError:
                    errors.append("%s: %s %r is not YYYY-MM-DD" % (tag, field, row[field]))
        if S.is_open(row):
            if row.get("Closed"):
                errors.append("%s: open but has a Closed date" % tag)
            if not row.get("Primary Area"):
                warnings.append("%s: open with no Primary Area" % tag)
        if row.get("Current Planned End") and not row.get("Planned End"):
            warnings.append("%s: Current Planned End with no Planned End to compare it to" % tag)
    ids = seen
    for rev in R.rows(data, S.REVIEWS):
        if rev.get("Project") not in ids:
            errors.append("review %s: points at P%s, which is not in the register" % (rev.get("ID"), rev.get("Project")))
    return errors, warnings


def cmd_check(args):
    data = R.load(args.register)
    errors, warnings = check(data, args.register)
    for msg in errors:
        print("  ERROR   %s" % msg)
    for msg in warnings:
        print("  warning %s" % msg)
    print("\n  %d project(s), %d error(s), %d warning(s)"
          % (len(R.rows(data, S.PROJECTS)), len(errors), len(warnings)))
    return 1 if errors else 0


def print_findings(findings, limit=None):
    for sev, pid, msg in findings[:limit]:
        print("  %-7s %-6s %s" % (sev.upper() if sev == "error" else sev,
                                  "P%s" % pid if pid is not None else "", msg))


def cmd_audit(args):
    data = R.load(args.register)
    findings, derived = derive.audit(data, args.register)
    print_findings(findings)
    open_ids = [p["ID"] for p in R.rows(data, S.PROJECTS) if S.is_open(p)]
    print("")
    for key, label in (("wbs", "WBS"), ("raid", "RAID"), ("tracker", "Action Tracker"),
                       ("brief", "Project Brief")):
        have = sum(1 for pid in open_ids if derived.get(pid, {}).get(key))
        print("  %-15s %2d of %d open projects" % (label, have, len(open_ids)))
    errors = sum(1 for f in findings if f[0] == "error")
    print("\n  %d error(s), %d warning(s)" % (errors, len(findings) - errors))
    return 1 if errors else 0


def cmd_list(args):
    data = R.load(args.register)
    rows = R.rows(data, S.PROJECTS)
    if args.status == "open":
        rows = [r for r in rows if S.is_open(r)]
    elif args.status != "all":
        rows = [r for r in rows if r.get("Status") == args.status]
    if args.area:
        want = args.area.casefold()
        rows = [r for r in rows if str(r.get("Primary Area") or "").casefold() == want
                or want in [str(a).casefold() for a in r.get("Other Areas") or []]]
    rows = sorted(rows, key=lambda r: (-(S.score(r) if S.score(r) is not None else -1), r.get("ID")))
    for r in rows:
        sc = S.score(r)
        print("  P%-4s %3s  %-13s %-22s %-40s %s" % (
            r.get("ID"), "" if sc is None else sc, r.get("Status"), area_label(r.get("Primary Area"), 22),
            S.clean(r.get("Name"))[:40], r.get("Next Review", "")))
    print("\n  %d project(s)" % len(rows))
    return 0


def cmd_show(args):
    data = R.load(args.register)
    row = find(data, args.id)
    for field in S.FIELDS[S.PROJECTS]:
        if field in row:
            value = row[field]
            print("  %-20s %s" % (field, ", ".join(value) if isinstance(value, list) else value))
    sc = S.score(row)
    print("  %-20s %s" % ("Score", "unscored" if sc is None else sc))
    findings, derived = derive.audit(data, args.register)
    info = derived.get(args.id, {})
    print("\n  Has: " + ", ".join("%s %s" % (k, "yes" if info.get(k) else "no")
                                  for k in ("wbs", "raid", "tracker", "brief"))
          + (" (%s)" % (info.get("brief_size") or "unsized") if info.get("brief") else ""))
    mine = [f for f in findings if f[1] == args.id]
    if mine:
        print("")
        print_findings(mine)
    revs = [r for r in R.rows(data, S.REVIEWS) if r.get("Project") == args.id][-5:]
    if revs:
        print("\n  Last reviews:")
        for r in revs:
            print("    %s %-5s %-13s %s" % (r.get("Date"), r.get("Type"), r.get("Status"), r.get("Note", "")))
    return 0


def cmd_review(args):
    """The review: the open projects, ranked, with what needs a look.

    Facts, not verdicts. Which project to stop is the review's call.
    """
    data = R.load(args.register)
    on = today(args.on)
    # The ranking and the flags live in derive, so planning ranks a portfolio's
    # members the same way this prints.
    ranked, findings = derive.review_rows(data, args.register, on)
    rows = [x["row"] for x in ranked]
    has = lambda pred: sum(1 for x in ranked if any(pred(f) for f in x["flags"]))
    due = has(lambda f: f in ("review due", "never reviewed"))
    unscored = has(lambda f: f == "unscored")
    slipped = has(lambda f: f.startswith("slipped to"))
    print("  %-5s %5s  %-8s %-22s %-34s %-11s %s" % ("ID", "Score", "Status", "Area", "Name", "Next review", "Look at"))
    for x in ranked:
        r, sc = x["row"], x["score"]
        print("  P%-4s %5s  %-8s %-22s %-34s %-11s %s" % (
            r.get("ID"), "" if sc is None else sc, r.get("Status")[:8], area_label(r.get("Primary Area"), 22),
            S.clean(r.get("Name"))[:34], r.get("Next Review") or "-", "; ".join(x["flags"])))
    print("\n  %d open: %d due a review, %d unscored, %d slipped. %d register error(s) - run audit."
          % (len(rows), due, unscored, slipped, sum(1 for f in findings if f[0] == "error")))

    # Watched from other installs: ranked on what each is worth to you, from
    # the urgency and importance stored with the reference.
    elsewhere = [(pf, e) for pf in data.get(S.PORTFOLIOS) or [] for e in PF.in_force(pf, None).values()
                 if PF.elsewhere(e)]
    if elsewhere:
        print("\n  From other installs (watched):")
        for pf, e in sorted(elsewhere, key=lambda x: -(S.score(x[1]) or -1)):
            sc = S.score(e)
            print("  %-14s %5s  %-22s %s%s" % (e.get("Ref")[:14], "" if sc is None else sc,
                                               area_label(e.get("Area"), 22), PF.label(pf),
                                               "" if sc is not None else "  - unscored: --urgency/--importance"))

    # Someday Maybe is parked, not forgotten: one with a review date comes back
    # up when that date passes. Without a date it waits for a full review.
    parked = [r for r in R.rows(data, S.PROJECTS)
              if r.get("Status") == "Someday Maybe" and r.get("Next Review") and r["Next Review"] <= on]
    if parked:
        print("\n  Someday Maybe, due a look - start, keep parked (new --next) or drop:")
        for r in sorted(parked, key=lambda r: r["Next Review"]):
            print("  P%-4s %-40s since %s" % (r.get("ID"), S.clean(r.get("Name"))[:40], r["Next Review"]))
    return 0


def _open_rows(path, collection, closed):
    """[(id, title)] of a register's rows whose Status is not closed."""
    data = R.load(path)
    out = []
    for row in R.rows(data, collection):
        if row.get("Status") not in closed:
            out.append((row.get("ID") or row.get("RAID.ID"),
                        S.clean(row.get("Title") or row.get("Description") or "")[:70]))
    return out


def _brief_done_when(path):
    """The brief's done-when items and its Stop if line, as written (TSP.14)."""
    parts = derive.B.read(path)
    return parts["done_when"], parts["stop_if"]


def cmd_close_check(args):
    """What a project holds, so its close is decided on facts (TD.19, Closing a project).

    Lists; decides nothing. Whether anything moves, and where, is the user's call.
    """
    import time
    data = R.load(args.register)
    row = find(data, args.id)
    folder = S.clean(row.get("Folder"))
    print("  P%s %s - %s%s" % (row.get("ID"), S.clean(row.get("Name")), row.get("Status"),
                              ", outcome: " + S.clean(row.get("Outcome")) if row.get("Outcome") else ""))
    if row.get("Task Project"):
        print("  Task project %s - list its open tasks in the task tool." % row["Task Project"])
    path = derive.folder_path(args.register, data, folder) if folder else None
    if not path or not os.path.isdir(path):
        print("\n  No folder on disk%s: nothing to hand over from it." % (" at " + folder if folder else ""))
        return 0
    has = derive.contents(path)

    print("\n  1. How did it end - the brief's done-when:")
    if has["brief"]:
        items, stop = _brief_done_when(os.path.join(path, has["brief"]))
        for i, item in enumerate(items, 1):
            print("     %d. %s" % (i, item[:110]))
        if stop:
            print("     Stop if: %s" % stop[:110])
    else:
        print("     no brief - the closure line says what was achieved, or why it was dropped")

    print("\n  2. What lives on - the folder's top level:")
    for name in sorted(os.listdir(path)):
        full = os.path.join(path, name)
        count, latest = 0, 0
        if os.path.isdir(full):
            for dp, dn, fn in os.walk(full):
                dn[:] = [d for d in dn if d not in derive.SKIP_DIRS]
                for f in fn:
                    count += 1
                    try:
                        latest = max(latest, os.path.getmtime(os.path.join(dp, f)))
                    except OSError:
                        pass
        else:
            count, latest = 1, os.path.getmtime(full)
        print("     %-45s %5d file(s), last changed %s" % (
            name[:45], count, time.strftime("%Y-%m-%d", time.localtime(latest)) if latest else "-"))
    registers = [os.path.relpath(os.path.join(dp, f), path) for dp, dn, fn in os.walk(path)
                 for f in fn if "artifact register" in f.lower()]
    for rel in registers:
        print("     artifact register: %s" % rel)

    print("\n  3. What is still open:")
    if has["wbs"]:
        rows = _open_rows(os.path.join(path, has["wbs"]), "items", ("Done", "Cancelled"))
        print("     WBS: %d open row(s)%s" % (len(rows), " - each Done or Cancelled with a closure note" if rows else ""))
        for rid, title in rows[:15]:
            print("       ID %-4s %s" % (rid, title))
    if has["raid"]:
        rows = _open_rows(os.path.join(path, has["raid"]), "entries", ("Closed",))
        print("     RAID: %d open item(s)%s" % (len(rows), " - each closed or moved" if rows else ""))
        for rid, title in rows[:15]:
            print("       %-6s %s" % (rid, title))
    print("     The task tool: the open tasks, and recurring calendar events naming the project")

    print("\n  4. What did it teach - a Lesson in the RAID, or a line in the closure.")
    print("  5. Close: set --status Finished|Dropped --closure; then, asked first, its task"
          " project archived.")
    return 0


def cmd_migrate(args):
    data = R.load(args.register)
    changes = S.migrate(data)
    if not changes:
        print("The register is on the current schema - nothing to do.")
        return 0
    print("\n".join("  " + c for c in changes))
    if not args.apply:
        print("\n  dry run - pass --apply to write.")
        return 0
    R.save(args.register, data)
    print("\n  written.")
    return 0


# --- portfolios ------------------------------------------------------------------

def stored_path(register, value):
    """A path given on the command line, stored relative to the register's
    folder so the register works wherever the repo is cloned."""
    if value in (None, ""):
        return value
    full = os.path.abspath(value)
    try:
        return os.path.relpath(full, os.path.dirname(os.path.abspath(register))).replace("\\", "/")
    except ValueError:                                          # another drive
        return full.replace("\\", "/")


def pf_load(register):
    data = R.load(register)
    if S.PORTFOLIOS not in data:
        sys.exit("The register has no portfolios yet - run prj.py migrate --apply first.")
    return data


def pf_log(pf, on, change, reason, ref=None, since=None):
    entry = {"Date": on, "Change": change, "Reason": reason}
    if ref:
        entry["Ref"] = ref
    if since:
        entry["Since"] = since
    pf.setdefault("Log", []).append(entry)


def names_list(value):
    return [n.strip() for n in value.split(",") if n.strip()]


def pf_values(args, data):
    values = {}
    if getattr(args, "owner", None) is not None:
        values["Owner"] = args.owner
    if getattr(args, "members", None) is not None:
        values["Members"] = names_list(args.members)
    if getattr(args, "goal_levels", None) is not None:
        levels = S.vocabulary(data, "goal_levels")
        if args.goal_levels not in levels:
            sys.exit("--goal-levels is one of %s." % ", ".join(levels))
        values["Goal levels"] = args.goal_levels
    for opt, field in (("conventions", "Conventions"), ("records", "Records")):
        value = getattr(args, opt, None)
        if value is not None:
            if value and not os.path.exists(value):
                sys.exit("%s not found: %s" % (field, value))
            values[field] = stored_path(args.register, value)
    return values


def unique_name(data, name, pf=None):
    for other in data[S.PORTFOLIOS]:
        if other is not pf and str(other.get("Name", "")).casefold() == name.casefold():
            sys.exit("%s is already called %r - a portfolio's name is unique in the register."
                     % (PF.label(other), other["Name"]))


def cmd_pf_add(args):
    data = pf_load(args.register)
    unique_name(data, args.name)
    pfs = data[S.PORTFOLIOS]
    pid = max([p.get("ID", 0) for p in pfs] or [0]) + 1      # never reused
    pf = {"ID": pid, "Name": args.name, "Goal levels": "portfolio", "Projects": []}
    pf.update(pf_values(args, data))
    pf.setdefault("Members", [args.owner] if args.owner else [])
    pf_log(pf, today(args.on), "created", args.reason or "Portfolio created.")
    pfs.append(pf)
    return finish(args, data, "Added %s - add its projects with: prj.py portfolio member" % PF.label(pf))


def cmd_pf_set(args):
    data = pf_load(args.register)
    pf = PF.find(data, args.portfolio)
    values = pf_values(args, data)
    if args.name is not None:
        unique_name(data, args.name, pf)
        values["Name"] = args.name
    changes = [describe(k, pf.get(k), v) for k, v in values.items() if pf.get(k) != v]
    if not changes:
        print("%s already holds those values - nothing written." % PF.label(pf))
        return 0
    pf.update(values)
    pf_log(pf, today(args.on), "; ".join(changes), args.reason)
    return finish(args, data, "%s\n  %s" % (PF.label(pf), "\n  ".join(changes)))


def next_sprint(pf, register, sprint):
    cal = sorted((s.get("Sprint") for s in PF.conventions_sprints(pf, os.path.abspath(register))),
                 key=PF.sprint_key)
    later = [s for s in cal if PF.sprint_key(s) > PF.sprint_key(sprint)]
    return later[0] if later else None


def cmd_pf_member(args):
    """Add a member, change its mark, or end it (--until). A member's entries
    are its history: the one in force at a sprint is the latest Since at or
    before it, so a change never rewrites what an earlier sprint planned."""
    data = pf_load(args.register)
    pf = PF.find(data, args.portfolio)
    path, on = os.path.abspath(args.register), today(args.on)
    if "#" in args.ref or args.folder:
        return pf_member_elsewhere(args, data, pf, path, on)
    ref = PF.normal_ref(args.ref)
    if ref.startswith("P."):
        find(data, int(ref[2:]))
    else:
        sys.exit("--ref is a P.XX in this register, or a reference to another install, not %r." % args.ref)
    marks = S.vocabulary(data, "mark")
    if args.mark is not None and args.mark not in marks:
        sys.exit("--mark is one of: %s" % ", ".join(marks))
    entries = PF.history(pf).get(ref, [])
    current = PF.current_sprint(pf, path, on)
    since = None if args.since == "start" else args.since
    if since and not PF.SPRINT.match(since):
        sys.exit("--since is a sprint ID (S27.Q1.2), or 'start'.")

    if args.until:
        live = PF.in_force(pf, None).get(ref)
        if not live:
            sys.exit("%s is not a member of %s." % (ref, PF.label(pf)))
        if not args.reason:
            sys.exit("Ending a membership needs --reason.")
        live["Until"] = args.until
        pf_log(pf, on, "%s leaves after %s" % (ref, args.until), args.reason, ref, args.until)
        return finish(args, data, "%s: %s is a member up to %s" % (PF.label(pf), ref, args.until))

    if not entries:
        mark = args.mark
        if mark is None:
            m = PF.resolve({"Ref": ref}, data, path)
            mark = PF.OWN if PF.own_planning(m) else PF.PLANNED
            print("  proposed mark: %s - %s" % (mark, "it keeps sprint records or tools of its own"
                                                 if mark == PF.OWN else "it has no planning of its own"))
        if args.since is None:
            since = current
        entry = {"Ref": ref, "Mark": mark}
        change = "%s added as %s" % (ref, mark)
    else:
        latest = entries[-1]
        if args.mark is None:
            sys.exit("%s is already a member of %s, %s - pass --mark to change it."
                     % (ref, PF.label(pf), latest.get("Mark")))
        if args.mark == latest.get("Mark") and not latest.get("Until"):
            print("%s is already %s in %s - nothing written." % (ref, args.mark, PF.label(pf)))
            return 0
        if not args.reason:
            sys.exit("A change of mark needs --reason: it goes into the portfolio's log.")
        mark = args.mark
        if args.since is None:
            since = next_sprint(pf, path, current) if current else None
            if not since:
                sys.exit("No next sprint in %s's calendar - pass --since." % PF.label(pf))
        if PF.sprint_key(since) <= PF.sprint_key(latest.get("Since")):
            sys.exit("%s's mark is %s from %s; a change applies from a later sprint."
                     % (ref, latest.get("Mark"), latest.get("Since") or "the start"))
        entry = {"Ref": ref, "Mark": mark}
        change = "%s mark %s -> %s" % (ref, latest.get("Mark"), mark)
    if since:
        entry["Since"] = since
    pf.setdefault("Projects", []).append(entry)

    clash = [msg for sev, msg in PF.planned_twice(data[S.PORTFOLIOS]) if msg.startswith(ref + " ")]
    if clash:
        sys.exit("Refused: %s" % clash[0])
    pf_log(pf, on, change + (" from %s" % since if since else " from the start"),
           args.reason or "Added to the portfolio.", ref, since)
    return finish(args, data, "%s: %s%s" % (PF.label(pf), change, " from %s" % since if since else ""))


def pf_member_elsewhere(args, data, pf, path, on):
    """A project managed in another install: referenced, never copied, and
    always watched - its team plans it there. Only what is yours is stored:
    the reference, the mark, the area it serves, and what it is worth to you."""
    if args.mark not in (None, PF.WATCHED):
        sys.exit("A member from another install is watched: its team plans it in its own install.")
    install, what = PF.split_ref(args.ref)
    if not args.folder and not args.home_register and install not in PF.installs(data, path):
        sys.exit("No install called %r is known - add it first: prj.py install --name %s --project-register <path>"
                 % (install, install))
    if PF.history(pf).get(args.ref):
        sys.exit("%s is already a member of %s." % (args.ref, PF.label(pf)))
    entry = {"Ref": args.ref, "Mark": PF.WATCHED}
    if args.folder:
        if not os.path.isdir(args.folder):
            sys.exit("No folder at %s." % args.folder)
        entry["Folder"] = stored_path(args.register, args.folder)
    if args.home_register:
        entry["Register"] = stored_path(args.register, args.home_register)
    if args.only_mine:
        entry["Only mine"] = "Y"
    if args.area:
        entry["Area"] = args.area.strip()
    for opt, field in (("urgency", "Urgency"), ("importance", "Importance")):
        if getattr(args, opt) is not None:
            entry[field] = coerce(data, field, getattr(args, opt))
    since = None if args.since == "start" else (args.since or PF.current_sprint(pf, path, on))
    if since:
        entry["Since"] = since
    pf.setdefault("Projects", []).append(entry)
    pf_log(pf, on, "%s added as watched%s" % (args.ref, " from %s" % since if since else " from the start"),
           args.reason or "Added to the portfolio.", args.ref, since)
    reached = PF.resolve_all(entry, data, path, me=pf.get("Owner"))
    found = ", ".join(m["ref"] for m in reached if m["reached"]) or "nothing yet"
    missed = "; ".join("%s: %s" % (m["name"], m["reason"]) for m in reached if not m["reached"])
    return finish(args, data, "%s: %s added as watched - reads %s%s"
                  % (PF.label(pf), args.ref, found, "; not read: " + missed if missed else ""))


def cmd_install(args):
    """Name another install's Project Register, so references into it resolve."""
    data = R.load(args.register)
    if not os.path.isfile(args.project_register):
        sys.exit("No Project Register at %s." % args.project_register)
    installs = data["meta"].setdefault("settings", {}).setdefault("installs", {})
    value = stored_path(args.register, args.project_register)
    if installs.get(args.name) == value:
        print("%s already points there - nothing written." % args.name)
        return 0
    old = installs.get(args.name)
    installs[args.name] = value
    log_change(data, None, [describe("install %s" % args.name, old, value)], args.reason, today(args.on))
    return finish(args, data, "Install %s -> %s" % (args.name, value))


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    subs = p.add_subparsers(dest="command")

    def writes(sub, reason_required):
        sub.add_argument("register")
        sub.add_argument("--on", metavar="YYYY-MM-DD", help="date of the change (default: today)")
        sub.add_argument("--dry-run", action="store_true")
        sub.add_argument("--reason", required=reason_required,
                         help="why - goes into the change log")

    def fields(sub):
        for opt, field in OPTIONS:
            if opt in ("name",):
                continue
            sub.add_argument("--" + opt.replace("_", "-"), help=field)

    s = subs.add_parser("add", help="add a project, claiming the next ID unless --id")
    writes(s, False)
    s.add_argument("name")
    s.add_argument("--id", type=int, help="an explicit number - for history, or a project numbered elsewhere first")
    fields(s)
    s.set_defaults(func=cmd_add)

    s = subs.add_parser("set", help="change fields on a project; --reason required")
    writes(s, True)
    s.add_argument("--id", type=int, required=True)
    s.add_argument("--name")
    fields(s)
    s.set_defaults(func=cmd_set)

    s = subs.add_parser("log-review", help="record a review and set the next one")
    s.add_argument("register")
    s.add_argument("--on", metavar="YYYY-MM-DD")
    s.add_argument("--dry-run", action="store_true")
    s.add_argument("--id", type=int, required=True)
    s.add_argument("--type", choices=S.VOCABULARIES["review_type"], default="quick")
    s.add_argument("--note")
    s.add_argument("--next", metavar="YYYY-MM-DD", help="next review (default: in review_days)")
    for opt in ("status", "urgency", "importance", "closure", "serves", "current_planned_end"):
        s.add_argument("--" + opt.replace("_", "-"))
    s.set_defaults(func=cmd_log_review)

    s = subs.add_parser("migrate", help="bring the register onto the current schema (dry run unless --apply)")
    s.add_argument("register")
    s.add_argument("--apply", action="store_true")
    s.set_defaults(func=cmd_migrate)

    pp = subs.add_parser("portfolio", help="add or change a portfolio, or a member's mark")
    pps = pp.add_subparsers(dest="portfolio_command")

    def pf_fields(sub):
        sub.add_argument("--owner", help="who runs its ceremonies")
        sub.add_argument("--members", help="who can read it, comma-separated")
        sub.add_argument("--goal-levels", dest="goal_levels", help="portfolio, project or both")
        sub.add_argument("--conventions", help="the agile conventions file that gives its sprint calendar")
        sub.add_argument("--records", help="its sprint records folder")

    s = pps.add_parser("add", help="a new portfolio; its name is unique")
    writes(s, False)
    s.add_argument("name")
    pf_fields(s)
    s.set_defaults(func=cmd_pf_add)
    s = pps.add_parser("set", help="change a portfolio's fields; --reason required")
    writes(s, True)
    s.add_argument("--portfolio", required=True)
    s.add_argument("--name")
    pf_fields(s)
    s.set_defaults(func=cmd_pf_set)
    s = pps.add_parser("member", help="add a member, change its mark (from the next sprint), or end it")
    writes(s, False)
    s.add_argument("--portfolio", required=True)
    s.add_argument("--ref", required=True, help="P.XX in this register, or a reference to another install (Alpha#PF.1)")
    s.add_argument("--mark", help="planned here, plans itself or watched (default for a new member: proposed)")
    s.add_argument("--since", help="the first sprint it applies to; 'start' for always "
                                   "(default: this sprint for a new member, the next for a change)")
    s.add_argument("--until", metavar="SPRINT", help="end the membership after this sprint")
    s.add_argument("--folder", help="another install's project by its folder alone (--ref gives it a name)")
    s.add_argument("--home-register", dest="home_register",
                   help="the other install's Project Register, when its name is not in the installs")
    s.add_argument("--only-mine", dest="only_mine", action="store_true",
                   help="a team's portfolio (Alpha#PF.1): only the projects whose WBS team has this portfolio's owner")
    s.add_argument("--area", help="the area it serves for you")
    s.add_argument("--urgency", help="0-5, what it is worth to you, for the review")
    s.add_argument("--importance", help="0-5, what it is worth to you, for the review")
    s.set_defaults(func=cmd_pf_member)

    s = subs.add_parser("install", help="name another install's Project Register, for references into it")
    writes(s, True)
    s.add_argument("--name", required=True, help="how references name it: Alpha in Alpha#PF.1")
    s.add_argument("--project-register", dest="project_register", required=True)
    s.set_defaults(func=cmd_install)

    for name, func, helptext in (("check", cmd_check, "validate the register alone"),
                                 ("audit", cmd_audit, "check the register against the project folders"),
                                 ("review", cmd_review, "the open projects, ranked, with what needs a look"),
                                 ("list", cmd_list, "list projects"),
                                 ("show", cmd_show, "one project in full"),
                                 ("close-check", cmd_close_check,
                                  "what a project holds, before it is finished or dropped")):
        s = subs.add_parser(name, help=helptext)
        s.add_argument("register")
        if name == "review":
            s.add_argument("--on", metavar="YYYY-MM-DD")
        if name == "list":
            s.add_argument("--status", default="open", help="open (default), all, or a Status")
            s.add_argument("--area")
        if name in ("show", "close-check"):
            s.add_argument("--id", type=int, required=True)
        s.set_defaults(func=func)

    args = p.parse_args()
    if not getattr(args, "command", None) or (args.command == "portfolio"
                                              and not getattr(args, "portfolio_command", None)):
        p.print_help()
        return 0
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
