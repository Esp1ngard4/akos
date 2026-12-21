# -*- coding: utf-8 -*-
"""What a project has, read from disk - never stored.

Whether a project still has its folder, and whether it has a WBS, a RAID, an
Action Tracker or a Project Brief, is checked each time. Stored, those flags
would drift the day a folder moved.

Two severities, deliberately unequal:

    error    the register and the disk disagree: an open project's folder is
             missing, or it has none. Somebody has to decide.
    warning  something is probably stale or missing: no brief, or a brief that
             disagrees with the register.

A missing WBS, RAID or tracker is neither. A small project may rightly have
none, so it is shown on the dashboard and left to the review.

The brief is the exception: every open project has one, lean or full, so a
missing brief is a warning, and so is anything the brief's own check finds
(project-definition-manager, TSP.14, brief.py). The register's copies of the
outcome and Serves must agree with the brief, which owns them. These messages
start with BRIEF, so the review and the dashboard can list them beside the
errors. Without project-definition-manager installed, briefs are not read and
the audit says so once.

The project's task tool is not checked here: the TD names which tool a team
uses, and a check against it is wired in by editing this skill.
"""
import glob
import io
import json
import os
import re
import sys

import schema as S

HERE = os.path.dirname(os.path.realpath(__file__))


def optional_sibling(skill):
    """A sibling skill's folder, or None when it is not installed."""
    skills = os.path.dirname(os.path.dirname(HERE))
    for path in [os.path.join(skills, skill)] + sorted(
            glob.glob(os.path.join(skills, "..", "*", skill))):
        if os.path.isdir(path):
            return os.path.abspath(path)
    return None


# The brief is project-definition-manager's: read and checked through its module.
_PD = optional_sibling("project-definition-manager")
if _PD and os.path.join(_PD, "scripts") not in sys.path:
    sys.path.append(os.path.join(_PD, "scripts"))
try:
    import brief as B                                           # noqa: E402
except ImportError:
    B = None
NO_PD = "project-definition-manager (TSP.14), which reads the brief, is not installed"

SKIP_DIRS = {".git", "node_modules", "PreviousV", "PreviousVersions", "Archive",
             "__pycache__", "dist", "build", ".venv", "venv"}
MAX_DEPTH = 3

BRIEF = "brief: "


def _same(a, b):
    return re.sub(r"\s+", " ", (a or "").strip().rstrip(".")).lower() == \
        re.sub(r"\s+", " ", (b or "").strip().rstrip(".")).lower()


def brief_findings(row, parts, runs_wbs):
    """The brief's own check, then the register's copies of the outcome and
    Serves against the brief."""
    out = B.check(parts, runs_wbs=runs_wbs)
    outcome, serves = S.clean(row.get("Outcome")), S.clean(row.get("Serves"))
    if outcome and parts["outcome"] and not _same(outcome, parts["outcome"]):
        out.append("its outcome and the register's differ - the brief's holds; update the register")
    if serves and not parts["serves"]:
        out.append("no Serves line - the register says %s; write it in the brief" % serves)
    elif serves and set(B.serves_list(serves)) != set(B.serves_list(parts["serves"])):
        out.append("serves %s, the register %s - the brief's holds; update the register"
                   % (parts["serves"], serves))
    return out


def map_root(register_path, data):
    """Where a relative Folder starts, from the register's settings: relative to
    the register, so the tool works wherever it is cloned; the register's own
    folder when it is not set."""
    rel = data.get("meta", {}).get("settings", {}).get("map_root") or "."
    return os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(register_path)), rel))


def folder_path(register_path, data, folder):
    """A row's Folder on disk: absolute as stored, or under map_root."""
    return folder if os.path.isabs(folder) else os.path.join(map_root(register_path, data), folder)


def _kind(path):
    try:
        with io.open(path, encoding="utf-8") as fh:
            return json.load(fh).get("meta", {}).get("kind")
    except (OSError, ValueError, AttributeError):
        return None


