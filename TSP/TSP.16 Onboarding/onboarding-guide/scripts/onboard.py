# -*- coding: utf-8 -*-
"""The project's onboarding guide, in two editions (TSP.16 Onboarding).

    python onboard.py guide <project folder> [--records <sprint records>] [--register <Project Register>] [--as-of YYYY-MM-DD]
    python onboard.py show  <project folder>          # the record it would write, as JSON

Gathers a record from the project's own files - its brief, its registers (found
by meta.kind), the tools installed (each tool's tool.lock.json), the artifact register's
folder descriptions, the stakeholder register, the sprint calendar and the
portfolios the Project Register lists the project in - and renders the team guide and the executive overview from it, into the project's
onboarding folder. Generated, never written: regenerating is how the guide
stays true. A tool not installed is a section left out or said plainly, never a
failure.

Only what changes when a tool, the brief or the team changes goes in: the
sprint's pattern, never the running sprint, its goals or this sprint's board.
The guide says where the current state is instead.

Standard library only. Reads, where installed beside it: project-definition-
manager (the brief), status-board-manager (how its boards are named), and the
project-portfolio-manager installed with the Project Register (its portfolios).
"""
import argparse
import glob
import importlib.util
import io
import json
import os
import re
import sys
from datetime import date, datetime

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import render as G                                              # noqa: E402

LOCK_NAME = "tool.lock.json"
REPORTS_DIR = re.compile(r"^(\d+[.\s]\s*)?Reports$")
ONBOARDING_DIR = re.compile(r"^(\d+[.\s]\s*)?Onboarding$")
EXECUTION_DIR = re.compile(r"^(\d+[.\s]\s*)?Execution$")
GUIDE = "Guide"
SPRINT_FILE = re.compile(r"^S\d{2}\.Q\d\.\d+\.md$")
SKIP = ("PreviousV", "Archive", "AuxMat")
REGISTER_ENV = "AKOS_PROJECT_REGISTER"
TOOL_SKIP = SKIP + (".git", "Sprints", "Reports", "Onboarding", "node_modules", "__pycache__")


def optional_sibling(skill):
    skills = os.path.dirname(os.path.dirname(HERE))
    for path in [os.path.join(skills, skill)] + sorted(glob.glob(os.path.join(skills, "..", "*", skill))):
        if os.path.isdir(path):
            return os.path.abspath(path)
    return None


def module(skill, name):
    folder = optional_sibling(skill)
    if not folder:
        return None
    scripts = os.path.join(folder, "scripts")
    if scripts not in sys.path:
        sys.path.append(scripts)
    try:
        return __import__(name)
    except (ImportError, SystemExit):
        return None


# ─── Finding things ──────────────────────────────────────────────────────────

def load_json(path):
    try:
        with io.open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def kinds(folder):
    """{meta.kind: [paths]} for every JSON under the folder, reports and
    archives left out."""
    out = {}
    for root, dirs, files in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in SKIP and not REPORTS_DIR.match(d) and not ONBOARDING_DIR.match(d))
        for name in sorted(files):
            if name.endswith(".json") and name != LOCK_NAME:
                data = load_json(os.path.join(root, name))
                meta = data.get("meta") if isinstance(data, dict) else None
                if isinstance(meta, dict) and meta.get("kind"):
                    out.setdefault(meta["kind"], []).append(os.path.join(root, name))
    return out


def reports_root(folder):
    for name in sorted(os.listdir(folder)):
        if REPORTS_DIR.match(name) and os.path.isdir(os.path.join(folder, name)):
            return os.path.join(folder, name)
    return os.path.join(folder, "Reports")


def onboarding_root(folder):
    """The project's onboarding folder: one named Onboarding, numbered or not,
    as the artifact register names it; else Onboarding/."""
    for name in sorted(os.listdir(folder)):
        if ONBOARDING_DIR.match(name) and os.path.isdir(os.path.join(folder, name)):
            return os.path.join(folder, name)
    return os.path.join(folder, "Onboarding")


