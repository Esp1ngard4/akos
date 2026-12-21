#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Turn a portfolio into its members and their registers.

    python portfolio.py show  <name> [--sprint S26.Q4.4] [--json] [--register <Project Register>]
    python portfolio.py check <name> --sprint S26.Q4.4 [--register <Project Register>]
    python portfolio.py locate "P12 76" [--register <Project Register>]

A portfolio is a selection over the Project Register's projects, kept in the
register's `portfolios` collection.
Nothing about a member is copied into it: where the member lives, which
registers it holds and who is on its team are read from disk each time, so a
moved folder or a new register is seen on the next run.

Every tool that works across projects reads its registers through here, so
each run can say how many registers it read and name the ones it did not.

Self-contained on purpose: standard library only. The WBS, reporting and
sprint tools import this module beside their own `registry` and `schema`,
which it must not shadow. Writes are `prj.py`'s.

The Project Register is the one named by --register, else AKOS_PROJECT_REGISTER,
else the nearest one at or above the current folder (default_register()).
"""
import argparse
import io
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
ENV = "AKOS_PROJECT_REGISTER"
KIND = "project-register"

COLLECTION = "portfolios"
FIELDS = ["ID", "Name", "Owner", "Members", "Goal levels", "Conventions", "Records",
          "Projects", "Log"]
PLANNED, OWN, WATCHED = "planned here", "plans itself", "watched"
MARKS = [PLANNED, OWN, WATCHED]
GOAL_LEVELS = ["portfolio", "project", "both"]

# A management folder: "PrjMgm", or numbered: "0. PrjMgm", "01. PrjMgm".
MGMT_DIR = re.compile(r"^(\d+\.?\s*)?PrjMgm$")
SKIP_DIRS = {"PreviousV", "Reports", "AuxMat", "Archive", ".git", "node_modules", "__pycache__"}
KINDS = {"wbs-register": "wbs", "raid-register": "raid", "stakeholder-register": "stakeholders"}
# A project's own sprint records: the project pack's Sprints folder, numbered or
# not, in its management folder.
OWN_RECORDS = re.compile(r"^(\d+\.?\s*)?Sprints$")
PROJECT_REF = re.compile(r"^P\.?\s?0*(\d+)$")
SPRINT = re.compile(r"^S(\d+)\.Q(\d)\.(\d+)$")
# An old reference to a row: `P12 76`, `P12#77`, `P.12 76`.
ROW_REF = re.compile(r"^\s*(P\.?\s?\d+)\s*(?:#\s*|\s+)(\d+)\s*$")
HANDED_OVER = "Handed over"
MAX_DEPTH = 3                       # references across installs, followed this far
FOLDER_ID = re.compile(r"^P\.?\s?0*(\d+)(?:\s|$)")


# --- reading through each project's own tools ---------------------------------------
#
# A register is read in three steps, in order: 1. the project's own tool, where
# it has one and its location is trusted; 2. this reader, for a format it knows;
# 3. otherwise not read, and named. Each figure says which step produced it.

OWN_TOOL, READER, UNREAD = "own tool", "portfolio reader", "not read"
_KNOWN = []


def known_format():
    """The format this reader knows: this tool's registry.py, loaded by path so
    it never shadows the caller's own copy (the copies are identical)."""
    if not _KNOWN:
        import importlib.util
        spec = importlib.util.spec_from_file_location("prj_registry", os.path.join(HERE, "registry.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _KNOWN.append(mod.FORMAT_VERSION)
    return _KNOWN[0]


def file_format(path):
    try:
        with io.open(path, encoding="utf-8") as fh:
            return int(json.load(fh).get("meta", {}).get("version", 1))
    except (OSError, ValueError, TypeError, AttributeError):
        return 1


def find_tool(tools, name):
    """A project's own copy of a tool's script (`wbs.py`), somewhere under its tools folder."""
    if not tools or not os.path.isdir(tools):
        return None
    top = tools.rstrip(os.sep).count(os.sep)
    for here, dirs, files in os.walk(tools):
        if here.count(os.sep) - top >= 5:
            dirs[:] = []
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        if name in files:
            return os.path.join(here, name)
    return None


def reading(member, path, tool="wbs.py"):
    """How one of a member's registers is read: {step, tool, format, reason}."""
    own = find_tool(member.get("tools"), tool)
    fmt = file_format(path)
    if own and member.get("trusted"):
        return {"step": OWN_TOOL, "tool": own, "format": fmt, "reason": None}
    if fmt <= known_format():
        return {"step": READER, "tool": None, "format": fmt,
                "reason": "its own tools are not trusted" if own else None}
    return {"step": UNREAD, "tool": own, "format": fmt,
            "reason": "written by a newer tool (format %d; this reader knows %d)%s"
                      % (fmt, known_format(), ": trust its own tools to read it" if own else "")}


def owner_tools(register_path, register=None, tool="wbs.py"):
    """(project name, its own copy of `tool`, trusted) when the register sits in
    a project whose own tools include that tool; None otherwise. A register is
    written only by the tools installed with it."""
    try:
        data, path = load(register)
    except SystemExit:
        return None
    target = os.path.normcase(os.path.realpath(register_path))
    root = map_root(data, path)
    for row in data.get("projects") or []:
        if not row.get("Tools") or not row.get("Folder"):
            continue
        folder = os.path.normcase(os.path.realpath(os.path.join(root, row["Folder"])))
        if target.startswith(folder + os.sep):
            own = find_tool(os.path.join(root, row["Folder"], row["Tools"]), tool)
            if own:
                return ("P%s %s" % (row.get("ID"), row.get("Name", "")), own, row.get("Trusted") == "Y")
    return None


def project_of(path, register=None):
    """(`P.12`, its row) for the project whose folder holds `path`, the deepest
    one when folders nest; None when no project in the register holds it. How a
    report finds which project a register belongs to, whatever its scope says."""
    try:
        data, reg = load(register)
    except SystemExit:
        return None
    target = os.path.normcase(os.path.realpath(path))
    root = map_root(data, reg)
    best = None
    for row in data.get("projects") or []:
        if not row.get("Folder"):
            continue
        folder = os.path.normcase(os.path.realpath(os.path.join(root, row["Folder"])))
        if target.startswith(folder + os.sep) and (best is None or len(folder) > best[0]):
            best = (len(folder), row)
    return ("P.%s" % best[1].get("ID"), best[1]) if best else None


def written_elsewhere(register_path, tool_file, argv, register=None):
    """Why the copy of a tool at `tool_file` must not write `register_path`, or
    None. A register is written only by the tools installed with it: when its
    project has its own copy of the tool, that copy writes it, and a write that
    can't run there is held in the portfolio's record (sprint_record.py hold).
    The Project Register is the one named, else the nearest above the register."""
    register = register or default_register(os.path.dirname(os.path.abspath(register_path)))
    if not register or not os.path.isfile(register):
        return None
    tool = os.path.basename(tool_file)
    hit = owner_tools(register_path, register, tool)
    if not hit or os.path.normcase(os.path.realpath(hit[1])) == os.path.normcase(os.path.realpath(tool_file)):
        return None
    name, own, trusted = hit
    return ("%s belongs to %s, whose own tools write it: %s\n  %s\n  Or hold the write in the portfolio's "
            "record, where it is raised:\n    sprint_record.py hold - \"<sprint label>\" --portfolio <name> "
            "--member <ref> --write \"%s %s\""
            % (register_path, name, own, "Run that copy instead." if trusted
               else "Its tools are not trusted here, so the write waits for its team.",
               tool, " ".join(argv).replace('"', "'")))


# --- reading the register ------------------------------------------------------

def _is_register(path):
    try:
        with io.open(path, encoding="utf-8") as fh:
            meta = json.load(fh).get("meta")
        return isinstance(meta, dict) and meta.get("kind") == KIND
    except (OSError, ValueError, AttributeError):
        return False


def default_register(start=None):
    """The Project Register a command means when none is named: AKOS_PROJECT_REGISTER,
    else the nearest at or above `start` (default: the current folder), looking in
    each folder and the folders just below it. None when there is none."""
    env = os.environ.get(ENV)
    if env:
        return os.path.abspath(env)
    here = os.path.abspath(start or os.getcwd())
    while True:
        try:
            names = sorted(os.listdir(here))
        except OSError:
            names = []
        candidates = [os.path.join(here, n) for n in names if n.lower().endswith(".json")]
        for n in names:
            sub = os.path.join(here, n)
            if os.path.isdir(sub) and not n.startswith(".") and n not in SKIP_DIRS:
                try:
                    candidates += [os.path.join(sub, f) for f in sorted(os.listdir(sub))
                                   if f.lower().endswith(".json") and "project register" in f.lower()]
                except OSError:
                    pass
        for c in candidates:
            if "project register" in os.path.basename(c).lower() and _is_register(c):
                return c
        parent = os.path.dirname(here)
        if parent == here:
            return None
        here = parent


def load(path=None):
    path = path or default_register()
    if not path:
        raise SystemExit("No Project Register found: pass --register, set %s, or run from a folder "
                         "at or below the portfolio's." % ENV)
    path = os.path.abspath(path)
    if not os.path.isfile(path):
        raise SystemExit("No Project Register at %s" % path)
    try:
        with io.open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except ValueError as exc:
        raise SystemExit("%s is not valid JSON: %s" % (path, exc))
    return data, path


def vocab(data, name, default):
    v = data.get("meta", {}).get("settings", {}).get("vocabularies", {}).get(name)
    return v or default


def label(pf):
    return "PF.%s %s" % (pf.get("ID"), pf.get("Name"))


def find(data, name):
    """The portfolio by name (any case) or by `PF.<n>`. SystemExit when none."""
    want = str(name).strip()
    m = re.match(r"^PF\.?\s?(\d+)$", want, re.I)
    for pf in data.get(COLLECTION) or []:
        if m and pf.get("ID") == int(m.group(1)):
            return pf
        if str(pf.get("Name", "")).casefold() == want.casefold():
            return pf
    known = ", ".join(label(p) for p in data.get(COLLECTION) or []) or "none"
    raise SystemExit("No portfolio %r in the Project Register (%s)." % (name, known))


def rel_path(register_path, value):
    """A path stored in the register: relative to the register's folder, or absolute."""
    if not value:
        return None
    return os.path.normpath(os.path.join(os.path.dirname(register_path), value))


def sprint_key(sprint):
    """Sprints in calendar order; None (no Since) sorts first: from the start."""
    if sprint in (None, ""):
        return (-1,)
    m = SPRINT.match(str(sprint))
    return tuple(int(g) for g in m.groups()) if m else (9999, str(sprint))


def normal_ref(ref):
    """`P.12` for the forms people write; anything else as given."""
    text = str(ref or "").strip()
    m = PROJECT_REF.match(text)
    if m:
        return "P.%d" % int(m.group(1))
    return text


def elsewhere(entry):
    """A member from another install: a reference into it, or a bare location."""
    return bool(entry.get("Register") or entry.get("Folder") or "#" in str(entry.get("Ref", "")))


def history(pf):
    """{ref: [entry, ...]} oldest first."""
    out = {}
    for e in pf.get("Projects") or []:
        out.setdefault(normal_ref(e.get("Ref")), []).append(e)
    for ref in out:
        out[ref].sort(key=lambda e: sprint_key(e.get("Since")))
    return out


def in_force(pf, sprint):
    """{ref: entry} for the members at `sprint`: each one's latest entry whose
    Since is at or before it, unless that entry ended (Until) before it.
    With no sprint, each one's latest entry that has not ended."""
    out = {}
    for ref, entries in history(pf).items():
        if sprint:
            live = [e for e in entries if sprint_key(e.get("Since")) <= sprint_key(sprint)]
        else:
            live = entries
        if not live:
            continue
        cur = live[-1]
        until = cur.get("Until")
        if until and (not sprint or sprint_key(until) < sprint_key(sprint)):
            continue
        out[ref] = cur
    return out


def intervals(pf):
    """{ref: [(from_key, to_key or None, mark)]}: when each mark held."""
    out = {}
    for ref, entries in history(pf).items():
        spans = []
        for i, e in enumerate(entries):
            end = sprint_key(entries[i + 1].get("Since")) if i + 1 < len(entries) else None
            if e.get("Until"):
                until = sprint_key(e["Until"]) + (1,)       # inclusive
                end = until if end is None or until < end else end
            spans.append((sprint_key(e.get("Since")), end, e.get("Mark")))
        out[ref] = spans
    return out


# --- where a member lives -------------------------------------------------------

def map_root(data, register_path):
    """Where a relative Folder starts: meta.settings.map_root, relative to the
    register; the register's own folder when it is not set."""
    return rel_path(register_path, data.get("meta", {}).get("settings", {}).get("map_root") or ".")


def _kind(path):
    try:
        with io.open(path, encoding="utf-8") as fh:
            meta = json.load(fh).get("meta")
        return meta.get("kind") if isinstance(meta, dict) else None
    except (OSError, ValueError, AttributeError):
        return None


def management_folder(folder):
    if not folder or not os.path.isdir(folder):
        return None
    for name in sorted(os.listdir(folder)):
        if MGMT_DIR.match(name) and os.path.isdir(os.path.join(folder, name)):
            return os.path.join(folder, name)
    return None


def registers_in(base, deep=False):
    """{wbs, raid, stakeholders: [paths]} under `base`, by meta.kind, not name.

    In a management folder every JSON is read. Without one (`deep`), the
    project folder is walked three levels for files named like a register."""
    found = {v: [] for v in KINDS.values()}
    top = base.rstrip(os.sep).count(os.sep)
    for here, dirs, files in os.walk(base):
        depth = here.count(os.sep) - top
        dirs[:] = [] if deep and depth >= 3 else sorted(
            d for d in dirs if d not in SKIP_DIRS and not d.startswith("."))
        for name in sorted(files):
            low = name.lower()
            if not low.endswith(".json"):
                continue
            if deep and not any(w in low for w in ("wbs", "raid", "stakeholder")):
                continue
            key = KINDS.get(_kind(os.path.join(here, name)))
            if key:
                found[key].append(os.path.join(here, name))
    return found


def _renamed(path):
    """A folder with the same P-number beside where one went missing."""
    parent, name = os.path.split(path.rstrip("/\\"))
    m = FOLDER_ID.match(name)
    if not m or not os.path.isdir(parent):
        return None
    for other in os.listdir(parent):
        o = FOLDER_ID.match(other)
        if o and int(o.group(1)) == int(m.group(1)) and os.path.isdir(os.path.join(parent, other)):
            return other
    return None


def _team(wbs_paths):
    names = []
    for p in wbs_paths:
        try:
            with io.open(p, encoding="utf-8") as fh:
                team = json.load(fh).get("team") or []
        except (OSError, ValueError):
            continue
        for m in team:
            if m.get("Name") and m.get("Status") != "Left" and m["Name"] not in names:
                names.append(m["Name"])
    return names


def _blank(entry):
    ref = normal_ref(entry.get("Ref"))
    return {"ref": ref, "code": ref.replace("P.", "P"), "name": ref, "mark": entry.get("Mark"),
            "since": entry.get("Since"), "source": None, "status": None, "folder": None,
            "prjmgm": None, "registers": {v: [] for v in KINDS.values()}, "records": None,
            "tools": None, "trusted": False, "controller": None, "team": [],
            "reached": False, "reason": None, "area": entry.get("Area"), "home": None,
            "home_mark": None, "home_records": None, "reads": {},
            "urgency": entry.get("Urgency"), "importance": entry.get("Importance")}


def installs(data, register_path):
    """{install name: its Project Register's path}, from meta.settings.installs."""
    known = data.get("meta", {}).get("settings", {}).get("installs") or {}
    return {k: rel_path(register_path, v) for k, v in known.items()}


def split_ref(ref):
    install, _, what = str(ref or "").partition("#")
    return install.strip(), what.strip()


def resolve_all(entry, data, register_path, projects=None, me=None, depth=0):
    """The members one entry stands for: a team's portfolio filtered to your
    projects can stand for several, or for none."""
    if elsewhere(entry) and not entry.get("Folder"):
        return foreign(entry, data, register_path, me, depth)
    return [resolve(entry, data, register_path, projects, depth)]


def foreign(entry, data, register_path, me=None, depth=0):
    """A reference into another install: `Alpha#PF.1` (its portfolio) or
    `Alpha#7` (its project), read through its Project Register each time.
    Only what is yours is stored here; a home you can't read is named."""
    install, what = split_ref(entry.get("Ref"))

    def miss(reason):
        m = _blank(entry)
        m.update(source="another install", reason=reason, name=entry.get("Ref"))
        return m

    path = (rel_path(register_path, entry["Register"]) if entry.get("Register")
            else installs(data, register_path).get(install))
    if not path:
        return [miss("home not readable: no register known for %s (prj.py install)" % install)]
    if depth >= MAX_DEPTH:
        return [miss("references across installs go deeper than %d" % MAX_DEPTH)]
    try:
        their, their_path = load(path)
    except SystemExit as err:
        return [miss("home not readable: %s" % err)]
    if re.match(r"^PF\.?\s?\d+$", what, re.I) or (what and not re.search(r"\d", what)):
        try:
            tpf = find(their, what)
        except SystemExit as err:
            return [miss("home not readable: %s" % err)]
        mems = members_of(their, their_path, tpf, None, None, depth + 1)
        if entry.get("Only mine") == "Y":
            if not me:
                return [miss("only mine, but this portfolio has no Owner to match the teams against")]
            mems = [x for x in mems if any(n.casefold() == me.casefold() for n in x["team"])]
        for x in mems:
            x.update(home_mark=x["mark"], home_records=rel_path(their_path, tpf.get("Records")),
                     ref="%s#%s" % (install, x["ref"]), mark=entry.get("Mark"), since=entry.get("Since"),
                     source="another install (%s)" % label(tpf), area=entry.get("Area") or x.get("area"),
                     urgency=entry.get("Urgency"), importance=entry.get("Importance"))
        return mems
    hit = re.match(r"^[A-Za-z]*\.?\s?0*(\d+)$", what)
    if not hit:
        return [miss("%r is not a portfolio or a project in %s" % (what, install))]
    ref = "P.%d" % int(hit.group(1))
    x = resolve({"Ref": ref, "Mark": entry.get("Mark")}, their, their_path, depth=depth + 1)
    planning = [pf for pf in their.get(COLLECTION) or [] if (in_force(pf, None).get(ref) or {}).get("Mark") == PLANNED]
    x.update(home_mark=(in_force(planning[0], None)[ref].get("Mark") if planning else None),
             home_records=x["records"] or (rel_path(their_path, planning[0].get("Records")) if planning else None),
             ref="%s#%s" % (install, what), mark=entry.get("Mark"), since=entry.get("Since"),
             source="another install", area=entry.get("Area") or x.get("area"),
             urgency=entry.get("Urgency"), importance=entry.get("Importance"))
    return [x]


def resolve(entry, data, register_path, projects=None, depth=0):
    """One member: where it lives, what it holds, and whether it was reached."""
    m = _blank(entry)
    ref = m["ref"]
    projects = projects if projects is not None else {
        p.get("ID"): p for p in data.get("projects") or []}

    if elsewhere(entry):
        m["source"] = "another install"
        m["name"] = entry.get("Ref")
        m["folder"] = rel_path(register_path, entry["Folder"])
    elif ref.startswith("P."):
        row = projects.get(int(ref[2:]))
        m["source"] = "this register"
        if not row:
            m["reason"] = "no %s in the Project Register" % ref
            return m
        m["name"] = "P%s %s" % (row["ID"], row.get("Name", ""))
        m["status"] = row.get("Status")
        m["area"] = row.get("Primary Area")
        if row.get("Status") == HANDED_OVER and row.get("Home"):
            # Its registers moved with it: read through its home, so the
            # sprints planned here before the handover still read.
            homes = foreign({"Ref": row["Home"], "Mark": entry.get("Mark")}, data, register_path, depth=depth)
            if not homes:
                m["reason"] = "home %s holds nothing that is yours" % row["Home"]
                return m
            home = homes[0]
            keep = {k: m[k] for k in ("ref", "code", "name", "mark", "since", "status", "area")}
            home.update(keep, home=row["Home"], source="home %s" % row["Home"])
            return home
        m["controller"] = row.get("Controller") or "me"
        m["trusted"] = row.get("Trusted") == "Y"
        folder = (row.get("Folder") or "").strip()
        if not folder:
            m["reason"] = "no Folder in its row"
            return m
        m["folder"] = os.path.normpath(os.path.join(map_root(data, register_path), folder))
        if row.get("Tools"):
            m["tools"] = os.path.normpath(os.path.join(m["folder"], row["Tools"]))
    else:
        m["reason"] = "%r is not a P.XX or a reference to another install" % entry.get("Ref")
        return m

    if not os.path.isdir(m["folder"]):
        moved = _renamed(m["folder"])
        m["reason"] = "folder not found: %s%s" % (
            m["folder"], " (renamed? %s is beside it)" % moved if moved else "")
        return m
    m["prjmgm"] = management_folder(m["folder"])
    try:
        m["registers"] = registers_in(m["prjmgm"]) if m["prjmgm"] else registers_in(m["folder"], deep=True)
    except OSError as err:
        m["reason"] = "folder not readable: %s" % err
        return m
    m["reads"] = {w: reading(m, w) for w in m["registers"]["wbs"]}
    m["team"] = _team([w for w in m["registers"]["wbs"] if m["reads"][w]["step"] != UNREAD])
    m["records"] = own_records(m["prjmgm"])
    m["reached"] = True
    return m


def own_records(prjmgm):
    """The project's own sprint records folder, when it holds a record: the
    project pack creates the folder empty, so an empty one plans nothing."""
    if not prjmgm or not os.path.isdir(prjmgm):
        return None
    for name in sorted(os.listdir(prjmgm)):
        path = os.path.join(prjmgm, name)
        if OWN_RECORDS.match(name) and os.path.isdir(path) and any(
                f.lower().endswith(".md") for f in os.listdir(path)):
            return path
    return None


def members(portfolio, sprint=None, register=None, marks=None):
    """(portfolio row, [member]) for the portfolio named, at `sprint`.

    `marks` keeps only the members with those marks (planned here, say)."""
    data, path = load(register)
    pf = find(data, portfolio)
    return pf, members_of(data, path, pf, sprint, marks)


def members_of(data, register_path, pf, sprint=None, marks=None, depth=0):
    projects = {p.get("ID"): p for p in data.get("projects") or []}
    out = []
    for ref, entry in sorted(in_force(pf, sprint).items(), key=lambda kv: _order(kv[0])):
        if marks and entry.get("Mark") not in marks:
            continue
        out.extend(resolve_all(entry, data, register_path, projects, pf.get("Owner"), depth))
    return out


def locate(text, register=None):
    """Where an old reference points now: `P12 76` or `P12#77`, through the
    project's home when it was handed over. Nothing is renumbered."""
    hit = ROW_REF.match(text or "")
    if not hit:
        raise SystemExit("%r is not a row reference like P12 76 or P12#77." % text)
    data, path = load(register)
    ref, rid = normal_ref(hit.group(1).replace(" ", "")), int(hit.group(2))
    m = resolve_all({"Ref": ref, "Mark": WATCHED}, data, path)[0]
    out = {"ref": text.strip(), "project": m["name"], "via": m.get("home") or "this register",
           "reached": m["reached"], "reason": m["reason"], "wbs": None, "row": rid, "title": None, "status": None}
    for w in m["registers"]["wbs"]:
        try:
            with io.open(w, encoding="utf-8") as fh:
                rows = json.load(fh).get("items") or []
        except (OSError, ValueError):
            continue
        row = next((r for r in rows if str(r.get("ID")) == str(rid)), None)
        if row:
            out.update(wbs=w, title=row.get("Title"), status=row.get("Status"))
            break
    if m["reached"] and not out["wbs"]:
        out["reason"] = "no row %d in its WBS" % rid
    return out


def _order(ref):
    m = re.match(r"^P\.(\d+)$", ref)
    return (0 if m else 1, int(m.group(1)) if m else 0, ref)


def own_planning(member):
    """Does the member plan itself? Its own sprint records, or its own tools."""
    return bool(member.get("records") or member.get("tools"))


# --- for the tools that read a portfolio -------------------------------------------

def wbs_paths(mems, own=False):
    """The members' WBS registers this reader can open. With `own`, also those
    only their own (trusted) tool can read - for a caller that runs that tool."""
    out = []
    for m in mems:
        if not m["reached"]:
            continue
        for p in m["registers"]["wbs"]:
            r = (m.get("reads") or {}).get(p) or {"step": READER, "format": 1}
            if r["step"] == READER or (r["step"] == OWN_TOOL and (own or r["format"] <= known_format())):
                out.append(p)
    return out


def reads_of(mems):
    """{normcased realpath: reading} for every member's WBS register."""
    return {os.path.normcase(os.path.realpath(p)): r for m in mems for p, r in (m.get("reads") or {}).items()}


def reach(mems, kind="wbs"):
    """(read, expected, missed, without): `expected` counts a member not reached
    as one register, since it may hold one; a member reached with none is not a
    miss; a register written in a format nobody here can read is a miss."""
    unread = [(m, p) for m in mems if m["reached"] and kind == "wbs"
              for p, r in (m.get("reads") or {}).items() if r["step"] == UNREAD]
    have = sum(len(m["registers"][kind]) for m in mems if m["reached"]) - len(unread)
    missed = [m for m in mems if not m["reached"]] + [
        dict(m, reason="%s %s" % (os.path.basename(p), m["reads"][p]["reason"])) for m, p in unread]
    without = [m for m in mems if m["reached"] and not m["registers"][kind]]
    return have, have + len(missed), missed, without


def reach_lines(pf, mems, sprint=None, kind="wbs"):
    have, expected, missed, without = reach(mems, kind)
    name = {"wbs": "WBS", "raid": "RAID", "stakeholders": "Stakeholder"}[kind]
    own = sum(1 for m in mems for r in (m.get("reads") or {}).values() if r["step"] == OWN_TOOL) if kind == "wbs" else 0
    lines = ["Portfolio %s%s: read %d of %d %s registers, from %d member(s)%s%s."
             % (label(pf), ", " + sprint if sprint else "", have, expected, name, len(mems),
                "; %d with no %s" % (len(without), name) if without else "",
                "; %d through its own tools" % own if own else "")]
    for m in missed:
        lines.append("  not read: %s - %s" % (m["name"], m["reason"]))
    return lines


def for_command(portfolio, sprint=None, register=None, marks=(PLANNED,), json_out=False, kind="wbs"):
    """What a `--portfolio` flag runs: the members, with the reach line printed
    first (to stderr when the command's stdout is JSON)."""
    pf, mems = members(portfolio, sprint, register, marks)
    stream = sys.stderr if json_out else sys.stdout
    for line in reach_lines(pf, mems, sprint, kind):
        print(line, file=stream)
    if not json_out:
        print("", file=stream)
    return pf, mems


def records_dir(pf, register=None):
    _data, path = load(register)
    return rel_path(path, pf.get("Records"))


def current_sprint(pf, register_path, on=None):
    """The sprint running on `on` (default today) in the portfolio's calendar."""
    import datetime as dt
    on = on or dt.date.today().isoformat()
    for s in conventions_sprints(pf, register_path):
        if (s.get("Starts") or "") <= on <= (s.get("Ends") or ""):
            return s.get("Sprint")
    return None


def conventions_sprints(pf, register_path):
    path = rel_path(register_path, pf.get("Conventions"))
    if not path or not os.path.isfile(path):
        return []
    try:
        with io.open(path, encoding="utf-8") as fh:
            return json.load(fh).get("sprints") or []
    except (OSError, ValueError):
        return []


# --- the rules -----------------------------------------------------------------------

def register_findings(data, register_path=None):
    """[(severity, message)] for the portfolios as stored: `prj.py check` runs it."""
    out = []
    pfs = data.get(COLLECTION) or []
    marks = vocab(data, "mark", MARKS)
    levels = vocab(data, "goal_levels", GOAL_LEVELS)
    projects = {p.get("ID"): p for p in data.get("projects") or []}
    ids, names = set(), {}
    for pf in pfs:
        tag = "PF.%s" % pf.get("ID")
        if not isinstance(pf.get("ID"), int):
            out.append(("error", "%s: ID must be an integer" % tag))
        elif pf["ID"] in ids:
            out.append(("error", "%s: duplicate portfolio ID" % tag))
        ids.add(pf.get("ID"))
        name = str(pf.get("Name") or "").strip()
        if not name:
            out.append(("error", "%s: no Name" % tag))
        elif name.casefold() in names:
            out.append(("error", "%s: Name %r is already %s's - a portfolio's name is unique"
                        % (tag, name, names[name.casefold()])))
        names.setdefault(name.casefold(), tag)
        if pf.get("Goal levels") not in levels:
            out.append(("error", "%s: Goal levels %r is not one of %s" % (tag, pf.get("Goal levels"), ", ".join(levels))))
        people = [str(x).casefold() for x in pf.get("Members") or []]
        if not people:
            out.append(("warning", "%s: no Members - nobody can read it" % tag))
        if pf.get("Owner") and str(pf["Owner"]).casefold() not in people:
            out.append(("warning", "%s: its Owner %s is not one of its Members" % (tag, pf["Owner"])))
        for field in ("Conventions", "Records"):
            p = rel_path(register_path, pf.get(field)) if register_path else None
            if not pf.get(field):
                out.append(("warning", "%s: no %s" % (tag, field)))
            elif p and not os.path.exists(p):
                out.append(("error", "%s: %s not found: %s" % (tag, field, pf[field])))
        for e in pf.get("Projects") or []:
            ref = normal_ref(e.get("Ref"))
            if e.get("Mark") not in marks:
                out.append(("error", "%s: %s's Mark %r is not one of %s" % (tag, ref, e.get("Mark"), ", ".join(marks))))
            for f in ("Since", "Until"):
                if e.get(f) and not SPRINT.match(str(e[f])):
                    out.append(("error", "%s: %s's %s %r is not a sprint ID" % (tag, ref, f, e[f])))
            if elsewhere(e):
                continue
            if ref.startswith("P."):
                if int(ref[2:]) not in projects:
                    out.append(("error", "%s: %s is not in the Project Register" % (tag, ref)))
            else:
                out.append(("error", "%s: %r is not a P.XX or a reference to another install" % (tag, e.get("Ref"))))
    for sev, msg in planned_twice(pfs) + unexplained_marks(pfs) + elsewhere_marks(pfs):
        out.append((sev, msg))
    for name, path in installs(data, register_path).items() if register_path else []:
        if not os.path.isfile(path):
            out.append(("warning", "install %s: no Project Register at %s" % (name, path)))
    for row in projects.values():
        if row.get("Home") and "#" not in str(row["Home"]):
            out.append(("error", "P%s: Home %r is not a reference into another install (Alpha#7)" % (row.get("ID"), row["Home"])))
        if row.get("Status") == "Handed over" and not row.get("Home"):
            out.append(("error", "P%s: Handed over with no Home" % row.get("ID")))
        elif row.get("Home") and row.get("Status") != "Handed over":
            out.append(("warning", "P%s: a Home, but its status is %s" % (row.get("ID"), row.get("Status"))))
        if row.get("Trusted") not in (None, "", "Y"):
            out.append(("error", "P%s: Trusted is Y or blank, not %r" % (row.get("ID"), row["Trusted"])))
    return out


def _show_key(k):
    return "the start" if k == (-1,) else "S%d.Q%d.%d" % k[:3] if len(k) >= 3 and isinstance(k[0], int) and k[0] < 9999 else str(k[-1])


def planned_twice(pfs, sprint=None):
    """A project planned here in two portfolios over the same sprints."""
    out, spans = [], []
    for pf in pfs:
        for ref, ivs in intervals(pf).items():
            for lo, hi, mark in ivs:
                if mark == PLANNED:
                    spans.append((ref, pf, lo, hi))
    for i, (ref, a, lo1, hi1) in enumerate(spans):
        for ref2, b, lo2, hi2 in spans[i + 1:]:
            if ref2 != ref or a is b:
                continue
            ends = [h for h in (hi1, hi2) if h is not None]
            lo, hi = max(lo1, lo2), (min(ends) if ends else None)
            if hi is not None and lo >= hi:
                continue
            if sprint and not (lo <= sprint_key(sprint) and (hi is None or sprint_key(sprint) < hi)):
                continue
            out.append(("error", "%s is planned here in both %s and %s from %s - plan it in one; "
                                 "the other watches it" % (ref, label(a), label(b), _show_key(lo))))
    return out


def unexplained_marks(pfs):
    """A change of mark with no reason in the portfolio's log."""
    out = []
    for pf in pfs:
        log = pf.get("Log") or []
        for ref, entries in history(pf).items():
            for prev, cur in zip(entries, entries[1:]):
                if prev.get("Mark") == cur.get("Mark"):
                    continue
                why = [x for x in log if normal_ref(x.get("Ref")) == ref and x.get("Since") == cur.get("Since")
                       and str(x.get("Reason") or "").strip()]
                if not why:
                    out.append(("error", "%s: %s went from %s to %s from %s with no reason in the log"
                                % (label(pf), ref, prev.get("Mark"), cur.get("Mark"), cur.get("Since") or "the start")))
    return out


def elsewhere_marks(pfs):
    """A member from another install is planned by its own team, so it is watched."""
    return [("error", "%s: %s is from another install, so it is watched, not %s"
             % (label(pf), e.get("Ref"), e.get("Mark")))
            for pf in pfs for e in pf.get("Projects") or [] if elsewhere(e) and e.get("Mark") != WATCHED]


def check(data, register_path, pf, sprint):
    """[(severity, message)]: the rules at one sprint, on what is on disk now."""
    mine = lambda msg: (msg.startswith("PF.%s:" % pf.get("ID")) or label(pf) in msg
                        or not msg.startswith("PF."))
    out = [f for f in register_findings(data, register_path)
           if mine(f[1]) and "planned here in both" not in f[1]]
    out += planned_twice(data.get(COLLECTION) or [], sprint)
    mems = members_of(data, register_path, pf, sprint)
    people = {str(x).casefold() for x in pf.get("Members") or []}
    window = {s.get("Sprint"): (s.get("Starts"), s.get("Ends")) for s in conventions_sprints(pf, register_path)}
    if not window:
        out.append(("warning", "%s: no sprint calendar from its Conventions, so calendars were not compared" % label(pf)))
    elif sprint not in window:
        out.append(("error", "%s: %s is not in its calendar (%s)" % (label(pf), sprint, pf.get("Conventions"))))
    for m in mems:
        if not m["reached"]:
            out.append(("warning", "%s: not read - %s" % (m["name"], m["reason"])))
            continue
        if m.get("home") and m["mark"] != WATCHED:
            row = next((p for p in data.get("projects") or [] if "P.%s" % p.get("ID") == m["ref"]), {})
            starts = (window.get(sprint) or (None,))[0]
            if not starts or not row.get("Home Since") or row["Home Since"] <= starts:
                out.append(("error", "%s: handed over to %s, so its team plans it there - mark it watched"
                            % (m["name"], m["home"])))
        if m["mark"] != PLANNED:
            continue
        for person in m["team"]:
            if person.casefold() not in people:
                out.append(("error", "%s: %s is on its team but not a member of %s - give them access, "
                                     "or mark it plans itself" % (m["name"], person, label(pf))))
        if window and sprint in window:
            for path in m["registers"]["wbs"]:
                try:
                    with io.open(path, encoding="utf-8") as fh:
                        cal = {s.get("Sprint"): (s.get("Starts"), s.get("Ends")) for s in json.load(fh).get("sprints") or []}
                except (OSError, ValueError):
                    continue
                if cal.get(sprint) != window[sprint]:
                    out.append(("error", "%s: its calendar has %s as %s, the portfolio's as %s - "
                                         "plan it on its own, or reimport its calendar"
                                % (m["name"], sprint, "%s -> %s" % cal[sprint] if sprint in cal else "missing",
                                   "%s -> %s" % window[sprint])))
    return out


# --- CLI -------------------------------------------------------------------------------

def cmd_show(args):
    data, path = load(args.register)
    pf = find(data, args.portfolio)
    sprint = args.sprint or current_sprint(pf, path)
    mems = members_of(data, path, pf, sprint)
    if args.json:
        print(json.dumps({"portfolio": {k: pf.get(k) for k in FIELDS if k not in ("Projects", "Log")},
                          "sprint": sprint, "members": mems,
                          "reach": dict(zip(("read", "expected"), reach(mems)[:2]))},
                         indent=2, ensure_ascii=False))
        return 0
    print("%s - owner %s, members %s, goals at %s level"
          % (label(pf), pf.get("Owner") or "-", ", ".join(pf.get("Members") or []) or "-", pf.get("Goal levels")))
    for line in reach_lines(pf, mems, sprint):
        print(line)
    print("")
    for m in mems:
        regs = ", ".join("%s %d" % (k.upper() if k != "stakeholders" else "Stk", len(v))
                         for k, v in m["registers"].items() if v) or ("no registers" if m["reached"] else "")
        steps = sorted({r["step"] for r in (m.get("reads") or {}).values()} - {READER})
        if steps:
            regs += " (WBS: %s)" % ", ".join(steps)
        print("  %-12s %-34s %-13s %-22s %s%s" % (
            m["ref"], (m["name"] or "")[:34], m["mark"], (m["source"] or "")[:22],
            regs if m["reached"] else "NOT READ: " + m["reason"],
            "  (%s there)" % m["home_mark"] if m.get("home_mark") else ""))
    return 0


def cmd_check(args):
    data, path = load(args.register)
    pf = find(data, args.portfolio)
    sprint = args.sprint or current_sprint(pf, path)
    if not sprint:
        sys.exit("No sprint runs today in %s's calendar: pass --sprint." % label(pf))
    findings = check(data, path, pf, sprint)
    for sev, msg in findings:
        print("  %-7s %s" % ("ERROR" if sev == "error" else "warning", msg))
    errors = sum(1 for f in findings if f[0] == "error")
    print("\n  %s, %s: %d error(s), %d warning(s)" % (label(pf), sprint, errors, len(findings) - errors))
    return 1 if errors else 0


def cmd_locate(args):
    out = locate(args.ref, args.register)
    if out["wbs"]:
        print("%s -> %s, row %s: %s [%s]%s" % (out["ref"], out["project"], out["row"], out["title"], out["status"],
                                              "" if out["via"] == "this register" else " - via its home, %s" % out["via"]))
        print("  %s" % out["wbs"])
        return 0
    print("%s -> %s: not read - %s" % (out["ref"], out["project"], out["reason"]))
    return 1


def main():
    try:
        sys.stdout.reconfigure(errors="replace")
    except AttributeError:
        pass
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command")
    for name, func, helptext in (("show", cmd_show, "the members, how each was reached, and the counts"),
                                 ("check", cmd_check, "the portfolio's rules at one sprint")):
        s = sub.add_parser(name, help=helptext)
        s.add_argument("portfolio", help="its name, or PF.<n>")
        s.add_argument("--sprint", help="default: the sprint running today in its calendar")
        s.add_argument("--register", help="the Project Register (default: %s, else the nearest above this folder)" % ENV)
        if name == "show":
            s.add_argument("--json", action="store_true")
        s.set_defaults(func=func)
    s = sub.add_parser("locate", help="where an old reference (P12 76, P12#77) points now")
    s.add_argument("ref")
    s.add_argument("--register", help="the Project Register (default: %s, else the nearest above this folder)" % ENV)
    s.set_defaults(func=cmd_locate)
    args = p.parse_args()
    if not getattr(args, "command", None):
        p.print_help()
        return 1
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