def contents(project_dir):
    """{'wbs', 'raid', 'tracker', 'brief': relative path or None, 'brief_size'}.

    Walks a few levels, skipping archives and build output. A WBS or RAID is
    recognised by its register `kind`, not its name, so a renamed file still
    counts and a stray export does not.
    """
    has = {"wbs": None, "raid": None, "tracker": None, "brief": None, "brief_size": None}
    base_depth = project_dir.rstrip(os.sep).count(os.sep)
    for dirpath, dirnames, filenames in os.walk(project_dir):
        depth = dirpath.count(os.sep) - base_depth
        dirnames[:] = [] if depth >= MAX_DEPTH else \
            [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
        for name in filenames:
            low = name.lower()
            rel = os.path.relpath(os.path.join(dirpath, name), project_dir)
            if low.endswith(".json") and ("wbs" in low or "raid" in low):
                kind = _kind(os.path.join(dirpath, name))
                if kind == "wbs-register" and not has["wbs"]:
                    has["wbs"] = rel
                elif kind == "raid-register" and not has["raid"]:
                    has["raid"] = rel
            elif low.endswith(".md") and low.startswith("action tracker") and not has["tracker"]:
                has["tracker"] = rel
            # A project filed by its artifact register prefixes the brief with its
            # ID ("04. Project Brief.md"), so the prefix is allowed.
            elif B and B.is_brief(name) and not has["brief"]:
                has["brief"] = rel
                has["brief_size"] = B.read(os.path.join(dirpath, name))["size"]
    return has


def audit(data, register_path):
    """(findings, derived).

    findings: [(severity, project ID or None, message)]
    derived:  {project ID: {'folder': bool, 'wbs': ..., 'raid': ..., 'tracker': ..., 'brief': ...}}
    """
    projects = data.get(S.PROJECTS, [])
    findings, derived = [], {}
    if B is None and any(S.is_open(p) for p in projects):
        findings.append(("warning", None, BRIEF + NO_PD + ", so no brief was read"))

    for row in projects:
        pid, open_ = row.get("ID"), S.is_open(row)
        info = {"folder": None, "wbs": None, "raid": None,
                "tracker": None, "brief": None, "brief_size": None}
        folder = S.clean(row.get("Folder"))
        if folder:
            path = folder_path(register_path, data, folder)
            info["folder"] = os.path.isdir(path)
            if info["folder"] and open_:
                info.update(contents(path))
                if B is not None:
                    if not info["brief"]:
                        findings.append(("warning", pid, BRIEF + "none yet"))
                    else:
                        parts = B.read(os.path.join(path, info["brief"]))
                        for msg in brief_findings(row, parts, bool(info["wbs"])):
                            findings.append(("warning", pid, BRIEF + msg))
            if not info["folder"] and open_:
                findings.append(("error", pid, "folder not found: %s" % folder))
        elif open_ and row.get("Status") != S.HANDED_OVER:
            info["folder"] = False
            findings.append(("error", pid, "open project with no folder"))
        derived[pid] = info

    order = {"error": 0, "warning": 1}
    findings.sort(key=lambda f: (order.get(f[0], 2), f[1] if f[1] is not None else -1))
    return findings, derived


def review_rows(data, register_path, on):
    """The review's view of the open portfolio: ranked, each with what needs a look.

    One ranking for every reader - `prj.py review` prints it, and planning ranks
    a portfolio's members with it - so they cannot disagree. Active before
    Someday Maybe, then by score, highest first. Returns (rows, findings): each
    row is {"row", "score", "flags"}; findings are audit()'s, for the error count.
    """
    import registry as R
    findings, _ = audit(data, register_path)
    by_pid = {}
    for sev, pid, msg in findings:
        # A missing or undersized brief sits beside the errors rather than
        # among the other warnings: a full review deals with it.
        if pid is not None and (sev == "error" or msg.startswith(BRIEF)):
            by_pid.setdefault(pid, []).append(msg)
    # A handed-over project is ranked too: its team plans it, but how much of
    # you it should get is still yours to decide.
    rows = [r for r in R.rows(data, S.PROJECTS) if S.is_open(r) or r.get("Status") == S.HANDED_OVER]
    rows.sort(key=lambda r: (r.get("Status") not in ("Active", S.HANDED_OVER),
                             -(S.score(r) if S.score(r) is not None else -1), r.get("ID")))
    out = []
    for r in rows:
        flags = []
        nxt = r.get("Next Review")
        if not nxt or nxt <= on:
            flags.append("review due" if nxt else "never reviewed")
        sc = S.score(r)
        if sc is None:
            flags.append("unscored")
        if r.get("Current Planned End") and r.get("Planned End") and r["Current Planned End"] > r["Planned End"]:
            flags.append("slipped to %s" % r["Current Planned End"])
        if not r.get("Serves") and r.get("Status") != S.HANDED_OVER:
            flags.append("serves nothing named")
        if r.get("Status") == S.HANDED_OVER:
            flags.append("handed over to %s: ranked for what it is worth to you" % r.get("Home"))
        flags += by_pid.get(r.get("ID"), [])
        out.append({"row": r, "score": sc, "flags": flags})
    return out, findings