def execution(project, wbs_path, wbs):
    """Where each piece of work keeps its trail: the backlog's declared
    meta.execution, else an Execution folder beside the planning folder or in
    it, else the standard name."""
    ex = ((wbs or {}).get("meta") or {}).get("execution") or {}
    path = None
    if ex.get("folder") and wbs_path:
        path = os.path.normpath(os.path.join(os.path.dirname(wbs_path), ex["folder"]))
    else:
        for root in (os.path.dirname(os.path.abspath(project)), project):
            hit = next((n for n in sorted(os.listdir(root)) if EXECUTION_DIR.match(n) and os.path.isdir(os.path.join(root, n))), None)
            if hit:
                path = os.path.join(root, hit)
                break
    return {"folder": os.path.basename(path) if path else "1. Execution", "found": bool(path and os.path.isdir(path)),
            "inputs": ex.get("inputs") or "Inputs", "deliverables": ex.get("deliverables") or "Deliverables", "declared": bool(ex)}


def work_sizes(project):
    """The size table from Work Management's sizes guideline, where it is installed
    (at the project root for the team, or beside this skill): [[size, typical
    work, what to expect]]. The guide shows it; the guidelines own it."""
    # The default places first; then wherever its tool's lock says it is; then
    # beside this skill.
    here = os.path.abspath(project)
    candidates = [os.path.join(base, ".agents", "skills", "work-manager") for base in (here, os.path.dirname(here))]
    for root, lock in tool_locks(project):
        part = (lock.get("parts") or {}).get("work-manager") or {}
        if part.get("path"):
            candidates.append(os.path.normpath(os.path.join(root, part["path"].replace("/", os.sep))))
    candidates.append(optional_sibling("work-manager"))
    for skill in candidates:
        path = os.path.join(skill, "references", "sizes.md") if skill else None
        if path and os.path.isfile(path):
            rows = []
            for line in io.open(path, encoding="utf-8"):
                cells = [c.strip() for c in line.strip().strip("|").split("|")]
                if line.startswith("|") and len(cells) == 3 and cells[0] in ("Small", "Medium", "Large"):
                    rows.append(cells)
            return rows
    return []


def find_records(folder):
    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in SKIP]
        if any(SPRINT_FILE.match(f) for f in files):
            return root
    return None


def project_top(folder):
    """The project around a folder: above the planning folder when given it,
    else the folder itself. Never the folder that holds the project."""
    here = os.path.abspath(folder)
    return os.path.dirname(here) if re.search(r"PrjMgm$", os.path.basename(here), re.I) else here


def tool_locks(folder):
    """Every tool's lock in the project, walking down from its top only:
    [(the lock's folder, the lock)]. Each lock records its parts by their path
    from that folder."""
    out = []
    for root, dirs, files in os.walk(project_top(folder)):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in SKIP]
        if LOCK_NAME in files:
            data = load_json(os.path.join(root, LOCK_NAME))
            if data:
                out.append((root, data))
    return out


def installed(folder):
    """The skills installed for this project: its tools' locks, else the skills beside this one."""
    locks = tool_locks(folder)
    if locks:
        return sorted(k for _, lock in locks for k in (lock.get("parts") or {}) if k not in ("TD", "_shared"))
    skills = os.path.dirname(os.path.dirname(HERE))
    return sorted(n for n in os.listdir(skills) if os.path.isfile(os.path.join(skills, n, "SKILL.md")))


def project_register(project, register=None):
    """The Project Register that may list this project, found the way every
    portfolio command finds it (TSP.19): the one named, else AKOS_PROJECT_REGISTER,
    else the nearest at or above the project, in each folder or the folders just
    below it. None when there is none."""
    named = register or os.environ.get(REGISTER_ENV)
    if named:
        return os.path.abspath(named) if os.path.isfile(named) else None
    here = project_top(project)
    while True:
        try:
            names = sorted(os.listdir(here))
        except OSError:
            names = []
        spots = [here] + [os.path.join(here, n) for n in names
                          if not n.startswith(".") and n not in SKIP and os.path.isdir(os.path.join(here, n))]
        for spot in spots:
            try:
                files = sorted(os.listdir(spot))
            except OSError:
                continue
            for f in files:
                path = os.path.join(spot, f)
                if f.lower().endswith(".json") and "project register" in f.lower() and \
                        ((load_json(path) or {}).get("meta") or {}).get("kind") == "project-register":
                    return path
        parent = os.path.dirname(here)
        if parent == here:
            return None
        here = parent


