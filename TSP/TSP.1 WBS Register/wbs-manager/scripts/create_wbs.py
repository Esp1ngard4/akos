#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Create an empty WBS register for a project.

    python create_wbs.py "WBS Atlas.json" "Atlas"

Built programmatically rather than copied from a template, so the schema has one
definition and a fresh register can never carry another project's rows across.
That also removes the template file the skill used to have to ship - a shipped
asset is one more thing that can be missing from a copy.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import registry as R                                            # noqa: E402

ITEM_FIELDS = ["ID", "Parent", "Code", "Title", "Description",
               "Acceptance Criteria", "Owner", "Estimated Effort (h)",
               "Type", "Class", "Nature", "Delivers", "Key Deliverable", "Category", "Role",
               "Status", "Priority", "Horizon", "Sprint Planned", "Sprint Carried",
               "Sprint Added", "Sprint Ended", "Sprint Closeouts", "Milestone", "Release", "Release Out", "Key Dependencies", "Action Plan",
               "Planning Considerations", "Validation Approach",
               "Control Approach", "Control Tool", "Project Phase",
               "Baseline Start", "Baseline End", "Planned Start", "Planned End",
               "Actual Start", "Actual End", "Comments"]

# Six fields, not eight: Planned Release folded into Planned End and
# Released On into Actual End. Keeping both would let a row hold two
# answers to when it shipped, which is the duplication the three-axis Type
# work already removed once.
BASELINE_FIELDS = ["Baseline Start", "Baseline End"]
PLANNED_FIELDS = ["Planned Start", "Planned End"]
ACTUAL_FIELDS = ["Actual Start", "Actual End"]
DATE_FIELDS = BASELINE_FIELDS + PLANNED_FIELDS + ACTUAL_FIELDS
# Start/End pairs, for the rule that an end may not precede its start.
DATE_PAIRS = [tuple(BASELINE_FIELDS), tuple(PLANNED_FIELDS), tuple(ACTUAL_FIELDS)]

# Every move of a planned date, with a reason. Structured rather than the
# free-text field RAID uses for its Action Log, because the slip count has
# to be countable: a deliverable that moved four times is a different risk
# from one that moved once by the same amount.
SCHEDULE_LOG_FIELDS = ["ID", "Changed On", "Item", "Field", "From", "To", "Reason"]

STATUSES = ["Portfolio Backlog", "Funnel", "Not Started", "Implementing",
            "Done", "Cancelled"]
PRIORITIES = ["Must", "Should", "Could", "Won't"]
# Level only, and defined without reference to duration - size lives in
# Estimated Effort (h). What a row delivers is Delivers, what kind of value it
# serves is Class, and what is being done to it is Nature.
TYPES = ["Deliverable", "Feature", "Story", "Task"]
# Whether a row serves the value the project exists to create, the running of
# the project, or the delivery of the product without being visible in it.
# PRINCE2 calls the first two specialist and management products.
CLASSES = ["Product", "Management", "Enabler"]
NATURES = ["Build", "Improve", "Analyse", "Fix", "Maintain"]
DELIVERS = ["Tool", "System", "Process", "Document"]
# How soon, which is neither how important (Priority) nor where it stands
# (Status). An item can be Could and Next, or Must and Future. Cleared the
# moment a real sprint supersedes it, or the row closes.
HORIZONS = ["Next", "Future"]
YESNO = ["Y", "N"]

# The sprint calendar, imported from the project's agile conventions and
# never defined here - the ceremonies own the cadence, the register consumes it.
SPRINT_FIELDS = ["Sprint", "Starts", "Ends"]

# Milestones sit beside the WBS, as PMBOK's milestone list does: a named,
# dated event with no effort, reached when the rows naming it are done. Its
# stage comes from the register's own stage vocabulary, empty until a project
# sets it (PoC, Pilot, Production, or whatever its lifecycle calls them).
MILESTONE_FIELDS = ["ID", "Title", "Stage", "Baseline", "Release", "Release Out",
                    "Description", "Status", "Comments"]
STAGES = []

# Releases sit beside the WBS too: a scope commitment, not a schedule. Rows
# and milestones say they are in one (Release) or were decided out of some
# (Release Out, each with why); a row naming a milestone takes its scope from
# the milestone alone. A release ships on a decision, so Shipped On is
# recorded, not derived.
RELEASE_FIELDS = ["ID", "Title", "Baseline", "Description", "Status", "Shipped On", "Comments"]

# The core team: the names Owner holds, and each one's default capacity per
# sprint in hours without AI. The sprint record's figure for a sprint comes
# first. Everyone else involved belongs in the stakeholder register.
TEAM_FIELDS = ["Name", "Capacity", "Status", "Left On"]


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("output")
    p.add_argument("project", help="project this WBS covers")
    p.add_argument("--execution", metavar="FOLDER",
                   help="the Execution folder, relative to the register's folder, when it is not the standard one")
    p.add_argument("--roles", metavar="TEMPLATE",
                   help="seed the role list from a project-type template "
                        "(software, renovation, content, consulting, generic)")
    p.add_argument("--force", action="store_true")
    args = p.parse_args()
    if os.path.exists(args.output) and not args.force:
        sys.exit("%s already exists. Pass --force to overwrite." % args.output)
    roles = []
    if args.roles:
        import json
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "references", "role-templates.json")
        with open(path, encoding="utf-8") as f:
            templates = json.load(f)["templates"]
        if args.roles not in templates:
            sys.exit("No role template %r. Templates: %s" % (args.roles, ", ".join(templates)))
        roles = list(templates[args.roles]["roles"])

    data = R.new("wbs-register", args.project,
                 {"items": [], "sprints": [], "schedule_log": [], "milestones": [],
                  "releases": [], "team": []},
                 settings={"fields": {"items": ITEM_FIELDS,
                                      "sprints": SPRINT_FIELDS,
                                      "schedule_log": SCHEDULE_LOG_FIELDS,
                                      "milestones": MILESTONE_FIELDS,
                                      "releases": RELEASE_FIELDS,
                                      "team": TEAM_FIELDS},
                           "vocabularies": {"status": STATUSES,
                                            "priority": PRIORITIES,
                                            "type": TYPES,
                                            "class": CLASSES,
                                            "nature": NATURES,
                                            "delivers": DELIVERS,
                                            "horizon": HORIZONS,
                                            "key deliverable": YESNO,
                                            "stage": STAGES,
                                            "role": roles}})
    if args.execution:
        data["meta"]["execution"] = {"folder": args.execution}
    R.save(args.output, data)
    print("Created %s" % args.output)
    print("  project: %s | %d item fields" % (args.project, len(ITEM_FIELDS)))
    print("\nNext: add items, then"
          )
    print('  python refresh_wbs.py "%s" "WBS Dashboard.html" "%s"'
          % (args.output, args.project))


if __name__ == "__main__":
    main()
