#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Regenerate the Project Dashboard from the Project Register.

    python refresh_prj.py "<Project Register.json>" [--out "<html>"]

Reads the register, runs the same disk checks as `prj.py audit`, and injects
both into templates/dashboard.html. Writes `Project Dashboard.html` beside the
register unless --out says otherwise.

The dashboard is a static snapshot: rerun this after any edit to the register.
"""
import argparse
import datetime as dt
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import derive                                                   # noqa: E402
import registry as R                                            # noqa: E402
import schema as S                                              # noqa: E402

TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir,
                        "templates", "dashboard.html")


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("register")
    parser.add_argument("--out")
    args = parser.parse_args()

    data = R.load(args.register)
    findings, derived = derive.audit(data, args.register)

    projects = []
    for row in R.rows(data, S.PROJECTS):
        rec = dict(row)
        rec["Other Areas"] = ", ".join(row.get("Other Areas") or [])
        rec["Score"] = S.score(row)
        info = derived.get(row.get("ID"), {})
        for key in ("folder", "wbs", "raid", "tracker", "brief", "brief_size"):
            rec["has_" + key] = info.get(key)
        projects.append(rec)

    payload = {
        "PROJECTS": projects,
        "REVIEWS": R.rows(data, S.REVIEWS),
        "CHANGES": R.rows(data, S.CHANGES),
        "FINDINGS": [{"Severity": s, "Project": p, "Finding": m} for s, p, m in findings],
    }

    if not os.path.isfile(TEMPLATE):
        raise SystemExit("Dashboard template not found: %s\nIt ships with the skill at "
                         "<skill>/templates/dashboard.html." % os.path.abspath(TEMPLATE))
    with open(TEMPLATE, encoding="utf-8") as fh:
        html = fh.read()
    for key, records in payload.items():
        placeholder = "{{%s}}" % key
        if placeholder not in html:
            raise SystemExit("Template is missing the %s placeholder." % placeholder)
        # "</" is escaped so a note containing "</script>" cannot end the block.
        html = html.replace(placeholder, json.dumps(records, ensure_ascii=False,
                                                    default=str).replace("</", "<\\/"))
    html = html.replace("{{GENERATED}}", dt.date.today().isoformat())
    html = html.replace("{{HASH}}", data["meta"].get("values_hash", ""))

    out = args.out or os.path.join(os.path.dirname(os.path.abspath(args.register)),
                                   "Project Dashboard.html")
    with open(out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(html)
    errors = sum(1 for f in findings if f[0] == "error")
    print("Wrote %s" % out)
    print("  %d projects, %d reviews, %d findings (%d errors)"
          % (len(projects), len(payload["REVIEWS"]), len(findings), errors))
    return 0


if __name__ == "__main__":
    sys.exit(main())