def portfolio_reader(register):
    """portfolio.py from the tools installed with the register, since a register
    is read through its own tools; else the one installed beside this skill."""
    for root, dirs, files in os.walk(os.path.dirname(register)):
        dirs[:] = sorted(d for d in dirs if d not in TOOL_SKIP)    # skills sit in .agents/ too
        if "portfolio.py" in files and "prj.py" in files:
            spec = importlib.util.spec_from_file_location("onboard_portfolio", os.path.join(root, "portfolio.py"))
            mod = importlib.util.module_from_spec(spec)
            try:
                spec.loader.exec_module(mod)
                return mod
            except (ImportError, SystemExit):
                break
    return module("project-portfolio-manager", "portfolio")


def portfolios(project, as_of, register=None):
    """The portfolios the Project Register lists the project in, as of the
    guide's date: each one's name, the project's mark in it and the portfolio's
    sprint records. [] when there is no register, or it lists no such project."""
    reg = project_register(project, register)
    PF = portfolio_reader(reg) if reg else None
    if not PF:
        return []
    try:
        data, reg = PF.load(reg)
    except SystemExit:
        return []
    hit = PF.project_of(os.path.join(project_top(project), GUIDE), reg)
    if not hit:
        return []
    out = []
    for pf in data.get(PF.COLLECTION) or []:
        entry = PF.in_force(pf, PF.current_sprint(pf, reg, as_of.isoformat())).get(hit[0])
        if entry:
            out.append({"name": pf.get("Name"), "label": PF.label(pf), "mark": entry.get("Mark"),
                        "records": PF.rel_path(reg, pf.get("Records")), "project": hit[0]})
    return out


def rows(data, coll):
    return [r for r in (data or {}).get(coll, []) if isinstance(r, dict)]


def active(r):
    return (r.get("Status") or "Active").strip() in ("", "Active")


def first_sentence(text):
    m = re.match(r"(.+?[.;:])(\s|$)", (text or "").strip())
    return (m.group(1) if m else (text or "")).rstrip(".;:")[:110]


def md_sections(text):
    out, cur = {}, None
    for line in text.split("\n"):
        if line.startswith("## "):
            cur = line[3:].strip()
            out[cur] = []
        elif cur:
            out[cur].append(line)
    return {k: "\n".join(v).strip() for k, v in out.items()}


# ─── The record ──────────────────────────────────────────────────────────────

