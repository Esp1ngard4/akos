#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Smoke test for the Project Register and its portfolios (prj.py, portfolio.py),
on registers it builds itself.

    python smoke_test.py

Builds a scratch workspace in a temporary folder: a Project Register with four
projects - two under the register's project root, one kept in an unrelated
folder, one whose folder was renamed, one with no WBS - a sprint calendar
around today and a sprint record. Never touches a real register. One line per
check; exits 1 if any fails. Run it whenever portfolio.py, prj.py or derive.py
change.
"""
import glob
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import date, timedelta

HERE = os.path.dirname(os.path.realpath(__file__))
PRJ = os.path.join(HERE, "prj.py")
PORTFOLIO = os.path.join(HERE, "portfolio.py")
REFRESH = os.path.join(HERE, "refresh_prj.py")


def sibling(skill):
    skills = os.path.dirname(os.path.dirname(HERE))
    for path in [os.path.join(skills, skill)] + sorted(glob.glob(os.path.join(skills, "..", "*", skill))):
        if os.path.isdir(path):
            return os.path.abspath(path)
    sys.exit("%s is not installed beside this tool; the smoke test builds its WBS registers with it." % skill)


WBS_DIR = os.path.join(sibling("wbs-manager"), "scripts")

failed = []


def check(name, ok, detail=""):
    print("  %s  %s%s" % ("ok  " if ok else "FAIL", name, ("  - %s" % detail) if detail and not ok else ""))
    if not ok:
        failed.append(name)


def run(script, *args, cwd=None):
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    env.pop("AKOS_PROJECT_REGISTER", None)
    p = subprocess.run([sys.executable, script] + list(args), capture_output=True, text=True,
                       encoding="utf-8", env=env, cwd=cwd)
    return p.returncode, p.stdout + p.stderr


def jload(path):
    return json.load(io.open(path, encoding="utf-8"))


def jsave(path, data):
    io.open(path, "w", encoding="utf-8").write(json.dumps(data, indent=2, ensure_ascii=False))


def calendar():
    t = date.today()
    iso = lambda d: d.isoformat()
    return [{"Sprint": "S99.Q1.1", "Starts": iso(t - timedelta(days=28)), "Ends": iso(t - timedelta(days=15))},
            {"Sprint": "S99.Q1.2", "Starts": iso(t - timedelta(days=14)), "Ends": iso(t + timedelta(days=5))},
            {"Sprint": "S99.Q1.3", "Starts": iso(t + timedelta(days=6)), "Ends": iso(t + timedelta(days=19))}]


def wbs(folder, scope, team=("Ana",), items=None):
    os.makedirs(folder)
    path = os.path.join(folder, "WBS %s.json" % scope)
    subprocess.run([sys.executable, os.path.join(WBS_DIR, "create_wbs.py"), path, scope],
                   capture_output=True, check=True)
    data = jload(path)
    data["sprints"] = calendar()
    data["team"] = [{"Name": n} for n in team]
    data["items"] = items or []
    jsave(path, data)
    return path


def build(root):
    """The scratch workspace: (Project Register, conventions, records folder)."""
    pf = os.path.join(root, "Portfolio")
    os.makedirs(os.path.join(pf, "Sprints"))
    conv = os.path.join(pf, "Agile Conventions.json")
    jsave(conv, {"meta": {"kind": "agile-conventions", "version": 1, "scope": "smoke"}, "sprints": calendar()})
    io.open(os.path.join(pf, "Sprints", "S99.Q1.2.md"), "w", encoding="utf-8").write(
        "# Sprint S99.Q1.2\n\n### Committed items\n\n| Item | Effort |\n|---|---|\n| P1 1 Alpha's first | 2h |\n")

    story = lambda i, title, **kw: dict({"ID": i, "Title": title, "Type": "Story", "Class": "Product",
                                         "Nature": "Build", "Status": "Not Started",
                                         "Estimated Effort (h)": 2}, **kw)
    wbs(os.path.join(root, "Projects", "P1 Alpha", "PrjMgm"), "P1 Alpha",
        items=[story(1, "Alpha's first", **{"Sprint Planned": "S99.Q1.2"})])
    # In a folder unrelated to the others, and a numbered management folder.
    wbs(os.path.join(root, "Elsewhere", "Team B", "P2 Beta", "01. PrjMgm"), "P2 Beta")
    wbs(os.path.join(root, "Projects", "P3 Gamma renamed", "PrjMgm"), "P3 Gamma")
    os.makedirs(os.path.join(root, "Projects", "P4 Delta"))

    reg = os.path.join(pf, "Project Register.json")
    subprocess.run([sys.executable, os.path.join(HERE, "create_prj.py"), reg, "--map-root", "../Projects"],
                   capture_output=True, check=True)
    data = jload(reg)
    del data["portfolios"]                       # an older register, for migrate
    jsave(reg, data)
    for pid, name, folder in ((1, "Alpha", "P1 Alpha"),
                              (2, "Beta", os.path.join(root, "Elsewhere", "Team B", "P2 Beta").replace("\\", "/")),
                              (3, "Gamma", "P3 Gamma"), (4, "Delta", "P4 Delta")):
        code, out = run(PRJ, "add", reg, name, "--id", str(pid), "--primary-area", "Delivery",
                        "--folder", folder, "--task-project", "T%d" % pid)
        assert code == 0, out
    return reg, conv, os.path.join(pf, "Sprints")


def main():
    print("The Project Register: projects, portfolios, members and rules")
    root = tempfile.mkdtemp(prefix="prj-smoke-pf-")
    try:
        reg, conv, records = build(root)

        # The register: areas, the task project, the folders
        data = jload(reg)
        beta = [p for p in data["projects"] if p["ID"] == 2][0]
        check("a project's area and task project are stored as given",
              beta.get("Primary Area") == "Delivery" and beta.get("Task Project") == "T2", beta)
        code, out = run(PRJ, "set", reg, "--id", "2", "--other-areas", "Data, Platform", "--reason", "smoke")
        data = jload(reg)
        check("Other Areas is a list", [p for p in data["projects"] if p["ID"] == 2][0].get("Other Areas")
              == ["Data", "Platform"], out)
        code, out = run(PRJ, "list", reg, "--area", "platform")
        check("list --area finds a project by any of its areas", "Beta" in out and "Alpha" not in out, out)
        code, out = run(PRJ, "audit", reg)
        check("audit names a missing folder", "folder not found: P3 Gamma" in out, out)
        check("...and reads a folder kept outside the project root", "P2 " not in
              " ".join(l for l in out.splitlines() if "folder not found" in l), out)

        # The schema, migrate, a unique name
        code, out = run(PRJ, "portfolio", "add", reg, "Delivery")
        check("a register with no portfolios asks for migrate", code != 0 and "migrate" in out, out)
        code, out = run(PRJ, "migrate", reg, "--apply")
        data = jload(reg)
        check("migrate adds portfolios, the location fields and Handed over",
              "portfolios" in data and "Trusted" in data["meta"]["settings"]["fields"]["projects"]
              and "Handed over" in data["meta"]["settings"]["vocabularies"]["status"], out)
        code, out = run(PRJ, "portfolio", "add", reg, "Delivery", "--owner", "Ana", "--members", "Ana",
                        "--conventions", conv, "--records", records, "--reason", "smoke")
        check("a portfolio is added as PF.1", code == 0 and "PF.1 Delivery" in out, out)
        code, out = run(PRJ, "portfolio", "add", reg, "delivery", "--reason", "smoke")
        check("a second portfolio with the same name is refused", code != 0 and "unique" in out, out)
        for ref in ("P.1", "P.2", "P.3", "P.4"):
            code, out = run(PRJ, "portfolio", "member", reg, "--portfolio", "Delivery", "--ref", ref,
                            "--since", "start", "--reason", "smoke")
            if code:
                check("member %s added" % ref, False, out)
        check("a member with no planning of its own is proposed planned here",
              "proposed mark: planned here" in out, out)
        code, out = run(PRJ, "portfolio", "member", reg, "--portfolio", "Delivery", "--ref", "AF.6",
                        "--since", "start", "--reason", "smoke")
        check("a member is a project, not an area", code != 0 and "P.XX" in out, out)
        code, out = run(PRJ, "check", reg)
        check("prj.py check passes with the portfolio seeded", code == 0 and " 0 error(s)" in out, out)

        # show: who was read, and who was not, with the reason
        code, out = run(PORTFOLIO, "show", "Delivery", "--register", reg, "--sprint", "S99.Q1.2")
        check("show reads 2 of 3 WBS registers: a member with no WBS is not a miss",
              "read 2 of 3 WBS registers" in out and "1 with no WBS" in out, out)
        check("a project in an unrelated folder, with a numbered management folder, is read",
              "P2 Beta" in out and "NOT READ" not in [l for l in out.splitlines() if "P.2 " in l][0], out)
        check("a renamed folder is named, with the folder beside it",
              "folder not found" in out and "renamed? P3 Gamma renamed" in out, out)
        code, out = run(PORTFOLIO, "show", "Delivery", "--sprint", "S99.Q1.2", cwd=os.path.join(root, "Portfolio"))
        check("with no --register, the register at or above the folder is used", code == 0 and "PF.1 Delivery" in out, out)
        code, out = run(PORTFOLIO, "show", "Delivery", cwd=tempfile.gettempdir())
        check("...and none found is said, not guessed", code != 0 and "No Project Register found" in out, out)

        # The WBS tool across the portfolio: the reach line, the miss named, the run carried on
        WBS = os.path.join(WBS_DIR, "wbs.py")
        reach = "Portfolio PF.1 Delivery, S99.Q1.2: read 2 of 3 WBS registers"
        code, out = run(WBS, "metrics", "--sprint", "S99.Q1.2", "--portfolio", "Delivery", "--project-register", reg)
        check("wbs.py metrics --portfolio opens with the reach line, names the miss, and carries on",
              code == 0 and reach in out and "not read: P3 Gamma - folder not found" in out
              and "Committed" in out, out)
        code, out = run(WBS, "metrics", "--sprint", "S99.Q1.2", "--portfolio", "Delivery",
                        cwd=os.path.join(root, "Portfolio"))
        check("...and finds the Project Register from the portfolio's folder", code == 0 and reach in out, out)
        code, out = run(WBS, "metrics", "--sprint", "S99.Q1.2", "--json", "--portfolio", "Delivery",
                        "--project-register", reg)
        check("...with --json, the reach line goes to stderr and the figures still parse",
              code == 0 and reach in out and '"committed"' in out, out)
        code, out = run(WBS, "check", "--portfolio", "Delivery", "--project-register", reg)
        check("wbs.py check --portfolio checks each register", out.count(" item(s), ") == 2, out)
        for cmd in (["closeouts", "--sprint", "S99.Q1.2"], ["people", "--sprint", "S99.Q1.2"],
                    ["deliverables", "--sprint", "S99.Q1.2"]):
            code, out = run(WBS, *(cmd + ["--portfolio", "Delivery", "--project-register", reg]))
            check("wbs.py %s --portfolio reads the portfolio's registers" % cmd[0],
                  code == 0 and reach in out and "not read: P3 Gamma" in out, out)
        code, out = run(WBS, "metrics", "--sprint", "S99.Q1.2")
        check("...and a command given neither registers nor a portfolio says so",
              code != 0 and "--portfolio" in out, out)

        # pullins: a project outside the folder being checked is found through the portfolio
        w = jload(os.path.join(root, "Elsewhere", "Team B", "P2 Beta", "01. PrjMgm", "WBS P2 Beta.json"))
        w["items"].append({"ID": 1, "Title": "Beta's pull-in", "Type": "Story", "Status": "Implementing",
                           "Sprint Added": "S99.Q1.2", "Estimated Effort (h)": 1,
                           "Comments": "Pulled in; effect: displaces nothing."})
        jsave(os.path.join(root, "Elsewhere", "Team B", "P2 Beta", "01. PrjMgm", "WBS P2 Beta.json"), w)
        code, out = run(WBS, "pullins", "--sprint", "S99.Q1.2", "--root", os.path.join(root, "Projects"),
                        "--project-register", reg)
        check("wbs.py pullins finds a pull-in in a project outside the folder, when a portfolio names it",
              code == 0 and "Beta's pull-in" in out and "displaces nothing" in out, out)

        # The sprint records and the sprint update read the portfolio too
        f91 = os.path.join(sibling("sprint-facilitator"), "scripts", "sprint_record.py")
        code, out = run(f91, "goals", "--portfolio", "Delivery", "--project-register", reg)
        check("sprint_record.py goals --portfolio reads the portfolio's records folder",
              "Portfolio PF.1 Delivery" in out and "S99.Q1.2" in out, out)
        report = os.path.join(sibling("reporting"), "scripts", "report.py")
        code, out = run(report, "sprint", "--sprint", "S99.Q1.2", "--portfolio", "Delivery",
                        "--project-register", reg, "--out-dir", os.path.join(root, "Reports"))
        check("report.py sprint --portfolio runs on the portfolio's members and records, with no list",
              code == 0 and "read 2 of 3 WBS registers" in out and "not read: P3 Gamma" in out, out)

        # Format 2: capacity by project, goals by level, a goal raised from a project's own record
        code, out = run(f91, "plan", "-", "S99.Q1.3", "--portfolio", "Delivery", "--project-register", reg)
        planned = os.path.join(records, "S99.Q1.3.md")
        text = io.open(planned, encoding="utf-8").read() if os.path.isfile(planned) else ""
        check("plan --portfolio writes a format 2 record in the portfolio's records folder, dated from its calendar",
              code == 0 and "**Portfolio:** PF.1 Delivery · **Format:** 2" in text and "### Capacity by project" in text
              and "| P.1 | Ana |  |" in text and "| P.2 | Ana |  |" in text and "| Level |" in text
              and "### Records pointed to" in text and "# Sprint S99.Q1.3 (" in text, out + text[:400])
        beta_sprints = os.path.join(root, "Elsewhere", "Team B", "P2 Beta", "01. PrjMgm", "Sprints")
        os.makedirs(beta_sprints)
        io.open(os.path.join(beta_sprints, "S99.Q1.2.md"), "w", encoding="utf-8").write(
            "# Sprint S99.Q1.2\n\n## Planning — x\n\n### Iteration goals\n\n| ID | Goal | Done when | Bet | Carried from |\n"
            "|---|---|---|---|---|\n| G1 | Beta's goal | it ships |  |  |\n\n### Committed items\n\n"
            "| Item | Effort | Area | Goal | Notes |\n|---|---|---|---|---|\n| 1 Beta's work | 3h |  | G1 |  |\n\n"
            "## Review — y\n\n### Iteration goals\n\n| ID | Achieved | Why |\n|---|---|---|\n| G1 | Yes | shipped |\n")
        io.open(os.path.join(records, "S99.Q1.2.md"), "w", encoding="utf-8").write(
            "# Sprint S99.Q1.2\n\n**Portfolio:** PF.1 Delivery · **Format:** 2\n\n## Planning — x\n\n"
            "**Capacity:** 20h available · 4h planned\n\n### Capacity by project\n\n| Project | Person | Hours |\n"
            "|---|---|---|\n| P.1 | Ana | 12 |\n| P.2 | Ana | 10 |\n\n### Iteration goals\n\n"
            "| ID | Goal | Level | Done when | Bet | Carried from | Raised from |\n|---|---|---|---|---|---|---|\n"
            "| G1 | Alpha's goal | P.1 | done |  |  |  |\n| G2 | Beta's goal | P.2 | it ships |  |  | P.2 S99.Q1.2 G1 |\n\n"
            "### Committed items\n\n| Item | Effort | Area | Goal | Notes |\n|---|---|---|---|---|\n"
            "| P1 Alpha#1 Alpha's first | 2h |  | G1 |  |\n| P2 Beta#1 Beta's pull-in | 1h |  | G2 |  |\n")
        code, out = run(f91, "goals", "--portfolio", "Delivery", "--project-register", reg, "--json")
        got = json.JSONDecoder().raw_decode(out[out.index("["):])[0] if "[" in out else []
        rec = [r for r in got if r.get("sprint") == "S99.Q1.2"]
        rec = rec[0] if rec else {}
        g2 = [g for g in rec.get("goals", []) if g["id"] == "G2"]
        check("goals reads format 2: each goal's level, and the capacity by person across projects",
              rec.get("format") == 2 and [g["level"] for g in rec.get("goals", [])] == ["P.1", "P.2"]
              and (rec.get("capacity") or {}).get("by_person", {}).get("Ana", {}).get("allocated") == 22, out)
        check("a person allocated over their availability is raised",
              any("Ana is allocated 22h against 20h available, 2h over" in f for f in rec.get("findings", [])), out)
        check("a raised goal's verdict is read from its project's own record",
              g2 and g2[0]["achieved"] == "Yes" and (g2[0]["source"] or {}).get("read"), out)
        check("...and a committed item serving it here is raised, so its hours count once",
              any("raised from P.2 S99.Q1.2 G1" in f for f in rec.get("findings", [])), out)
        code, out = run(report, "status", os.path.join(root, "Projects", "P1 Alpha", "PrjMgm"), "--sprint", "S99.Q1.2",
                        "--project-register", reg)
        status = glob.glob(os.path.join(root, "Projects", "P1 Alpha", "**", "*Status.json"), recursive=True)
        ev = " ".join(jload(status[0])["signals"]["resources"]["evidence"]) if status else ""
        check("a status report measures its project against its own share, from the portfolio's record",
              code == 0 and "P1 Alpha's share of the sprint: 12h of 20h available" in ev
              and "2h of it committed" in ev, out + ev)
        alpha = os.path.join(root, "Projects", "P1 Alpha", "PrjMgm", "WBS P1 Alpha.json")
        w = jload(alpha)
        w["items"][0].update({"Status": "Done", "Sprint Ended": "S99.Q1.2", "Actual End": date.today().isoformat()})
        jsave(alpha, w)
        code, out = run(report, "sprint", "--sprint", "S99.Q1.3", "--portfolio", "Delivery",
                        "--project-register", reg, "--out-dir", os.path.join(root, "Reports"))
        upd = glob.glob(os.path.join(root, "Reports", "**", "S99.Q1.3 Sprint Update.json"), recursive=True)
        pv = jload(upd[0]).get("people_view") if upd else {}
        html = io.open(upd[0][:-5] + ".html", encoding="utf-8").read() if upd else ""
        teams = {t["project"]: t for t in (pv or {}).get("teams", [])}
        check("the sprint update has a People tab, with each project team's share of the last sprint",
              code == 0 and 'for="v-people"' in html and teams.get("P1", {}).get("allocated") == 12
              and teams.get("P2", {}).get("allocated") == 10 and teams["P1"].get("leverage") is not None,
              out + json.dumps(pv)[:600])

        # A project that plans itself: its record in its own folder, the portfolio's pointing to it
        code, out = run(PRJ, "portfolio", "member", reg, "--portfolio", "Delivery", "--ref", "P.2",
                        "--mark", "plans itself", "--since", "S99.Q1.3", "--reason", "its team plans it")
        code, out = run(f91, "plan-member", "-", "S99.Q1.3", "--portfolio", "Delivery", "--member", "P.1",
                        "--project-register", reg)
        check("plan-member refuses a project planned here", code != 0 and "planned here" in out, out)
        tools = os.path.join(root, "Elsewhere", "Team B", "P2 Beta", "tools")
        os.makedirs(tools)
        shutil.copy(f91, tools)
        run(PRJ, "set", reg, "--id", "2", "--tools", "tools", "--reason", "smoke")
        code, out = run(f91, "plan-member", "-", "S99.Q1.3", "--portfolio", "Delivery", "--member", "P.2",
                        "--project-register", reg)
        check("...and a project whose own tools are not trusted: its team writes its record",
              code != 0 and "not trusted" in out, out)
        run(PRJ, "set", reg, "--id", "2", "--trusted", "Y", "--reason", "smoke")
        code, out = run(f91, "plan-member", "-", "S99.Q1.3", "--portfolio", "Delivery", "--member", "P.2",
                        "--project-register", reg)
        own_rec = os.path.join(beta_sprints, "S99.Q1.3.md")
        portfolio_rec = io.open(planned, encoding="utf-8").read()
        check("plan-member writes the record in the project's own Sprints folder, by its own trusted copy",
              code == 0 and os.path.isfile(own_rec) and "written by its own copy" in out, out)
        check("...and the portfolio's record points to it", "| P.2 | ../../Elsewhere/Team B/P2 Beta/01. PrjMgm/"
              "Sprints/S99.Q1.3.md |" in portfolio_rec, portfolio_rec[-600:])

        # rank: every member, watched and self-planning ones included, beside the hours each takes
        t = io.open(own_rec, encoding="utf-8").read().replace(
            "| Item | Effort | Area | Goal | Notes |\n|---|---|---|---|---|\n|  |  |  |  |  |",
            "| Item | Effort | Area | Goal | Notes |\n|---|---|---|---|---|\n| P2 Beta#2 Beta's next | 5h |  |  |  |")
        io.open(own_rec, "w", encoding="utf-8").write(t)
        run(PRJ, "set", reg, "--id", "1", "--urgency", "5", "--importance", "5", "--reason", "smoke")
        run(PRJ, "set", reg, "--id", "2", "--urgency", "1", "--importance", "1", "--reason", "smoke")
        code, out = run(f91, "rank", "--portfolio", "Delivery", "--sprint", "S99.Q1.3", "--project-register", reg,
                        "--json")
        got = json.JSONDecoder().raw_decode(out[out.index("{"):])[0] if "{" in out else {}
        by = {x["ref"]: x for x in got.get("members", [])}
        check("rank orders every member by score, with the hours each takes and where they come from",
              [x["ref"] for x in got.get("members", [])][:2] == ["P.1", "P.2"]
              and by.get("P.2", {}).get("hours") == 5 and by["P.2"]["source"] == "its own record"
              and by.get("P.1", {}).get("source") == "this record", out)
        check("...and raises a member ranked lower that takes more hours than a planned-here one",
              by.get("P.2", {}).get("raised") == ["P.1"], out)

        # sprints extend: every register the portfolio plans, from the portfolio's conventions
        year = date.fromisoformat(calendar()[-1]["Ends"]).year
        code, out = run(WBS, "sprints", "extend", "--year", str(year), "--portfolio", "Delivery",
                        "--project-register", reg, "--dry-run")
        check("wbs.py sprints extend --portfolio extends from the portfolio's conventions",
              code == 0 and "Agile Conventions.json" in out and "P1 Alpha" in out
              and "dry run - nothing written" in out, out)

        # A project that keeps its own sprint records is proposed as planning itself
        own = os.path.join(root, "Projects", "P5 Echo", "PrjMgm", "Sprints")
        os.makedirs(own)
        run(PRJ, "add", reg, "Echo", "--id", "5", "--primary-area", "Delivery", "--folder", "P5 Echo")
        code, out = run(PRJ, "portfolio", "member", reg, "--portfolio", "Delivery", "--ref", "P.5",
                        "--since", "start", "--reason", "smoke")
        check("an empty Sprints folder plans nothing: proposed planned here", "proposed mark: planned here" in out, out)
        io.open(os.path.join(own, "S99.Q1.1.md"), "w", encoding="utf-8").write("# Sprint S99.Q1.1\n")
        code, out = run(PRJ, "add", reg, "Foxtrot", "--id", "6", "--primary-area", "Delivery", "--folder", "P5 Echo")
        code, out = run(PRJ, "portfolio", "member", reg, "--portfolio", "Delivery", "--ref", "P.6",
                        "--since", "start", "--reason", "smoke")
        check("a Sprints folder holding a record: proposed plans itself", "proposed mark: plans itself" in out, out)

        # The rules
        code, out = run(PRJ, "portfolio", "add", reg, "Team", "--owner", "Ana", "--members", "Ana",
                        "--conventions", conv, "--records", records, "--reason", "smoke")
        code, out = run(PRJ, "portfolio", "member", reg, "--portfolio", "Team", "--ref", "P.1",
                        "--mark", "planned here", "--since", "S99.Q1.2", "--reason", "smoke")
        check("planning a project here in a second portfolio is refused",
              code != 0 and "planned here in both" in out, out)
        code, out = run(PRJ, "portfolio", "member", reg, "--portfolio", "Team", "--ref", "P.1",
                        "--mark", "watched", "--since", "S99.Q1.2", "--reason", "smoke")
        check("...and watching it is fine", code == 0, out)
        code, out = run(PRJ, "portfolio", "member", reg, "--portfolio", "Delivery", "--ref", "P.4",
                        "--mark", "watched")
        check("a change of mark without a reason is refused", code != 0 and "--reason" in out, out)
        code, out = run(PRJ, "portfolio", "member", reg, "--portfolio", "Delivery", "--ref", "P.4",
                        "--mark", "watched", "--reason", "its team plans it now", "--on", date.today().isoformat())
        check("a change of mark applies from the next sprint", code == 0 and "from S99.Q1.3" in out, out)
        code, out = run(PORTFOLIO, "show", "Delivery", "--register", reg, "--sprint", "S99.Q1.2")
        line = [l for l in out.splitlines() if l.strip().startswith("P.4")]
        check("...so this sprint still plans it here", line and "planned here" in line[0], out)

        data = jload(reg)
        pf = [p for p in data["portfolios"] if p["Name"] == "Delivery"][0]
        pf["Projects"].append({"Ref": "P.3", "Mark": "watched", "Since": "S99.Q1.3"})        # no log
        pf["Projects"].append({"Ref": "Alpha#PF.1", "Register": "../x.json", "Mark": "planned here"})
        team = [p for p in data["portfolios"] if p["Name"] == "Team"][0]
        team["Projects"].append({"Ref": "P.2", "Mark": "planned here", "Since": "S99.Q1.2"})  # twice
        jsave(reg, data)
        alpha = os.path.join(root, "Projects", "P1 Alpha", "PrjMgm", "WBS P1 Alpha.json")
        w = jload(alpha)
        w["team"].append({"Name": "Zoe"})
        jsave(alpha, w)
        beta = os.path.join(root, "Elsewhere", "Team B", "P2 Beta", "01. PrjMgm", "WBS P2 Beta.json")
        w = jload(beta)
        w["sprints"][1]["Ends"] = (date.today() + timedelta(days=6)).isoformat()
        jsave(beta, w)
        code, out = run(PORTFOLIO, "check", "Delivery", "--register", reg, "--sprint", "S99.Q1.2")
        check("check raises a project planned here in two portfolios", "planned here in both" in out, out)
        check("check raises a team member who is not a member of the portfolio",
              "Zoe is on its team but not a member" in out, out)
        check("check raises a calendar mismatch", "P2 Beta: its calendar has S99.Q1.2" in out, out)
        check("check raises a change of mark with no reason", "P.3 went from planned here to watched" in out, out)
        check("check raises a member from another install marked other than watched",
              "Alpha#PF.1 is from another install, so it is watched" in out, out)
        check("check exits 1 on errors", code == 1, out)
        code, out = run(PRJ, "check", reg)
        check("prj.py check raises them too", code == 1 and "planned here in both" in out, out)

        # The handover status, stored (its reading is the resolver's)
        code, out = run(PRJ, "set", reg, "--id", "4", "--status", "Handed over", "--reason", "smoke")
        check("a handover needs --home", code != 0 and "--home" in out, out)
        code, out = run(PRJ, "set", reg, "--id", "4", "--status", "Handed over", "--home", "Alpha#T7",
                        "--reason", "smoke")
        row = [p for p in jload(reg)["projects"] if p["ID"] == 4][0]
        check("...and keeps the row, with its Home and the date", code == 0 and row.get("Home") == "Alpha#T7"
              and row.get("Home Since") == date.today().isoformat(), out)

        # The dashboard
        code, out = run(REFRESH, reg)
        page = os.path.join(root, "Portfolio", "Project Dashboard.html")
        html = io.open(page, encoding="utf-8").read() if os.path.isfile(page) else ""
        check("the dashboard is generated, by area, with no placeholder left",
              code == 0 and "Open projects by area" in html and "{{" not in html, out)
    finally:
        shutil.rmtree(root, ignore_errors=True)
    own_tools()
    other_installs()
    print("All checks passed." if not failed else "%d check(s) failed." % len(failed))
    return 1 if failed else 0

def own_tools():
    """Reading and writing through a project's own tools, and the format check
    every registry.py copy makes."""
    import hashlib
    import importlib.util
    print("A project's own tools, and the format check")
    skills = os.path.dirname(os.path.dirname(HERE))
    copies = {os.path.realpath(c) for pattern in (os.path.join(skills, "*", "scripts", "registry.py"),
                                                  os.path.join(skills, "..", "*", "*", "scripts", "registry.py"))
              for c in glob.glob(pattern)}
    hashes = {hashlib.sha256(open(c, "rb").read()).hexdigest() for c in copies}
    check("every registry.py copy is the same file (%d copies)" % len(copies), len(copies) >= 2 and len(hashes) == 1,
          sorted(copies))
    spec = importlib.util.spec_from_file_location("smoke_registry", os.path.join(HERE, "registry.py"))
    reg_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(reg_mod)
    WBS = os.path.join(WBS_DIR, "wbs.py")

    root = tempfile.mkdtemp(prefix="prj-smoke-own-")
    try:
        reg, conv, records = build(root)
        run(PRJ, "migrate", reg, "--apply")
        run(PRJ, "portfolio", "add", reg, "Delivery", "--owner", "Ana", "--members", "Ana",
            "--conventions", conv, "--records", records, "--reason", "smoke")
        for ref in ("P.1", "P.2"):
            run(PRJ, "portfolio", "member", reg, "--portfolio", "Delivery", "--ref", ref, "--mark", "planned here",
                "--since", "start", "--reason", "smoke")
        newer = os.path.join(root, "newer.json")
        jsave(newer, {"meta": {"kind": "wbs-register", "version": reg_mod.FORMAT_VERSION + 1}, "items": []})
        try:
            reg_mod.load(newer)
            check("a register in a newer format is refused by registry.load", False, "it loaded")
        except reg_mod.NewerFormat as err:
            check("a register in a newer format is refused by registry.load", "newer tool" in str(err), err)

        beta = os.path.join(root, "Elsewhere", "Team B", "P2 Beta")
        beta_wbs = os.path.join(beta, "01. PrjMgm", "WBS P2 Beta.json")
        alpha_wbs = os.path.join(root, "Projects", "P1 Alpha", "PrjMgm", "WBS P1 Alpha.json")
        run(WBS, "add", beta_wbs, "Beta's first")
        own_copy = os.path.join(beta, "tools", "wbs-manager")
        shutil.copytree(os.path.dirname(WBS_DIR), own_copy, ignore=shutil.ignore_patterns("__pycache__"))
        run(PRJ, "set", reg, "--id", "2", "--tools", "tools", "--reason", "smoke")

        def by_project():
            code, out = run(WBS, "metrics", "--sprint", "S99.Q1.2", "--portfolio", "Delivery",
                            "--project-register", reg, "--json")
            try:
                m = json.JSONDecoder().raw_decode(out[out.index("{"):])[0]   # the reach line follows it
            except ValueError:
                return {}, out
            return {p["scope"]: p.get("read_by") for p in m.get("by_project") or [m]}, out

        got, out = by_project()
        check("an untrusted project is read by the portfolio's reader", got.get("P2 Beta") == "portfolio reader", got or out)
        run(PRJ, "set", reg, "--id", "2", "--trusted", "Y", "--reason", "smoke")
        got, out = by_project()
        check("a trusted project is read through its own tool", got.get("P2 Beta") == "own tool"
              and got.get("P1 Alpha") == "portfolio reader", got or out)
        code, out = run(WBS, "metrics", "--sprint", "S99.Q1.2", "--portfolio", "Delivery", "--project-register", reg)
        check("...and the run says which step read what", "1 through its own tools" in out
              and "Read by          its own tool: P2 Beta" in out, out)
        report = os.path.join(sibling("reporting"), "scripts", "report.py")
        code, out = run(report, "sprint", "--sprint", "S99.Q1.2", "--portfolio", "Delivery", "--project-register", reg,
                        "--out-dir", os.path.join(root, "Reports"))
        recs = [os.path.join(dp, f) for dp, _d, fs in os.walk(os.path.join(root, "Reports")) for f in fs]
        rec = jload([r for r in recs if r.endswith(".json")][0]) if any(r.endswith(".json") for r in recs) else {}
        page = io.open([r for r in recs if r.endswith(".html")][0], encoding="utf-8").read() if rec else ""
        check("the sprint update keeps the step for each project, and the page shows it",
              (rec.get("read_by") or {}).get("P2 Beta") == "own tool" and "through its own tools" in page, out[-500:])

        w = jload(alpha_wbs)
        w["meta"]["version"] = reg_mod.FORMAT_VERSION + 1
        jsave(alpha_wbs, w)
        got, out = by_project()
        check("a register in a newer format is named as not read, and the run carries on",
              "P1 Alpha" not in got and "P2 Beta" in got and "written by a newer tool" in out, got or out)
        w["meta"]["version"] = reg_mod.FORMAT_VERSION
        jsave(alpha_wbs, w)

        # The write guard, with the Project Register found from the register's own folder
        write = lambda tool, path: run(tool, "note", path, "--id", "1", "--title", "smoke", "a note")
        code, out = write(WBS, beta_wbs)
        check("the portfolio's copy refuses to write a register whose project has its own tools",
              code != 0 and "whose own tools write it" in out, out)
        check("...and says how to hold the write", "sprint_record.py hold" in out, out)
        code, out = write(os.path.join(own_copy, "scripts", "wbs.py"), beta_wbs)
        check("its own copy writes it", code == 0, out)
        code, out = write(WBS, alpha_wbs)
        check("a project with no tools of its own is written by the portfolio's copy", code == 0, out)

        # The same guard in the RAID and Stakeholder tools
        others = {"raid.py": os.path.join(sibling("raid-manager"), "scripts"),
                  "stk.py": os.path.join(sibling("stakeholder-manager"), "scripts")}
        for script, src in others.items():
            shutil.copytree(os.path.dirname(src), os.path.join(beta, "tools", os.path.basename(os.path.dirname(src))),
                            ignore=shutil.ignore_patterns("__pycache__"))
        regs = {}
        for name, folder in (("Beta", os.path.dirname(beta_wbs)), ("Alpha", os.path.dirname(alpha_wbs))):
            raid = os.path.join(folder, "RAID %s.json" % name)
            run(os.path.join(others["raid.py"], "create_raid.py"), raid, name)
            run(os.path.join(others["stk.py"], "create_stk.py"), folder, "--scope", name)
            regs[name] = {"raid.py": raid, "stk.py": os.path.join(folder, "Stakeholders %s.json" % name)}
        writes = {"raid.py": lambda path: ["add", path, "Try it", "--type", "Action", "--description", "smoke"],
                  "stk.py": lambda path: ["add-group", path, "Site team", "--purpose", "smoke"]}
        for script, src in others.items():
            go = lambda tool, path: run(tool, *writes[script](path))
            code, out = go(os.path.join(src, script), regs["Beta"][script])
            check("%s refuses a register whose project's own copy writes it, and says how to hold the write" % script,
                  code != 0 and "whose own tools write it" in out and "--write \"%s add" % script in out, out)
            own = os.path.join(beta, "tools", os.path.basename(os.path.dirname(src)), "scripts", script)
            code, out = go(own, regs["Beta"][script])
            check("...its own copy writes it (%s)" % script, code == 0, out)
            code, out = go(os.path.join(src, script), regs["Alpha"][script])
            check("...and a project with no tools of its own is written as before (%s)" % script, code == 0, out)

        # A write its own tools can't make here is held in the portfolio's record
        f91 = os.path.join(sibling("sprint-facilitator"), "scripts", "sprint_record.py")
        with io.open(os.path.join(records, "S99.Q1.2.md"), "a", encoding="utf-8") as fh:
            fh.write("\n## Noticed\n\n| What | Routed to | Landed |\n|---|---|---|\n|  |  |  |\n")
        code, out = run(f91, "hold", "-", "S99.Q1.2", "--portfolio", "Delivery", "--member", "P.2",
                        "--write", "wbs.py set 'WBS P2 Beta.json' --id 1 --status Done", "--project-register", reg)
        noticed = io.open(os.path.join(records, "S99.Q1.2.md"), encoding="utf-8").read()
        check("a write that can't run is held in the portfolio's record, under Noticed",
              code == 0 and "Held for P2 Beta" in noticed.split("## Noticed", 1)[-1], out + noticed[-400:])
    finally:
        shutil.rmtree(root, ignore_errors=True)


def other_installs():
    """A scratch second install (Alpha), a team portfolio there, and a handover into it."""
    print("Other installs and the handover")
    root = tempfile.mkdtemp(prefix="prj-smoke-alpha-")
    try:
        reg, conv, records = build(root)
        run(PRJ, "migrate", reg, "--apply")
        run(PRJ, "portfolio", "add", reg, "Delivery", "--owner", "Ana", "--members", "Ana",
            "--conventions", conv, "--records", records, "--reason", "smoke")
        run(PRJ, "portfolio", "member", reg, "--portfolio", "Delivery", "--ref", "P.1", "--mark", "planned here",
            "--since", "start", "--reason", "smoke")

        # Alpha: a team's install, with its own register and portfolio.
        alpha = os.path.join(root, "Alpha")
        story = {"ID": 1, "Title": "Seven's first", "Type": "Story", "Class": "Product", "Nature": "Build",
                 "Status": "Not Started", "Sprint Planned": "S99.Q1.2", "Estimated Effort (h)": 2}
        wbs(os.path.join(alpha, "Projects", "P7 Seven", "PrjMgm"), "P7 Seven", ("Ana", "Bob"), [story])
        wbs(os.path.join(alpha, "Projects", "P8 Eight", "PrjMgm"), "P8 Eight", ("Bob",))
        os.makedirs(os.path.join(alpha, "Portfolio", "Sprints"))
        areg = os.path.join(alpha, "Portfolio", "Project Register.json")
        subprocess.run([sys.executable, os.path.join(HERE, "create_prj.py"), areg, "--map-root", "../Projects"],
                       capture_output=True, check=True)
        for pid, name in ((7, "Seven"), (8, "Eight")):
            run(PRJ, "add", areg, name, "--id", str(pid), "--primary-area", "Delivery",
                "--folder", "P%d %s" % (pid, name))
        run(PRJ, "portfolio", "add", areg, "Team", "--owner", "Bob", "--members", "Ana,Bob",
            "--records", os.path.join(alpha, "Portfolio", "Sprints"), "--reason", "smoke")
        for ref in ("P.7", "P.8"):
            run(PRJ, "portfolio", "member", areg, "--portfolio", "Team", "--ref", ref, "--mark", "planned here",
                "--since", "start", "--reason", "smoke")

        code, out = run(PRJ, "portfolio", "member", reg, "--portfolio", "Delivery", "--ref", "Alpha#PF.1",
                        "--only-mine", "--reason", "smoke")
        check("an unknown install is refused until it is named", code != 0 and "prj.py install" in out, out)
        run(PRJ, "install", reg, "--name", "Alpha", "--project-register", areg, "--reason", "smoke")
        code, out = run(PRJ, "portfolio", "member", reg, "--portfolio", "Delivery", "--ref", "Alpha#PF.1",
                        "--only-mine", "--mark", "planned here", "--reason", "smoke")
        check("a member from another install can only be watched", code != 0 and "watched" in out, out)
        code, out = run(PRJ, "portfolio", "member", reg, "--portfolio", "Delivery", "--ref", "Alpha#PF.1",
                        "--only-mine", "--area", "Delivery", "--urgency", "4", "--importance", "3", "--reason", "smoke")
        check("a team's portfolio, filtered to mine, is added as watched", code == 0 and "Alpha#P.7" in out, out)
        code, out = run(PRJ, "portfolio", "member", reg, "--portfolio", "Delivery", "--ref", "Eight's folder",
                        "--folder", os.path.join(alpha, "Projects", "P8 Eight"), "--reason", "smoke")
        check("a project referenced by its location alone is added", code == 0, out)
        code, out = run(PRJ, "portfolio", "member", reg, "--portfolio", "Delivery", "--ref", "Beta#PF.1",
                        "--home-register", os.path.join(root, "nowhere.json"), "--reason", "smoke")
        code, out = run(PORTFOLIO, "show", "Delivery", "--register", reg, "--sprint", "S99.Q1.2")
        lines = out.splitlines()
        check("only mine lists the projects whose team includes me",
              any(l.strip().startswith("Alpha#P.7") for l in lines) and not any(l.strip().startswith("Alpha#P.8") for l in lines), out)
        check("...with its mark there", "(planned here there)" in [l for l in lines if "Alpha#P.7" in l][0], out)
        check("the project by its location alone is read",
              "NOT READ" not in [l for l in lines if "Eight's folder" in l][0], out)
        check("a home I can't read is named as not read", "home not readable" in out, out)
        code, out = run(PRJ, "review", reg)
        check("the review ranks the watched members from other installs", "From other installs" in out and "Alpha#PF.1" in out, out)

        # The handover: P1 moves into Alpha as its project 7.
        code, out = run(PRJ, "set", reg, "--id", "1", "--status", "Handed over", "--home", "Alpha#7", "--reason", "smoke")
        data = jload(reg)
        check("a handover keeps the row, with its Home", code == 0 and any(
            p["ID"] == 1 and p.get("Home") == "Alpha#7" for p in data["projects"]), out)
        code, out = run(PORTFOLIO, "locate", "P1 1", "--register", reg)
        check("an old reference resolves through its home", code == 0 and "Seven's first" in out and "Alpha#7" in out, out)
        code, out = run(PORTFOLIO, "locate", "P1#1", "--register", reg)
        check("...in either form", code == 0 and "Seven's first" in out, out)
        code, out = run(PORTFOLIO, "check", "Delivery", "--register", reg, "--sprint", "S99.Q1.3")
        check("planning it here after the handover is raised", "handed over to Alpha#7" in out, out)
        code, out = run(PRJ, "review", reg)
        check("the review ranks the handed-over project too", "handed over to Alpha#7" in out, out)
    finally:
        shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