def gather(project, as_of, records=None, register=None):
    found = kinds(project)
    skills = installed(project)

    def rel(p):
        if not p:
            return None
        try:
            return os.path.relpath(p, project).replace(os.sep, "/")
        except ValueError:                              # another drive
            return p.replace(os.sep, "/")
    wbs_path = (found.get("wbs-register") or [None])[0]
    wbs = load_json(wbs_path) if wbs_path else None
    scope = ((wbs or {}).get("meta") or {}).get("scope") or os.path.basename(os.path.abspath(project))
    # A project a portfolio plans keeps no records of its own: they are the portfolio's.
    pfs = portfolios(project, as_of, register)
    planned = next((p for p in pfs if p["mark"] == "planned here" and p["records"]), None)
    records = records or find_records(project) or (planned["records"] if planned else None)

    # The sprint's pattern, never the running sprint: its length and the
    # weekday it starts on, from the sprint running on as_of, else the latest.
    cadence = None
    cal = rows(wbs, "sprints") or rows(load_json((found.get("agile-conventions") or [""])[0]) if found.get("agile-conventions") else None, "sprints")
    cal = [s for s in cal if s.get("Starts") and s.get("Ends")]
    iso = as_of.isoformat()
    win = next((s for s in cal if s["Starts"] <= iso <= s["Ends"]), None) or (max(cal, key=lambda s: s["Starts"]) if cal else None)
    if win:
        start, end = date.fromisoformat(win["Starts"]), date.fromisoformat(win["Ends"])
        cadence = {"days": (end - start).days + 1, "starts": start.strftime("%A")}

    brief, bpath = None, None
    B = module("project-definition-manager", "brief")
    if B:
        bpath = B.find(project) or B.resolve(project)
        if bpath:
            text = io.open(bpath, encoding="utf-8").read()
            parts, secs = B.parse(text), md_sections(text)
            brief = {"statement": parts["statement"], "outcome": parts["outcome"], "done_when": parts["done_when"],
                     "stop_if": parts["stop_if"], "serves": parts["serves"], "why": secs.get("Why") or None,
                     "measures": [r.get("Measure") for r in parts["rows"] if r.get("Measure")]}

    # How the boards are named, never this sprint's file: a new board each sprint.
    board_where = None
    if "status-board-manager" in skills and wbs_path:
        BD = module("status-board-manager", "board")
        name = BD.board_name(scope, "<sprint>") if BD and hasattr(BD, "board_name") else "Status Board %s <sprint>.xlsx" % scope
        board_where = ("%s/%s, one per sprint" % (os.path.dirname(rel(wbs_path)), name)).lstrip("/")

    stk_path = (found.get("stakeholder-register") or [None])[0]
    stk = load_json(stk_path) if stk_path else None
    people, comms, pm = {}, [], None
    if stk:
        ppl = [s for s in rows(stk, "stakeholders") if active(s)]
        groups = []
        for g in rows(stk, "groups"):
            members = [{"name": s.get("Name"), "role": s.get("Role") or ""} for s in ppl if g.get("ID") in (s.get("Groups") or [])]
            if active(g) and members:
                groups.append({"name": g.get("Name"), "members": members})
        loose = [{"name": s.get("Name"), "role": s.get("Role") or ""} for s in ppl if not s.get("Groups")]
        if loose:
            groups.append({"name": "Others", "members": loose})
        people = {"groups": groups}
        gname = {g.get("ID"): g.get("Name") for g in rows(stk, "groups")}
        by_id = {s.get("ID"): s for s in ppl}
        for c in rows(stk, "communications"):
            if active(c):
                aud = [gname.get(a) or (by_id.get(a) or {}).get("Role") or "" for a in (c.get("Audience") or [])]
                comms.append({"what": c.get("What"), "cadence": c.get("Cadence"), "audience": ", ".join(x for x in aud if x)})
        pm = next((s.get("Name") for s in ppl if "product manager" in (s.get("Role") or "").lower()), None)
    if not pm:
        for p in (found.get("raid-register") or []) + ([wbs_path] if wbs_path else []):
            pm = (((load_json(p) or {}).get("meta") or {}).get("settings") or {}).get("author")
            if pm:
                break

    art = (found.get("artifact-register") or [None])[0]
    about = {}
    if art:
        for a in rows(load_json(art), "artifacts"):
            if a.get("Type") == "Folder" and a.get("ID") is not None:
                about[str(a["ID"])] = first_sentence(a.get("Description"))
    folders = []
    for name in sorted(os.listdir(project)):
        if name.startswith((".", "~$")) or not os.path.isdir(os.path.join(project, name)) or name in SKIP:
            continue
        m = re.match(r"^0*(\d+)\.\s*", name)
        folders.append({"name": name, "about": about.get(m.group(1)) if m else None})

    where = {
        "project-definition-manager": rel(bpath) or "no brief yet",
        "wbs-manager": rel(wbs_path),
        "status-board-manager": board_where or "set up at each sprint's planning",
        "raid-manager": rel((found.get("raid-register") or [None])[0]),
        "sprint-facilitator": rel(records),
        "reporting": rel(reports_root(project)),
        "stakeholder-manager": rel(stk_path) or "no register yet",
        "weekly-review-facilitator": "the product manager's weekly records",
        "action-tracker-manager": "beside the work each tracker serves",
        "artifact-register": rel(art),
        "tsp-manager": rel((found.get("tsp-register") or [None])[0]),
    }
    order = ["status-board-manager", "project-definition-manager", "raid-manager", "reporting", "wbs-manager", "sprint-facilitator",
             "weekly-review-facilitator", "stakeholder-manager", "action-tracker-manager", "artifact-register", "tsp-manager"]
    tools = [{"skill": s, "where": where.get(s)} for s in order if s in skills]
    registers = [n for n, have in (("Brief", brief), ("Backlog", wbs), ("Team board", board_where), ("Risks and decisions", found.get("raid-register")),
                                   ("Sprint records", records)) if have]
    return {"kind": "onboarding-guide", "version": 1, "scope": scope, "as_of": as_of.isoformat(),
            "generated": datetime.now().isoformat(timespec="seconds"), "folder_name": os.path.basename(os.path.abspath(project)),
            "pm": pm, "brief": brief, "cadence": cadence, "status_tool": "board" if "status-board-manager" in skills else "agent",
            "ceremonies": {"planning": "sprint-facilitator" in skills, "closeout": "sprint-facilitator" in skills,
                                           "weekly": "weekly-review-facilitator" in skills, "daily": "daily-loop-facilitator" in skills},
            "tools": tools, "folders": folders, "folders_from": "artifact-register" if art else None,
            "people": people, "comms": comms, "registers": registers, "execution": execution(project, wbs_path, wbs),
            "portfolios": [dict(p, records=rel(p["records"])) for p in pfs],
            "sizes": work_sizes(project),
            "now": [n for n, have in (("this sprint's board", board_where), ("the sprint record", records),
                                      ("the latest status report", "reporting" in skills)) if have]}


def write(project, rec):
    out_dir = onboarding_root(project)
    os.makedirs(out_dir, exist_ok=True)
    base = os.path.join(out_dir, GUIDE)
    with io.open(base + ".json", "w", encoding="utf-8", newline="\n") as fh:
        json.dump(rec, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    exec_name = os.path.basename(base) + " (executive).html"
    pages = [(base + ".html", G.render_team(rec, exec_name)), (base + " (executive).html", G.render_exec(rec))]
    for path, text in pages:
        with io.open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
    return base


def cmd_guide(args):
    project = os.path.abspath(args.project)
    if not os.path.isdir(project):
        sys.exit("No folder at %s" % project)
    as_of = date.fromisoformat(args.as_of) if args.as_of else date.today()
    rec = gather(project, as_of, args.records, args.register)
    base = write(project, rec)
    print("Guide for %s (as of %s)" % (rec["scope"], rec["as_of"]))
    print("  brief: %s · sprints: %s · status: %s · %d tool(s) · people: %s"
          % ("yes" if rec["brief"] else "none yet", "%d days from a %s" % (rec["cadence"]["days"], rec["cadence"]["starts"]) if rec["cadence"] else "no calendar",
             "the team board" if rec["status_tool"] == "board" else "through the agent", len(rec["tools"]),
             "%d group(s)" % len(rec["people"].get("groups", [])) if rec["people"] else "no register"))
    for p in rec["portfolios"]:
        print("  portfolio: %s, %s" % (p["label"], p["mark"]))
    print("  Team:      %s.html\n  Executive: %s (executive).html" % (base, base))
    return 0


def cmd_show(args):
    project = os.path.abspath(args.project)
    as_of = date.fromisoformat(args.as_of) if args.as_of else date.today()
    print(json.dumps(gather(project, as_of, args.records, args.register), ensure_ascii=False, indent=1))
    return 0


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="The project's onboarding guide (TSP.16).")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn, hlp in (("guide", cmd_guide, "write the team guide and the executive overview"),
                          ("show", cmd_show, "print the record the guide is built from")):
        s = sub.add_parser(name, help=hlp)
        s.add_argument("project", help="the folder holding the project's brief and registers")
        s.add_argument("--records", help="the sprint records folder, when it is not found under the project")
        s.add_argument("--register", help="the Project Register; default: %s, else the nearest at or above the project" % REGISTER_ENV)
        s.add_argument("--as-of", metavar="YYYY-MM-DD")
        s.set_defaults(fn=fn)
    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
