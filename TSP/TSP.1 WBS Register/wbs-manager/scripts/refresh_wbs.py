#!/usr/bin/env python3
"""
WBS Dashboard Generator (AI-First)
Reads a WBS JSON register, exports a self-contained HTML dashboard.

Usage:
    python refresh_wbs.py "<register.json>" "<output-html-path>" "<project-name>"
"""

import os
import re
import sys
import json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import registry as R
import dates as D
from pathlib import Path
from datetime import datetime


SHORT = {"Baseline Start": "bs", "Baseline End": "be",
         "Planned Start": "ps", "Planned End": "pe",
         "Actual Start": "as", "Actual End": "ae"}

# The three ways a row relates to a sprint, and the order that decides which
# one owns its effort when a row spans two of them.
SPRINT_FIELDS = ("Sprint Planned", "Sprint Added", "Sprint Ended")
SPRINT_HOME_ORDER = ("Sprint Ended", "Sprint Planned", "Sprint Added")


def carried(row):
    value = row.get('Sprint Carried') or []
    return [value] if isinstance(value, str) else list(value)


def sprint_home(row):
    """The single sprint a row's effort counts against, or None.

    Where it closed, else the latest sprint it was committed to, else where it
    was pulled in. A row listed on several boards is still one row of work, so
    only its home sprint adds its hours - otherwise a carried-over row inflates
    each.
    """
    ended = str(row.get('Sprint Ended') or '')
    if ended.startswith('S'):
        return ended
    later = [s for s in carried(row) if str(s).startswith('S')]
    if later:
        return later[-1]
    for field in SPRINT_HOME_ORDER[1:]:
        value = str(row.get(field) or '')
        if value.startswith('S'):
            return value
    return None


def build_schedule(items, log, sprints=None):
    """Resolve, derive and compare every row's dates, once, here.

    The dashboard receives instants and never parses a date, so the rules in
    dates.py have one implementation rather than a Python one and a
    JavaScript one drifting apart. Derivation is the other half of that: a
    parent's plan and actuals are the span of its descendants (R16), which
    is cheaper to compute here than to recompute on every re-render.
    """
    kids = {}
    for row in items:
        parent = row.get("Parent")
        kids.setdefault(str(parent) if parent not in (None, "") else None,
                        []).append(row)

    slips = {}
    for entry in log or []:
        if entry.get("Field") == "Planned End":
            before, after = D.resolve(entry.get("From")), D.resolve(entry.get("To"))
            if before and after and after["end"] > before["end"]:
                slips[str(entry.get("Item"))] = slips.get(str(entry.get("Item")), 0) + 1

    # A sprint with dates is a date range, so a row assigned to one is not
    # undated - it is dated to sprint precision. This is the whole "one
    # timeline with a zoom control" idea taken literally; without it such a
    # row falls off the chart while the calendar knows exactly when it runs.
    window = {s.get("Sprint"): (s.get("Starts"), s.get("Ends"))
              for s in (sprints or []) if s.get("Starts") and s.get("Ends")}

    def from_sprint(name, which):
        span = window.get(name)
        if not span:
            return None
        stamp = span[0] if which == "start" else span[1]
        return {"t": name, "s": stamp, "e": stamp, "p": "day", "sp": 1}

    resolved = {}
    for row in items:
        got = {}
        for field, key in SHORT.items():
            value = D.resolve(row.get(field))
            if value:
                got[key] = {"t": value["text"], "s": value["start"],
                            "e": value["end"], "p": value["precision"]}
        if not (got.get("ps") or got.get("pe")):
            lo = from_sprint(row.get("Sprint Planned"), "start")
            hi = from_sprint(row.get("Sprint Planned"), "end")
            if lo and hi:
                got["ps"], got["pe"] = lo, hi
        if not (got.get("as") or got.get("ae")):
            lo = from_sprint(row.get("Sprint Added"), "start")
            hi = from_sprint(row.get("Sprint Ended"), "end")
            if lo:
                got["as"] = lo
            if hi:
                got["ae"] = hi
        resolved[str(row.get("ID"))] = got

    def descend(rid):
        out = []
        for child in kids.get(str(rid), []):
            out.append(child)
            out.extend(descend(child.get("ID")))
        return out

    payload = {}
    for row in items:
        rid = str(row.get("ID"))
        got = dict(resolved[rid])
        if kids.get(rid):
            below = [resolved[str(c.get("ID"))] for c in descend(row.get("ID"))]
            for start_key, end_key in (("ps", "pe"), ("as", "ae")):
                # Every instant a descendant occupies, not just its starts and
                # ends taken separately. A child holding only "Q4-26" still
                # occupies all of October to December, and a parent whose span
                # ignored that collapsed to a sliver on 31 December.
                marks = [b[k] for b in below for k in (start_key, end_key) if k in b]
                if marks:
                    lo = min(m["s"] for m in marks)
                    hi = max(m["e"] for m in marks)
                    got[start_key] = {"t": "", "s": lo, "e": lo, "p": "day", "d": 1}
                    got[end_key] = {"t": "", "s": hi, "e": hi, "p": "day", "d": 1}
        # Progress over the leaves at or below this row. Only leaves carry
        # effort that is really theirs - counting a parent's own estimate too
        # would double-count the work it contains. Cancelled work is left out
        # of both halves: it is not work that will be done, so dragging the
        # denominator with it would understate real progress.
        family = [row] if not kids.get(rid) else [
            c for c in descend(row.get("ID")) if not kids.get(str(c.get("ID")))]
        family = [c for c in family if c.get("Status") != "Cancelled"]
        total = len(family)
        done = sum(1 for c in family if c.get("Status") == "Done")
        effort = sum(c.get("Estimated Effort (h)") or 0 for c in family)
        effort_done = sum(c.get("Estimated Effort (h)") or 0
                          for c in family if c.get("Status") == "Done")
        entry = {"d": got}
        if total:
            # ue: leaves with no estimate. Counted and shown, never filled in -
            # an invented number would hide the gap the roll-up exists to show.
            entry["pg"] = {"n": total, "dn": done,
                           "et": round(effort, 2), "eh": round(effort_done, 2),
                           "ue": sum(1 for c in family if not c.get("Estimated Effort (h)"))}
        var = D.variance(
            D.resolve(row.get("Baseline End")),
            D.resolve(row.get("Planned End")) if not kids.get(rid) else None)
        if var is None and got.get("be") and got.get("pe"):
            # A parent compares its own baseline against its derived plan,
            # which is the whole point of letting a parent carry one (R17).
            var = {"amount": D.bucket(got["pe"]["e"], got["be"]["p"])
                   - D.bucket(got["be"]["e"], got["be"]["p"]),
                   "unit": D.UNITS[got["be"]["p"]], "precision": got["be"]["p"]}
        if var:
            entry["v"] = {"a": var["amount"], "u": var["unit"]}
        if slips.get(rid):
            entry["sl"] = slips[rid]
        payload[rid] = entry
    return payload


def build_milestones(register):
    """Each milestone as the page draws it, and the journey of every row with
    milestones beneath it. The state and the journey come from wbs.py
    (milestone_state, journey); only the dates are resolved here, as for rows."""
    import wbs as W
    rows = R.rows(register, "items")
    kids = W.kids_of(register)
    span = lambda r: {"s": r["start"], "e": r["end"], "t": r["text"]} if r else None
    out = []
    for m in W.milestones(register):
        st = W.milestone_state(register, m, kids)
        out.append({"id": st["id"], "t": st["title"], "st": st["stage"], "state": st["state"],
                    "ag": st["against"], "b": span(D.resolve(m.get("Baseline"))),
                    "w": span(D.resolve(st["actual"] or st["plan"])),
                    "n": len(st["rows"]), "dn": len(st["done"]), "rel": m.get("Release")})
    by_id = {str(r.get("ID")): r for r in rows}
    above = set()
    for r in rows:
        if not r.get("Milestone"):
            continue
        cur, seen = by_id.get(str(r.get("Parent"))), set()
        while cur is not None and str(cur["ID"]) not in seen:
            seen.add(str(cur["ID"]))
            above.add(cur["ID"])
            cur = by_id.get(str(cur.get("Parent")))
    # A journey says something only where a child has milestones beneath it;
    # where each child names its own, the Milestone line on it says it all.
    journeys = {}
    for rid in above:
        if not any(kid["ID"] in above for kid in kids.get(str(rid), [])):
            continue
        j = W.journey(register, rid)
        if j:
            journeys[str(rid)] = j
    return out, journeys


def build_people(register, sprints):
    """Who did the work, in which roles: each sprint's figures from
    wbs.py's people_figures, the open work by role, and each row's owner where
    it is not its own (inherited, or the only team member). Never recomputed in
    the page. No leverage: it belongs to a person in a sprint, across all the
    sprint's projects, so it lives in the sprint-level reports; a project's
    share of anyone's capacity would be an assumption, not a measure."""
    import wbs as W
    vocab = list((((register.get('meta') or {}).get('settings') or {})
                  .get('vocabularies') or {}).get('role') or [])
    members = W.team(register)
    per = {}
    for s in sprints or []:
        try:
            f = W.people_figures([register], s['Sprint'])
        except ValueError:
            continue
        if f['delivered_h']:
            per[s['Sprint']] = {'h': f['delivered_h'], 'people': [
                {'n': p['name'], 'h': p['h'], 'rp': p['roles_played'],
                 'r': [[r['role'], r['h']] for r in p['roles']]} for p in f['people']]}
    owners = {}
    for r in W.R.rows(register, 'items'):
        o, src = W.effective_owner(register, r.get('ID'))
        if o and src != 'own':
            owners[str(r.get('ID'))] = [o, src]
    return {'roles': vocab, 'team': [m['Name'] for m in members], 'sprints': per,
            'colours': W.role_colours([register]),
            'backlog': [[e['role'], e['h'], e['n']] for e in W.backlog_by_role([register])['roles']],
            'owners': owners}


def build_releases(register):
    """Each release as the page draws it, and each row's scope for every
    release whose view it is in. State, counts, labels and sources come
    from wbs.py (release_state, release_scope, scope_label); only the dates are
    resolved here, as for milestones."""
    import wbs as W
    rels = W.releases(register)
    if not rels:
        return [], {}
    kids = W.kids_of(register)
    span = lambda r: {"s": r["start"], "e": r["end"], "t": r["text"]} if r else None
    out = []
    for rel in rels:
        st = W.release_state(register, rel, kids)
        out.append({"id": st["id"], "t": st["title"], "status": st["status"], "ag": st["against"],
                    "b": span(D.resolve(rel.get("Baseline"))),
                    "w": span(D.resolve(st["shipped_on"] or st["plan"])),
                    "c": {k: len(v) for k, v in st["counts"].items()}, "dn": len(st["done"])})
    scope = {}
    for row in R.rows(register, "items"):
        for rel in rels:
            s = W.release_scope(register, row, rel["ID"])
            if s["state"]:
                scope.setdefault(str(row["ID"]), {})[rel["ID"]] = {
                    "s": s["state"], "l": W.scope_label(register, row, rel["ID"]),
                    "src": W.source_text(s["source"]), "pool": W.in_pool(register, row)}
    return out, scope


OUTCOME_LABEL = {"carry": "carried", "land": "landed", "park": "parked", "drop": "dropped"}


def sprint_state(W, register, row, sid):
    """Where a card stood in one sprint, not where it stands today.

    Done means done there. A card the sprint let go is closed out, with what
    was decided: the close-out's outcome or, for sprints before the closeout
    rule, what became of it - finished in a later sprint, or moved on to one.
    Anything else is placed by its status, as the running sprint is."""
    ended = row.get("Sprint Ended")
    if row.get("Status") == "Done" and ended == sid:
        return {"st": "done"}
    out = W.closeout_for(row, sid)
    if out:
        word = OUTCOME_LABEL.get(out.get("Outcome"), out.get("Outcome") or "")
        return {"st": "out", "ok": out.get("Outcome"),
                "oc": "%s → %s" % (word, out["Target"]) if out.get("Target") else word}
    # A Done parent carries no Sprint Ended (its children's are its own), so
    # there is no telling where it closed: its status places it.
    if row.get("Status") == "Done" and ended:
        return {"st": "out", "ok": "later", "oc": "done in %s" % ended}
    latest = W.latest_held(register, row)
    if latest and latest != sid and row.get("Status") != "Cancelled":
        return {"st": "out", "ok": "moved", "oc": "in %s" % latest}
    return {}


def journey(W, row, order):
    """`S1 carried → S2 · S2 parked · S3 done`: the sprints a row went
    through and how each ended for it, when there was more than one."""
    held = set(W.held_sprints(row))
    if row.get("Sprint Ended"):
        held.add(row["Sprint Ended"])
    if len(held) < 2 and not W.closeouts(row):
        return []
    steps = []
    seq = sorted(held, key=lambda x: order.index(x) if x in order else len(order))
    for s in seq:
        out = W.closeout_for(row, s)
        if out:
            word = OUTCOME_LABEL.get(out.get("Outcome"), out.get("Outcome") or "")
            steps.append("%s %s" % (s, "%s → %s" % (word, out["Target"]) if out.get("Target") else word))
        elif row.get("Status") == "Done" and row.get("Sprint Ended") == s:
            steps.append("%s done" % s)
        elif row.get("Status") not in ("Done", "Cancelled") and s == seq[-1]:
            steps.append("%s open" % s)
        else:
            steps.append("%s not finished" % s)
    return steps


def build_boards(register, sprints):
    """Each sprint's cards and figures, for the Current Sprint tab.

    The cards (with their role, lane and path) and the numbers both come from
    wbs.py - `sprint_board` and `sprint_metrics` - rather than a second
    implementation in JavaScript, so the header reads the same as `wbs.py
    metrics` and a card sits in the same lane in any report built on it.
    Every sprint is built, not only the current one: which sprint is current
    is decided when the page opens, so the board stays right between refreshes.
    """
    import wbs as W
    rows = R.rows(register, "items")
    boards = {}
    for s in sprints:
        sid = s["Sprint"]
        by_id = {str(r.get("ID")): r for r in rows}
        cards = {}
        for c in W.sprint_board(rows, sid):
            card = {"r": c["role"], "l": c["lane"], "p": c["path"],
                    "h": c["hours"], "pa": c["parent"]}
            card.update(sprint_state(W, register, by_id[str(c["id"])], sid))
            cards[str(c["id"])] = card
        if not cards:
            continue
        m = W.sprint_metrics(register, sid)
        boards[sid] = {"cards": cards,
                       # Held to the closeout rule: once ended, a card still in
                       # To do or Doing was not decided.
                       "rule": s["Ends"] >= W.CLOSEOUT_RULE_FROM,
                       "m": {k: m[k] for k in ("committed", "pulled_in", "delivered",
                                               "carryover", "pulled_unfinished")}}
    return boards


# --- Verification: does each requirement say how it is verified, and was it? -
#
# A requirement is a Feature or Story row. Its acceptance criteria are the
# test; its closure note is the result, written as `AC: (1) ... - met.
# (2) ... - partial: ...` then `Follow-up: ...`. This reads them once, here,
# so the dashboard receives answers rather than parsing prose of its own.

REQUIREMENT_TYPES = ("Feature", "Story")
CLOSURE_HEAD = re.compile(r"(?:^|\n)Closure (\d{4}-[A-Za-z]{3}-\d{1,2}) \((Done|Cancelled)\):(.*?)(?=\n\n|$)", re.S)
VERDICT_WORD = re.compile(r"\b(not met|partly met|partially met|partial|met|dropped|n/a)\b", re.I)
FOLLOW_ID = re.compile(r"(?:\bIDs?|\bWBS|\brows?|#)\s*(\d+(?:\s*(?:,|and|&)\s*\d+)*)", re.I)
VERDICT_RANK = {"met": 0, "partial": 1, "not met": 2}
AC_PART = re.compile(r"\b(?:AC(?:\s+status)?|Acceptance criteria)\s*:(.*?)(?:\bFollow-up:|$)", re.S | re.I)
# A row split from another keeps its verdict there: "... is in ID 12's comments".
REFERRAL = re.compile(r"\bin ID (\d+)'s comments|\bsee ID (\d+)", re.I)


def ac_count(text):
    """How many criteria a row states, read as the card shows them (ac_list):
    numbered (1)... or 1. ... in sequence, else bullet lines, else one if
    anything is written. An ID in brackets, "(168)", is not a criterion."""
    items = ac_list(text)
    numbered = [a for a in items if a["n"]]
    return len(numbered) or len(items)


def ac_items(text):
    """[(n, text, verdict)] for the AC part of a closure note, one per (n).

    A criterion's verdict is the last verdict word in its chunk: met,
    partial or not met; 'dropped' and 'n/a' count as met (deliberately set
    aside), and a chunk with no verdict word gives None. Text before the
    first (n) is kept as an unnumbered item when it says anything."""
    parts = re.split(r"\((\d+)\)", text)
    pieces = [(None, parts[0])] + [(parts[i], parts[i + 1]) for i in range(1, len(parts) - 1, 2)]
    out = []
    for n, chunk in pieces:
        if not chunk.strip():
            continue
        words = VERDICT_WORD.findall(chunk)
        v = None
        if words:
            w = words[-1].lower()
            v = "not met" if w == "not met" else "partial" if w.startswith("part") else "met"
        out.append((n, chunk.strip(), v))
    return out


AC_NUMBERING = (re.compile(r"\((\d+)\)"), re.compile(r"(?:(?<=\s)|^)(\d+)\.\s"))


def ac_list(text):
    """A row's acceptance criteria as [{'n', 't'}], for the card.

    Numbered as (1)... or 1. ...: a number starts a criterion only when it
    continues the sequence 1, 2, 3, so a stray "ID 61." mid-sentence does not
    split one. Otherwise bullet lines, one each; otherwise the prose, whole."""
    text = (text or "").strip()
    if not text:
        return []
    for pat in AC_NUMBERING:
        seq, want = [], 1
        for m in pat.finditer(text):
            if int(m.group(1)) == want:
                seq.append(m)
                want += 1
        if len(seq) >= 2 or (seq and seq[0].start() == 0):
            out = []
            if text[:seq[0].start()].strip():
                out.append({"n": None, "t": text[:seq[0].start()].strip()})
            for i, m in enumerate(seq):
                end = seq[i + 1].start() if i + 1 < len(seq) else len(text)
                out.append({"n": m.group(1), "t": text[m.end():end].strip()})
            return out
    lines = [l.strip() for l in text.split("\n") if l.strip()]
    if len(lines) > 1 and sum(l.startswith(("- ", "* ")) for l in lines) >= len(lines) - 1:
        return [{"n": None, "t": l[2:].strip() if l.startswith(("- ", "* ")) else l} for l in lines]
    return [{"n": None, "t": text}]


# --- Descriptions: a lead, then labelled parts (references/descriptions.md) --
#
# A label starts a line or a sentence, and may be bold as Todoist tasks write
# it (**Problem:**). Anything before the first label is the lead.

DESC_LABELS = ("Purpose", "Value", "Approach", "Problem", "Question", "Decides",
               "Symptom", "Cause", "Scope", "Not", "PRD")
DESC_LABEL = re.compile(r"(?:^|(?<=\n)|(?<=[.!?)]\s))\*{0,2}(%s)\*{0,2}\s*:\*{0,2}[ \t]*"
                        % "|".join(DESC_LABELS))


def desc_parts(text):
    """[{'h': label or '', 't': text}] for a row's description."""
    text = (text or "").strip()
    if not text:
        return []
    marks = list(DESC_LABEL.finditer(text))
    out = []
    if not marks or text[:marks[0].start()].strip():
        out.append({"h": "", "t": text[:marks[0].start() if marks else len(text)].strip()})
    for i, m in enumerate(marks):
        body = text[m.end(): marks[i + 1].start() if i + 1 < len(marks) else len(text)].strip()
        if body:
            out.append({"h": m.group(1), "t": body})
    return out


# --- Comments, read once so the card can show them as entries -------------
#
# Comments is a log of paragraphs, newest on top: a pinned closure note
# (`Closure 2026-Nov-2 (Done): What happened: ... AC: (1) ... - met. Follow-up:
# ...`), then dated entries written by `wbs.py` (`2026-Nov-3: ...`, or with a
# title, `2026-Nov-3 · Title: ...`). Rows written before that convention hold
# undated prose; it is shown as one block, as written.

ENTRY_HEAD = re.compile(r"(\d{4}-(?:[A-Za-z]{3}|\d{2})-\d{1,2})(?: · ([^:\n]+?))?:\s*(.*)", re.S)
CLOSURE_ENTRY = re.compile(r"Closure (\d{4}-[A-Za-z]{3}-\d{1,2}) \((Done|Cancelled)\):\s*(.*)", re.S)
CLOSURE_SECTION = re.compile(r"\b(What happened|Why|AC(?: status)?|Acceptance criteria|Follow-up)\s*:", re.I)
ENTRY_KINDS = (("Carried into", "carried"), ("Pulled into", "pulled in"),
               ("Closed out of", "closed out"),
               ("Worked outside the sprint", "outside sprint"), ("Split", "split"))
VERDICT_TAIL = re.compile(r"\s*[-–—]\s*(?:met|dropped|n/a)\.?\s*$", re.I)


def closure_sections(text):
    """The closure note's parts, in order: [{'h': heading, 't': text}], with
    the AC part as items {'n', 't', 'v'} so each criterion shows its verdict."""
    marks = list(CLOSURE_SECTION.finditer(text))
    if not marks:
        return [{"h": "", "t": text.strip()}]
    out = []
    if text[:marks[0].start()].strip():
        out.append({"h": "", "t": text[:marks[0].start()].strip()})
    for i, m in enumerate(marks):
        body = text[m.end(): marks[i + 1].start() if i + 1 < len(marks) else len(text)].strip()
        head = m.group(1)
        if head.lower().startswith(("ac", "acceptance")):
            items = [{"n": n, "t": VERDICT_TAIL.sub("", t), "v": v} for n, t, v in ac_items(body)]
            out.append({"h": "AC", "ac": items})
        else:
            out.append({"h": head[0].upper() + head[1:], "t": body.rstrip(".") + "." if body else ""})
    return out


def comment_entries(text):
    """[{'k': kind, 'd': date, 's': status, 'ti': title, 't': text, 'cs':
    closure sections}] for one row's Comments, in their stored order."""
    out = []
    for para in (p.strip() for p in (text or "").split("\n\n")):
        if not para:
            continue
        m = CLOSURE_ENTRY.match(para)
        if m:
            out.append({"k": "closure", "d": m.group(1), "s": m.group(2),
                        "cs": closure_sections(m.group(3))})
            continue
        m = ENTRY_HEAD.match(para)
        if m:
            body = m.group(3).strip()
            kind = next((k for prefix, k in ENTRY_KINDS if body.startswith(prefix)), "note")
            out.append({"k": kind, "d": m.group(1), "ti": (m.group(2) or "").strip(), "t": body})
        else:
            out.append({"k": "legacy", "t": para})
    return out


def verification(row):
    """{'state', 'closed_on', 'follow_up', 'follow_ids'} for one requirement.

    state: open | verified | partly met | not met | no verdict | referred (the
    verdict sits on the row this one was split from). A criterion's
    verdict is the last verdict word in its (n) chunk; the row's is the worst.
    'dropped' and 'n/a' count as met: a criterion deliberately set aside."""
    if row.get("Status") not in ("Done", "Cancelled"):
        return {"state": "open"}
    m = CLOSURE_HEAD.search(row.get("Comments") or "")
    if not m:
        return {"state": "no verdict", "closed_on": None}
    note = m.group(3)
    out = {"closed_on": m.group(1)}
    fu = re.search(r"Follow-up:\s*(.*)$", note, re.S)
    out["follow_up"] = fu.group(1).strip().rstrip(".") if fu else ""
    out["follow_ids"] = [n for grp in FOLLOW_ID.findall(out["follow_up"]) for n in re.findall(r"\d+", grp)]
    ac = AC_PART.search(note)
    if not ac:
        ref = REFERRAL.search(note)
        if ref:
            out["state"], out["referred_to"] = "referred", ref.group(1) or ref.group(2)
        else:
            out["state"] = "no verdict"
        return out
    worst = None
    for _, _, v in ac_items(ac.group(1)):
        if v is not None and (worst is None or VERDICT_RANK[v] > VERDICT_RANK[worst]):
            worst = v
    out["state"] = {"met": "verified", "partial": "partly met", "not met": "not met",
                    None: "no verdict"}[worst]
    return out


def verification_flags(row, v, closure_rule_from):
    """What needs action. `closure_rule_from` is the register's
    `closure_notes_from` setting: a closure before it is shown, not flagged."""
    flags = []
    staged = row.get("Sprint Planned") or row.get("Sprint Carried") or row.get("Horizon")
    if v["state"] == "open" and staged and not ac_count(row.get("Acceptance Criteria")):
        flags.append("committed or staged with no AC")
    if v["state"] == "no verdict" and row.get("Status") == "Done":
        closed = D.resolve(v.get("closed_on") or row.get("Actual End"))
        if closed and (not closure_rule_from or closed["start"] >= closure_rule_from):
            flags.append("closed with no AC verdict")
    if v["state"] in ("partly met", "not met"):
        fu = (v.get("follow_up") or "").lower()
        if not fu or fu.startswith("none"):
            flags.append("gap with no follow-up")
    return flags


def compute_stats(items):
    """Compute summary statistics."""
    stats = {
        'total': len(items),
        'done': 0, 'implementing': 0, 'not_started': 0,
        'backlog': 0, 'funnel': 0, 'cancelled': 0, 'no_status': 0,
        'total_effort': 0,
        'sprints': {},
        'statuses': {},
        'priorities': {},
        'types': {},
    }
    # Effort over leaves only: a parent's own estimate is the figure
    # its children replaced, so adding it would count the same work twice.
    parents = {str(it.get('Parent')) for it in items
               if it.get('Parent') not in (None, '') and it.get('Status') != 'Cancelled'}
    for it in items:
        own = 0 if str(it.get('ID')) in parents else (it.get('Estimated Effort (h)', 0) or 0)
        s = str(it.get('Status', 'No Status') or 'No Status')
        stats['statuses'][s] = stats['statuses'].get(s, 0) + 1
        if s == 'Done': stats['done'] += 1
        elif s == 'Implementing': stats['implementing'] += 1
        elif s == 'Not Started': stats['not_started'] += 1
        elif s == 'Portfolio Backlog': stats['backlog'] += 1
        elif s == 'Funnel': stats['funnel'] += 1
        elif s == 'Cancelled': stats['cancelled'] += 1
        else: stats['no_status'] += 1

        p = str(it.get('Priority', 'None') or 'None')
        stats['priorities'][p] = stats['priorities'].get(p, 0) + 1

        t = str(it.get('Type', '') or '')
        if t:
            stats['types'][t] = stats['types'].get(t, 0) + 1

        stats['total_effort'] += own

        # A row belongs to a sprint it was committed to, pulled into, or closed
        # in. Keying this on Sprint Planned alone hid every row a sprint
        # delivered without having committed it - which is every row of a
        # sprint whose planning session never ran.
        touched = [str(it.get(f)) for f in SPRINT_FIELDS
                   if str(it.get(f) or '').startswith('S')]
        touched += [str(s) for s in carried(it) if str(s).startswith('S')]
        # Effort and the done count land in one sprint only, or the totals
        # double-count a row that spans two: where it closed, else where it was
        # committed, else where it was pulled in.
        home = sprint_home(it)
        for sp in dict.fromkeys(touched):
            if sp not in stats['sprints']:
                stats['sprints'][sp] = {'items': [], 'effort': 0, 'done': 0}
            stats['sprints'][sp]['items'].append(it)
            if sp == home:
                stats['sprints'][sp]['effort'] += own
                if s == 'Done':
                    stats['sprints'][sp]['done'] += 1

    return stats


CSS = '''
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:system-ui,-apple-system,sans-serif;color:#1a1a2e;background:#fff;padding:24px;max-width:1200px;margin:0 auto}
.header{margin-bottom:24px;border-bottom:3px solid #4472C4;padding-bottom:12px}
.header h1{font-size:22px;color:#4472C4}
.header .sub{font-size:13px;color:#6b7280;margin-top:4px}
.kpi-strip{display:flex;gap:12px;margin-bottom:20px;flex-wrap:wrap}
.kpi{flex:1;min-width:110px;padding:14px 16px;border-radius:8px;border:1px solid #e5e7eb}
.kpi-val{font-size:28px;font-weight:700;line-height:1.2}
.kpi-label{font-size:12px;color:#6b7280;margin-top:2px}
.tabs{display:flex;gap:0;border-bottom:2px solid #e5e7eb;margin-bottom:16px;flex-wrap:wrap}
.tab{padding:8px 18px;cursor:pointer;font-size:13px;font-weight:600;color:#6b7280;border-bottom:2px solid transparent;margin-bottom:-2px;transition:.15s;user-select:none}
.tab:hover{color:#1a1a2e}
.tab.active{color:#4472C4;border-bottom-color:#4472C4}
.panel{display:none}.panel.active{display:block}
table{width:100%;border-collapse:collapse;font-size:12px}
th{background:#4472C4;color:#fff;padding:8px 6px;text-align:left;position:sticky;top:0;font-weight:600}
td{padding:6px;border-bottom:1px solid #e5e7eb;vertical-align:top}
tr:hover td{background:#f0f4ff}
.badge{display:inline-block;padding:2px 8px;border-radius:10px;font-size:11px;font-weight:600}
.b-done{background:#dcfce7;color:#166534}.b-impl{background:#dbeafe;color:#1e40af}
.b-ns{background:#f3f4f6;color:#374151}.b-bl{background:#fef3c7;color:#92400e}
.b-fn{background:#fce7f3;color:#9d174d}.b-cx-red{background:#fee2e2;color:#991b1b}.b-cx{background:#f3f4f6;color:#9ca3af;text-decoration:line-through}.b-no{background:#f9fafb;color:#9ca3af}
.sprint-section{margin-bottom:24px}
.btn.on{background:#4472C4;color:#fff;border-color:#4472C4}
.sep{display:inline-block;width:1px;height:18px;background:#e5e7eb;margin:0 6px;vertical-align:middle}
.sw{display:inline-block;width:14px;height:8px;border-radius:2px;vertical-align:middle;margin-right:4px}
.sw-base{background:#cbd5e1}.sw-plan{background:#4472C4}.sw-act{background:#22c55e}
.sw-derived{background:#c7d2fe;border:1px dashed #6366f1}
/* Freezing the date header needs the pane to own the vertical scroll as well.
   A box that scrolls horizontally is a scroll container on both axes, so a
   sticky header inside it can never stick to the page - it can only stick to
   this pane. Hence the height: the header and the name columns stay, the
   grid moves under them. */
.rm-scroll{overflow:auto;position:relative;max-height:72vh;border:1px solid #eef2f7;border-radius:6px}
.rm-inner{position:relative}
.rm-grid{position:absolute;right:0;top:0;bottom:0;pointer-events:none;z-index:0}
.rm-grid i{position:absolute;top:0;bottom:0;width:1px;background:#eef2f7}
/* The eye travels a long way from a name to its bars, and a hairline does not
   survive that trip. The band does the work; the rule just closes it off. */
.rm-row{display:flex;align-items:center;border-bottom:1px solid #eef2f7;min-height:30px;position:relative;z-index:1;background:#fff}
.rm-row.alt{background:#f6f8fb}
.rm-row:hover{background:#e8f0ff}
.rm-row:hover .rm-label{color:#1d4ed8}
.rm-label{width:286px;flex:none;font-size:12px;padding:4px 8px 4px 6px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;position:sticky;left:4px;background:inherit;z-index:3}
.rm-track{flex:1;position:relative;height:26px;overflow:hidden}
.rm-lane{position:relative;height:7px;margin-top:1.5px;z-index:1}
.rm-bar{position:absolute;height:7px;border-radius:2px;font-size:9px;line-height:7px;color:#fff;padding-left:3px;overflow:hidden;white-space:nowrap}
.rm-bar.b-base{background:#cbd5e1;color:#475569}
.rm-bar.b-plan{background:#4472C4}
.rm-bar.b-act{background:#22c55e}
.rm-bar.derived{background:#c7d2fe;border:1px dashed #6366f1;color:#3730a3}
.rm-bar.b-act.derived{background:#bbf7d0;border-color:#16a34a;color:#166534}
.rm-bar.fromsprint{outline:1px dotted rgba(0,0,0,.35);outline-offset:-1px}
.rm-bar.open{border-right:2px dotted #1a1a2e;border-top-right-radius:0;border-bottom-right-radius:0}
/* The slip band sits under the bars, spanning promised-end to actual-end.
   `from` is the dotted edge where it was promised; `to` is the arrow where
   it now lands. */
.rm-band{position:absolute;top:0;bottom:0;z-index:0;border-radius:2px}
.rm-band.late{background:repeating-linear-gradient(135deg,rgba(220,38,38,.13) 0 5px,rgba(220,38,38,.05) 5px 10px)}
.rm-band.early{background:repeating-linear-gradient(135deg,rgba(22,163,74,.13) 0 5px,rgba(22,163,74,.05) 5px 10px)}
.rm-band i{position:absolute;top:0;bottom:0;width:0}
.rm-band .from{left:0;border-left:1px dashed currentColor}
.rm-band .to{right:0;border-left:1px solid currentColor}
.rm-band .to:after{content:'';position:absolute;right:-1px;top:50%;margin-top:-3px;
  border:3px solid transparent;border-right:0;border-left:4px solid currentColor}
.rm-band.late{color:#dc2626}.rm-band.early{color:#16a34a}
.rm-band b{position:absolute;right:6px;top:50%;margin-top:-6px;font-size:9px;font-weight:700;
  line-height:12px;padding:0 3px;border-radius:6px;background:currentColor;color:#fff;opacity:.85}
.rm-band.early .to:after{right:auto;left:-1px;border-right:4px solid currentColor;border-left:0}
.rm-band.early .to{right:auto;left:0}
.rm-band.early .from{left:auto;right:0}
.sw-slip{background:repeating-linear-gradient(135deg,rgba(220,38,38,.35) 0 4px,rgba(220,38,38,.12) 4px 8px)}
.rm-st{width:4px;flex:none;align-self:stretch;position:sticky;left:0;z-index:4}
.rm-st.leg{display:inline-block;width:9px;height:9px;border-radius:2px;align-self:auto;position:static;margin:0 2px 0 8px}
.rm-pg{width:112px;flex:none;position:sticky;left:290px;background:inherit;z-index:3;padding-right:8px}
.pg{display:flex;flex-direction:column;gap:1px}
.pg-bar{height:5px;background:#eef2f7;border-radius:3px;overflow:hidden}
.pg-fill{display:block;height:100%;background:#4472C4;border-radius:3px}
.pg-fill.full{background:#22c55e}
.pg-num{font-size:11px;font-weight:700;color:#4472C4;line-height:1.1}
.pg-num.full{color:#16a34a}
.pg-sub{font-size:9px;color:#9ca3af;line-height:1.1}
.rm-done{position:absolute;left:0;top:0;bottom:0;background:rgba(255,255,255,.55);border-right:1px solid rgba(255,255,255,.9)}
.rm-sum{display:flex;align-items:center;gap:12px;margin:10px 0 6px;padding:10px 14px;border:1px solid #e5e7eb;border-radius:8px;background:#fafbfc}
.rm-sum-bar{flex:none;width:220px;height:10px;background:#eef2f7;border-radius:5px;overflow:hidden}
.rm-sum-bar i{display:block;height:100%;background:linear-gradient(90deg,#22c55e,#4472C4)}
.rm-sum-txt{font-size:13px}.rm-sum-txt b{font-size:17px;color:#4472C4}
.rm-head{position:sticky;top:0;z-index:5;background:#fff;box-shadow:0 1px 0 #4472C4,0 3px 6px -4px rgba(0,0,0,.35)}
.rm-head .rm-label,.rm-head .rm-pg{font-weight:700;color:#4472C4;font-size:11px;z-index:6;background:#fff}
.rm-head{background:#fff}.rm-head:hover{background:#fff}
.rm-head .rm-st{z-index:7;background:#fff}
.rm-head .rm-track{background:transparent}
/* The pinned columns need an edge too, or bars slide under them invisibly. */
.rm-pg{box-shadow:6px 0 6px -6px rgba(0,0,0,.25)}
.est{color:#6b7280;font-size:11px}
.muted-s{color:#6b7280;font-size:12px}
.slip{font-weight:600}.slip-late{color:#dc2626}.slip-early{color:#16a34a}.slip-ok{color:#6b7280}
.slip-n{color:#b45309;font-weight:700}
.hz{display:inline-block;padding:1px 6px;border-radius:8px;background:#eef2ff;color:#4338ca;font-size:10px;font-weight:600;margin-right:4px}
.rm-head .rm-track{height:20px}
.rm-tick{position:absolute;top:0;height:20px;border-left:1px solid #e5e7eb;font-size:10px;color:#6b7280}
.rm-tick span{padding-left:4px;white-space:nowrap}
.rm-msline{position:absolute;right:0;top:0;bottom:0;pointer-events:none;z-index:1}
.rm-msline i{position:absolute;top:0;bottom:0;width:0;border-left:1px dotted #7c3aed;opacity:.5}
.rm-group{font-size:10px;font-weight:700;color:#6d28d9;text-transform:uppercase;letter-spacing:.06em;padding:8px 10px 2px;position:sticky;left:0}
.rm-msrow .rm-track{min-height:22px}
.ms-dia{position:absolute;top:50%;width:10px;height:10px;transform:translate(-50%,-50%) rotate(45deg);border:2px solid #6d28d9;background:#fff;z-index:3;box-sizing:border-box}
.ms-dia.at{background:#6d28d9}.ms-dia.at.reached{background:#16a34a;border-color:#16a34a}.ms-dia.at.late{background:#dc2626;border-color:#dc2626}
.ms-dia.leg{position:relative;display:inline-block;top:auto;transform:rotate(45deg);margin:0 4px 0 8px;vertical-align:middle}
.rel-sq{position:absolute;top:50%;width:10px;height:10px;transform:translate(-50%,-50%);border:2px solid #0f766e;background:#fff;z-index:3;box-sizing:border-box}
.rel-sq.at{background:#0f766e}.rel-sq.at.reached{background:#16a34a;border-color:#16a34a}.rel-sq.at.late{background:#dc2626;border-color:#dc2626}
.rel-sq.leg{position:relative;display:inline-block;top:auto;transform:none;margin:0 4px 0 8px;vertical-align:middle}
.rel-b{display:inline-block;font-size:10px;font-weight:600;padding:1px 6px;border-radius:8px;margin-left:6px;vertical-align:middle;white-space:nowrap}
.rel-in{background:#dcfce7;color:#166534}.rel-moved{background:#e0e7ff;color:#3730a3}
.rel-deferred{background:#fef3c7;color:#92400e}.rel-undecided{background:#f3f4f6;color:#4b5563;border:1px dashed #9ca3af}
.rel-line{margin:6px 0 10px;font-size:12px;line-height:1.9}.rel-line .rel-b{margin-left:2px}.rel-line .muted{margin-left:6px}
.rel-f{border:1px solid transparent;cursor:pointer;font-family:inherit;opacity:.6}.rel-f:hover{opacity:.85}.rel-f.on{opacity:1;border-color:currentColor}.rel-f.rel-undecided{border:1px dashed #9ca3af}.rel-f.rel-undecided.on{border-color:#4b5563}
.rel-all{background:#f3f4f6;color:#374151}
.ms-id{color:#6d28d9}.ms-stage{font-size:10px;font-weight:700;background:#ede9fe;color:#5b21b6;border-radius:8px;padding:1px 6px}
.ms-state{font-size:11px;color:#1d4ed8}.ms-state.late{color:#b91c1c}.ms-state.reached{color:#15803d}.ms-state.nowork{color:#6b7280}
.jy{padding:8px 20px}.jy h4{margin:6px 0;font-size:13px;color:#334155}
.jy-table{border-collapse:collapse;width:100%}.jy-table th,.jy-table td{font-size:12px;padding:5px 8px;border-bottom:1px solid #eef2f7;text-align:left;vertical-align:top}
.jy-sub{font-weight:400;color:#6b7280;font-size:10px}.jy-done{color:#15803d;font-weight:600}.jy-none{color:#9ca3af}
.rm-nowline{position:absolute;right:0;top:0;bottom:0;pointer-events:none;z-index:2}
.rm-nowline i{position:absolute;top:0;bottom:0;width:0;border-left:2px dashed #0f766e;opacity:.75}
.rm-now-lab{position:absolute;top:1px;transform:translateX(-50%);font-size:9px;font-weight:700;
  color:#fff;background:#0f766e;padding:1px 5px;border-radius:7px;white-space:nowrap;z-index:2}
.rm-undated .rm-row{padding-right:8px}
.rm-empty{display:flex;align-items:center;gap:4px;padding-left:8px;color:#cbd5e1}
.rm-undated{margin-top:18px;padding-top:10px;border-top:2px dashed #e5e7eb}
.rm-undated h3{font-size:13px;color:#b45309;margin-bottom:6px}
.sprint-header{display:flex;align-items:center;gap:10px;padding:10px 0;border-bottom:2px solid #4472C4;margin-bottom:8px}
.sprint-name{font-size:16px;font-weight:700}
.sprint-meta{font-size:12px;color:#6b7280}
/* Sprints: the trend across sprints, then each sprint newest first. */
.sp-toggle{cursor:pointer}
.sp-toggle:hover .sprint-name{color:#4472C4}
.sp-trend{border:1px solid #e5e7eb;border-radius:8px;padding:14px 16px;margin-bottom:20px}
.sp-cols{display:flex;gap:22px;align-items:flex-end;height:130px;overflow-x:auto;padding-top:16px}
.sp-col{display:flex;flex-direction:column;align-items:center;gap:4px;flex:none;height:100%}
.sp-bars{flex:1;display:flex;align-items:flex-end;gap:3px}
.sp-bars i{display:block;width:20px;position:relative;border-radius:3px 3px 0 0;min-height:2px}
.sp-bars i span{position:absolute;bottom:100%;left:50%;transform:translateX(-50%);font-size:10px;color:#6b7280;font-style:normal;white-space:nowrap}
.sp-trend i.c{background:#c7d4ef}.sp-trend i.d{background:#22c55e}
.sp-lbl{font-size:11px;color:#374151;white-space:nowrap}
.sp-lbl.now{color:#4472C4;font-weight:600}
.sp-key{display:flex;flex-wrap:wrap;gap:6px 14px;font-size:11px;color:#6b7280;margin-top:8px}
.sp-key i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:4px;vertical-align:-1px}
/* Roles and people */
.role-b{display:inline-flex;align-items:center;gap:4px;font-size:10px;font-weight:600;padding:0 6px;border-radius:8px;margin-left:6px;border:1px solid var(--rc);color:#374151;background:#fff;white-space:nowrap;vertical-align:1px}
.role-b::before{content:'';width:7px;height:7px;border-radius:50%;background:var(--rc)}
.role-b.inh{border-style:dashed;color:#6b7280}
.pp{border:1px solid #e5e7eb;border-radius:8px;padding:12px 14px;margin:10px 0}
.pp-row{display:grid;grid-template-columns:minmax(80px,140px) 1fr auto;gap:10px;align-items:center;margin:6px 0}
.pp-name{font-size:13px;font-weight:600}
.pp-bar{display:flex;gap:2px;height:14px;min-width:100px}
.pp-bar i{display:block;min-width:3px}
.pp-bar i:first-child{border-radius:4px 0 0 4px}.pp-bar i:last-child{border-radius:0 4px 4px 0}.pp-bar i:only-child{border-radius:4px}
.pp-fig{font-size:12px;color:#374151;white-space:nowrap}
.rt-cols{height:170px}
.rt-stack{width:26px;display:flex;flex-direction:column-reverse;gap:2px;min-height:2px}
.rt-stack i{display:block;min-height:2px}
.rt-stack i:last-child{border-radius:4px 4px 0 0}
.rt-rp{font-size:10px;color:#6b7280;white-space:nowrap;min-height:13px}
@media (max-width:640px){.pp-row{grid-template-columns:1fr}}
.sp-group{font-size:12px;font-weight:600;color:#374151;margin:12px 0 6px}
.sp-group span{color:#6b7280;font-weight:400}
.chart-row{display:flex;gap:16px;flex-wrap:wrap;margin-bottom:20px}
.chart-box{flex:1;min-width:220px;padding:16px;border:1px solid #e5e7eb;border-radius:8px}
.chart-title{font-size:13px;font-weight:600;margin-bottom:12px}
.bar-row{display:flex;align-items:center;gap:8px;margin-bottom:6px}
.bar-label{width:90px;font-size:11px;text-align:right;flex-shrink:0}
.bar-track{flex:1;height:22px;background:#e5e7eb;border-radius:4px;overflow:hidden}
.bar-fill{height:100%;border-radius:4px;display:flex;align-items:center;padding:0 6px;font-size:10px;color:#fff;font-weight:600;min-width:fit-content}
.legend{margin-bottom:12px;font-size:12px;color:#6b7280}
.legend span{display:inline-block;width:12px;height:12px;border-radius:2px;vertical-align:middle;margin-right:4px}
.filters{display:flex;gap:8px;margin-bottom:14px;flex-wrap:wrap;align-items:center}
.filters select{padding:5px 10px;border:1px solid #e5e7eb;border-radius:4px;font-size:12px;background:#fff;color:#1a1a2e;cursor:pointer}
.filters select:focus{outline:none;border-color:#4472C4}
.btn{padding:4px 10px;border:1px solid #d1d5db;border-radius:4px;font-size:11px;background:#fff;color:#374151;cursor:pointer;user-select:none}
.btn:hover{background:#f0f4ff;border-color:#4472C4}
.twisty{display:inline-block;width:14px;cursor:pointer;color:#6b7280;user-select:none;font-size:10px}
/* Breakdown: a level-1 row is a section band; below it, a guide line per level
   shows which rows are siblings, and a wrapped title stays under its own level. */
.tree-l1>td{background:#dfe7f7;border-top:2px solid #4472C4;border-bottom-color:#c9d5ee}
.tcell{position:relative}
.tcell .ti{display:flex;gap:4px;align-items:flex-start}
.tcell .ti>.twisty,.tcell .ti>.leafdot{flex:none;width:14px;text-align:center}
.tcell .tt{min-width:0}
.guide{position:absolute;top:0;bottom:-1px;border-left:1px solid #c9d3e3}
.twisty:hover{color:#4472C4}
.leafdot{display:inline-block;width:14px;color:#d1d5db;user-select:none}
.kdtag{background:#fef3c7;color:#92400e;padding:1px 6px;border-radius:8px;font-size:10px;font-weight:700;margin-left:6px}
.muted{color:#6b7280;font-size:12px;margin-top:10px}
/* ID is the one identifier that never moves - Code is renumbered from the
   tree, and Parent holds an ID for that reason. Shown everywhere Code is, so
   a row stays quotable across a renumber. */
.idcell{color:#6b7280;font-size:12px;font-variant-numeric:tabular-nums;white-space:nowrap}
/* ID doubles as the way in to a row's full record. Clicking a title would be
   the obvious target, but the tree indents titles and the roadmap truncates
   them, while the ID sits in the same place in every view. */
.idbtn{color:#4472C4;font-size:12px;font-variant-numeric:tabular-nums;white-space:nowrap;
  background:none;border:none;padding:0;cursor:pointer;text-decoration:underline;
  text-decoration-style:dotted;text-underline-offset:2px;font-family:inherit}
.idbtn:hover{color:#1a1a2e;background:#eef2ff;border-radius:3px}
.backdrop{position:fixed;inset:0;background:rgba(15,23,42,.45);display:flex;
  align-items:flex-start;justify-content:center;padding:40px 16px;z-index:50;overflow-y:auto}
.sheet{background:#fff;border-radius:10px;max-width:860px;width:100%;
  box-shadow:0 20px 50px rgba(0,0,0,.3);padding:0 0 8px}
.sheet-head{position:sticky;top:0;background:#fff;border-bottom:2px solid #4472C4;
  padding:16px 20px 12px;border-radius:10px 10px 0 0;display:flex;gap:12px;align-items:flex-start}
.sheet-head h3{font-size:17px;color:#1a1a2e;flex:1;line-height:1.35}
.sheet-head .x{background:none;border:none;font-size:22px;line-height:1;cursor:pointer;
  color:#6b7280;padding:0 4px}
.sheet-head .x:hover{color:#1a1a2e}
.sheet-sub{font-size:12px;color:#6b7280;margin-top:4px;display:flex;flex-wrap:wrap;gap:4px 8px;align-items:center}
/* Where a card sits: the levels above it as links, its children listed. */
.crumbs{font-size:12px;color:#6b7280;display:flex;flex-wrap:wrap;gap:2px 4px;align-items:center;margin-bottom:4px}
.linkbtn{font:inherit;font-size:11.5px;color:#4472C4;background:none;border:1px solid #e5e7eb;border-radius:5px;padding:1px 7px;cursor:pointer}
.linkbtn:hover,.linkbtn:focus-visible{background:#eef2ff;outline:none}
.backbtn{font:inherit;font-size:12px;color:#6b7280;background:none;border:none;padding:0;cursor:pointer}
.backbtn:hover{color:#1a1a2e}
.copied{font-size:11px;color:#166534}
.kids{display:grid;gap:4px;margin-top:2px;white-space:normal}
.kid{display:grid;grid-template-columns:auto 1fr auto auto;gap:8px;align-items:center;font-size:12.5px;padding:5px 8px;background:#f8fafc;border-radius:6px}
.kid .t{min-width:0;overflow-wrap:anywhere}
.kid .h{color:#6b7280;font-variant-numeric:tabular-nums;font-size:11.5px}
.chips{display:flex;flex-wrap:wrap;gap:6px;padding:12px 20px 4px}
.chip{font-size:11px;background:#f1f5f9;color:#334155;border-radius:999px;padding:3px 9px}
.chip b{color:#0f172a;font-weight:600}
.sheet dl{padding:8px 20px 0;margin:0}
.sheet dt{font-size:11px;text-transform:uppercase;letter-spacing:.04em;color:#6b7280;
  margin-top:14px;font-weight:600}
.sheet dd{margin:4px 0 0;font-size:13px;line-height:1.5;color:#1a1a2e;white-space:pre-wrap}
/* Description: a lead and labelled parts, light formatting. */
.sheet dd.desc{white-space:normal}
.desc p{margin:0 0 6px}
.desc p:last-child{margin-bottom:0}
.desc ul{margin:2px 0 6px;padding-left:18px}
.desc li{margin:2px 0}
.desc code{font-size:12px;background:#f1f5f9;border-radius:4px;padding:0 4px}
.dsec + .dsec{margin-top:8px}
.desc details.more{margin-top:8px}
.desc details.more>summary{cursor:pointer;color:#4472C4;font-size:12px}
.desc details.more[open]>summary{margin-bottom:6px}
/* Acceptance criteria: one per line, numbered, with the verdict once closed. */
.sheet dd.acl-dd{white-space:normal}
.acl{list-style:none;margin:2px 0 0;padding:0}
.acl li{display:grid;grid-template-columns:22px 1fr auto;gap:8px;align-items:start;padding:6px 10px 6px 6px;margin:4px 0;background:#f8fafc;border-radius:6px}
.acn{font-weight:700;color:#4472C4;font-size:12px;text-align:right;line-height:1.6}
.act{font-size:13px;line-height:1.5;overflow-wrap:anywhere}
.acl .v{padding:2px 7px;margin-top:1px}
/* Comments: one block per entry, the closure note pinned and distinct. */
.sheet dd.cm-list{white-space:normal}
.cm{border-left:3px solid #e5e7eb;padding:7px 10px 8px;margin:8px 0;background:#fff;border-radius:0 6px 6px 0}
.cm + .cm{margin-top:10px}
.cm-closure{border-left-color:#16a34a;background:#f0fdf4}
.cm-closure.cm-cancelled{border-left-color:#94a3b8;background:#f8fafc}
.cm-legacy{border-left-style:dashed}
.cm-head{display:flex;flex-wrap:wrap;gap:4px 8px;align-items:baseline;font-size:12px;color:#374151}
summary.cm-head{cursor:pointer;list-style:none}
summary.cm-head::-webkit-details-marker{display:none}
summary.cm-head::before{content:'\\25B8';color:#9ca3af;font-size:11px;width:10px}
details[open]>summary.cm-head::before{content:'\\25BE'}
details[open] .cm-snip{display:none}
.cm-tag{font-size:10px;font-weight:700;text-transform:uppercase;letter-spacing:.05em;border-radius:4px;padding:1px 6px;background:#f1f5f9;color:#475569}
.tag-closure{background:#dcfce7;color:#166534}
.cm-cancelled .tag-closure{background:#e2e8f0;color:#334155}
.tag-pulled-in{background:#fef3c7;color:#92400e}
.tag-carried{background:#fee2e2;color:#991b1b}
.tag-split{background:#e0e7ff;color:#3730a3}
.tag-closed-out{background:#f3e8ff;color:#6b21a8}
.tag-outside-sprint{background:#f3e8ff;color:#6b21a8}
.cm-date{font-weight:700;color:#1a1a2e}
.cm-title{font-weight:600;color:#1a1a2e}
.cm-snip{color:#6b7280;flex-basis:100%;margin-left:18px;font-size:12px}
.cm-body{font-size:13px;line-height:1.55;margin-top:4px;white-space:pre-wrap;overflow-wrap:anywhere}
.cm-sec{font-size:13px;line-height:1.55;margin-top:7px;overflow-wrap:anywhere}
.cm-sl{display:block;font-size:10px;font-weight:700;text-transform:uppercase;letter-spacing:.05em;color:#6b7280;margin-bottom:1px}
.cm-ac{list-style:none;margin:2px 0 0;padding:0}
.cm-ac li{display:grid;grid-template-columns:72px 1fr;gap:8px;margin:4px 0;align-items:start}
.v{font-size:10px;font-weight:700;text-transform:uppercase;letter-spacing:.04em;border-radius:4px;padding:2px 0;text-align:center;margin-top:2px}
.v-met{background:#dcfce7;color:#166534}
.v-partial{background:#fef3c7;color:#92400e}
.v-not-met{background:#fee2e2;color:#991b1b}
.v-none{background:#f1f5f9;color:#475569}
.idlink{font:inherit;color:#4472C4;background:none;border:none;padding:0;cursor:pointer;text-decoration:underline dotted;text-underline-offset:2px}
.idlink:hover,.idlink:focus-visible{text-decoration-style:solid;outline:none}
.sheet .datebox{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));
  gap:8px;padding:10px 20px 0}
.sheet .datebox div{background:#f8fafc;border-radius:6px;padding:8px 10px;font-size:12px}
.sheet .datebox span{display:block;color:#6b7280;font-size:10px;text-transform:uppercase;
  letter-spacing:.04em;margin-bottom:2px}
/* Current Sprint: lanes by deliverable, columns by status. */
.kb-head{display:flex;flex-wrap:wrap;align-items:center;gap:8px 14px;padding:10px 0;border-bottom:2px solid #4472C4;margin-bottom:8px}
.kb-head select{padding:4px 8px;border:1px solid #e5e7eb;border-radius:4px;font-size:12px;background:#fff;color:#1a1a2e}
.kb-figs{display:flex;flex-wrap:wrap;gap:4px 18px;font-size:12px;color:#374151;margin-bottom:14px}
.kb-figs b{color:#1a1a2e}
.kb-cols{display:grid;grid-template-columns:repeat(3,minmax(0,1fr))}
.kb-colheads{gap:0;position:sticky;top:0;z-index:5;background:#fff;padding:4px 0}
.kb-colhead{font-size:11px;font-weight:700;color:#4472C4;text-transform:uppercase;letter-spacing:.05em;padding:6px 10px;border-bottom:2px solid #dbe4f3}
.kb-colhead span{color:#6b7280;font-weight:400;text-transform:none;letter-spacing:0;margin-left:8px}
.kb-lane{margin-top:12px;border:1px solid #e5e7eb;border-radius:8px;overflow:hidden}
.kb-lanehead{display:flex;align-items:center;gap:10px;padding:8px 12px;background:#f6f8fb;border-bottom:1px solid #e5e7eb}
.kb-lanehead .t{font-weight:700;font-size:13px;flex:1;min-width:0}
.kb-lanehead .h{font-size:11px;color:#6b7280;white-space:nowrap}
.kb-lanehead .pgw{width:110px;flex:none}
.kb-cell{padding:8px;display:flex;flex-direction:column;gap:8px;min-height:44px}
.kb-cell+.kb-cell{border-left:1px dashed #e5e7eb}
.kb-card{background:#fff;border:1px solid #e5e7eb;border-left:4px solid #e5e7eb;border-radius:6px;padding:7px 9px;font-size:12px;box-shadow:0 1px 2px rgba(0,0,0,.05)}
.kb-card.cx{opacity:.55}.kb-card.cx .kb-title{text-decoration:line-through}
.kb-cols.four{grid-template-columns:repeat(4,minmax(0,1fr))}
.kb-out{display:inline-block;margin-top:5px;font-size:11px;font-weight:700;padding:1px 7px;border-radius:8px;background:#f1f5f9;color:#475569}
.kb-out.o-carry{background:#dbeafe;color:#1e40af}.kb-out.o-land{background:#ccfbf1;color:#115e59}
.kb-out.o-park{background:#fef3c7;color:#92400e}.kb-out.o-drop{background:#e5e7eb;color:#374151}
.kb-out.o-later{background:#dcfce7;color:#166534}
.kb-progress{margin:6px 0 10px;padding:6px 10px;border-radius:6px;font-size:12px;background:#fef3c7;color:#92400e}
.kb-progress.done{background:#dcfce7;color:#166534}
.journey{font-size:12px;color:#374151;margin:6px 0 2px}.journey b{color:#6b7280;font-weight:600;margin-right:6px}
.kb-top{display:flex;justify-content:space-between;align-items:center;gap:6px}
.kb-title{font-weight:600;margin:3px 0 2px;line-height:1.35}
/* A card names its direct parent only, on one line; the full chain is in the details. */
.kb-path{font-size:11px;color:#6b7280;line-height:1.5;display:flex;gap:3px;min-width:0;overflow:hidden}
.kb-path .idbtn{font-size:11px;min-width:0;overflow:hidden;text-overflow:ellipsis;text-align:left}
.kb-meta{font-size:11px;color:#6b7280;margin-top:4px}
.kb-tag{font-size:10px;font-weight:700;padding:1px 7px;border-radius:8px;background:#ede9fe;color:#5b21b6;white-space:nowrap}
.kb-tag.pull{background:#ffedd5;color:#9a3412}
.kb-flag{margin-top:5px;font-size:11px;color:#b45309;font-weight:600}
.kb-empty{color:#d1d5db;font-size:11px;text-align:center;padding:8px 0}
@media (max-width:700px){
  body{padding:16px}
  .kb-cols,.kb-cols.four{grid-template-columns:1fr}
  .kb-colheads{display:none}
  .kb-cell+.kb-cell{border-left:none;border-top:1px dashed #e5e7eb}
  .kb-cell::before{content:attr(data-col);font-size:10px;font-weight:700;color:#4472C4;text-transform:uppercase;letter-spacing:.05em}
  .kb-lanehead{flex-wrap:wrap}
}
@media print{.backdrop{display:none}}
.warn{color:#b91c1c}
.timestamp{margin-top:24px;padding-top:12px;border-top:1px solid #e5e7eb;font-size:11px;color:#6b7280;text-align:right}
'''

# Plain string, not an f-string: the JS keeps its own braces. Values are
# injected through the __PLACEHOLDER__ markers at the bottom of this module.
JS = '''
const DATA=__ITEMS__;
const S=__STATS__;
const SPRINTS=__SPRINTS__;
const BOARDS=__BOARDS__;
const MILESTONES=__MILESTONES__;
const JOURNEYS=__JOURNEYS__;
const RELEASES=__RELEASES__;      // each release, with its state and counts from wbs.py
const SCOPE=__SCOPE__;            // row ID -> release ID -> {s state, l label, src source, pool counted}
const PEOPLE=__PEOPLE__;          // roles, team, per-sprint people figures and owners, from wbs.py

let activeTab='tree';
let showCancelled=false;   // R28: kept deliberately, noise by default
let zoom='month';          // day | month | quarter | sprint
const collapsed=new Set();        // node ids whose children are hidden

/* ---------- tree plumbing, shared by Breakdown and Roadmap ---------- */

const byId=new Map(DATA.map(d=>[String(d.id),d]));
const kids=new Map();
DATA.forEach(d=>{
  const k=(d.pa===null||d.pa===undefined)?null:String(d.pa);
  const key=(k!==null&&byId.has(k))?k:null;     // orphan parents become roots
  if(!kids.has(key))kids.set(key,[]);
  kids.get(key).push(d);
});
const byCode=(a,b)=>String(a.c).localeCompare(String(b.c),undefined,{numeric:true});
kids.forEach(v=>v.sort(byCode));
/* Cancelled work is kept on purpose - the status exists so a dropped item
   keeps the record of why - but it is noise in the common case, and on a
   roadmap it draws bars for work that will never happen. Hidden by default,
   never hidden permanently. */
// A row's category is its own, else its nearest categorised ancestor's:
// categorising the deliverables is enough. Computed here, never stored.
function effCat(d){
  let c=d;const seen=new Set();
  while(c&&!seen.has(String(c.id))){seen.add(String(c.id));if(c.cat)return {v:c.cat,from:c===d?null:c};c=byId.get(String(c.pa));}
  return {v:'',from:null};
}
const OTHER='~other';
let catFilter='',catKeep=null;     // the rows in the chosen category, and their ancestors for context
function setCat(v){
  catFilter=v;catKeep=null;
  if(v){catKeep=new Set();DATA.forEach(d=>{if((effCat(d).v||OTHER)!==v)return;let c=d;
    while(c&&!catKeep.has(String(c.id))){catKeep.add(String(c.id));c=byId.get(String(c.pa));}});}
  render();
}
function catSelect(){
  const found=[...new Set(DATA.map(d=>effCat(d).v).filter(Boolean))];
  if(!found.length&&!(S.categories||[]).length)return '';
  const list=[...(S.categories||[]),...found.filter(c=>!(S.categories||[]).includes(c)).sort()];
  const opt=(v,l)=>`<option value="${esc(v)}"${catFilter===v?' selected':''}>${esc(l)}</option>`;
  return `<span class="sep"></span><select title="Show one category, with the rows above it for context" onchange="setCat(this.value)">${opt('','All categories')}${list.map(c=>opt(c,c)).join('')}${opt(OTHER,'Other (none)')}</select>`;
}
/* Roles: who would traditionally do a row's work; Owner is who did
   it. A row without a role takes its nearest ancestor's, as Category does.
   Colours follow the register's role list in the palette's fixed order, so a
   role keeps its colour in every view and in the reports; past eight roles
   the rest share one grey, and untagged work is a lighter grey. */
const NO_ROLE='No role';
const ROLES=(()=>{const l=[...(PEOPLE.roles||[])];DATA.forEach(d=>{if(d.rl&&!l.includes(d.rl))l.push(d.rl);});return l;})();
function roleColor(r){return (PEOPLE.colours||{})[r]||'#8a8984';}   // wbs.role_colours, as the reports use
function effRole(d){
  let c=d;const seen=new Set();
  while(c&&!seen.has(String(c.id))){seen.add(String(c.id));if(c.rl)return {v:c.rl,from:c===d?null:c};c=byId.get(String(c.pa));}
  return {v:'',from:null};
}
let roleFilter='',roleKeep=null;
function setRole(v){
  roleFilter=v;roleKeep=null;
  if(v){roleKeep=new Set();DATA.forEach(d=>{if((effRole(d).v||NO_ROLE)!==v)return;let c=d;
    while(c&&!roleKeep.has(String(c.id))){roleKeep.add(String(c.id));c=byId.get(String(c.pa));}});}
  render();
}
function roleSelect(){
  if(!ROLES.length)return '';
  const opt=(v,l)=>`<option value="${esc(v)}"${roleFilter===v?' selected':''}>${esc(l)}</option>`;
  return `<span class="sep"></span><select title="Show one role's work, with the rows above it for context" onchange="setRole(this.value)">${opt('','All roles')}${ROLES.map(r=>opt(r,r)).join('')}${opt(NO_ROLE,'No role')}</select>`;
}
function roleBadge(d){
  const e=effRole(d);if(!e.v)return '';
  return `<span class="role-b${e.from?' inh':''}" style="--rc:${roleColor(e.v)}" title="Role: ${esc(e.v)}${e.from?' (from '+esc(e.from.t||e.from.id)+')':''}">${esc(e.v)}</span>`;
}
function ownerOf(d){if(d.o)return {v:d.o,src:''};const o=(PEOPLE.owners||{})[String(d.id)];return o?{v:o[0],src:o[1]}:{v:'',src:''};}
function ownerCell(d){const o=ownerOf(d);return o.v?(o.src?`<span class="muted" title="Owner ${esc(o.src)}">${esc(o.v)}</span>`:esc(o.v)):'-';}
function roleKey(roles){return `<div class="sp-key">${roles.map(r=>`<span><i style="background:${roleColor(r)}"></i>${esc(r)}</span>`).join('')}</div>`;}
// One person's hours as one bar, a segment per role as wide as its share.
function shareBar(roles,total){
  return `<div class="pp-bar">${roles.filter(r=>r[1]>0).map(([r,h])=>`<i style="flex:${h};background:${roleColor(r)}" title="${esc(r)}: ${h}h (${total?Math.round(h/total*100):0}%)"></i>`).join('')}</div>`;
}
function peoplePanel(sp){
  const f=(PEOPLE.sprints||{})[sp];if(!f)return '';
  const used=ROLES.concat([NO_ROLE]).filter(r=>f.people.some(p=>p.r.some(x=>x[0]===r&&x[1]>0)));
  return `<div class="pp"><div class="chart-title">Hours delivered, by person and role</div>${f.people.map(p=>`<div class="pp-row"><div class="pp-name">${esc(p.n)}</div>${shareBar(p.r,p.h)}
    <div class="pp-fig">${p.h}h &middot; ${p.rp} role${p.rp===1?'':'s'}</div></div>`).join('')}
    ${roleKey(used)}</div>`;
}
/* Analytics: the role mix sprint by sprint, as stacked columns in the trend's
   style, with the roles played over each. A person picker when the team has
   more than one member. */
let rolePerson='';
function roleTrend(){
  const list=SPRINTS.filter(s=>(PEOPLE.sprints||{})[s.Sprint]);
  if(!list.length)return '';
  const cols=list.map(s=>{
    const f=PEOPLE.sprints[s.Sprint],ps=rolePerson?f.people.filter(p=>p.n===rolePerson):f.people;
    const m={},played=new Set();
    ps.forEach(p=>p.r.forEach(([r,h])=>{m[r]=(m[r]||0)+h;if(r!==NO_ROLE&&h>0)played.add(r);}));
    const h=Math.round(Object.values(m).reduce((a,b)=>a+b,0)*100)/100;
    return {s:s.Sprint,m,h,rp:played.size};
  });
  const mx=Math.max(1,...cols.map(c=>c.h));
  const used=ROLES.concat([NO_ROLE]).filter(r=>cols.some(c=>c.m[r]));
  const pick=(PEOPLE.team||[]).length>1?`<select onchange="rolePerson=this.value;render()" title="One person's roles, or everyone's">${['',...PEOPLE.team].map(n=>`<option value="${esc(n)}"${n===rolePerson?' selected':''}>${n?esc(n):'Everyone'}</option>`).join('')}</select>`:'';
  return `<div class="sp-trend"><div class="chart-title">Delivered by role, hours ${pick}</div><div class="sp-cols rt-cols">${cols.map(c=>`<div class="sp-col" title="${c.s}: ${c.h}h delivered, ${c.rp} role(s) - ${used.filter(r=>c.m[r]).map(r=>r+' '+Math.round(c.m[r]*100)/100+'h').join(', ')}">
      <div class="rt-rp">${c.h?c.rp+' role'+(c.rp===1?'':'s'):''}</div><div class="sp-bars"><div class="rt-stack" style="height:${Math.round(c.h/mx*100)}%">${used.filter(r=>c.m[r]).map(r=>`<i style="flex:${c.m[r]};background:${roleColor(r)}"></i>`).join('')}</div></div>
      <div class="sp-lbl${c.s===RUNNING?' now':''}">${c.s}</div></div>`).join('')}</div>
    ${roleKey(used)}</div>`;
}
function backlogByRole(){
  const b=PEOPLE.backlog||[];if(!b.length)return '';
  return `<div class="chart-box"><div class="chart-title">Open work by role, hours (the team it would traditionally need)</div>${bars(b.map(([r,h,n])=>({l:`${esc(r)} <span class="muted">(${n})</span>`,v:h,c:roleColor(r)})),Math.max(...b.map(x=>x[1]),1))}</div>`;
}
/* A release's scope: each row's state comes from wbs.py, never
   recomputed here. Picking a release shows its In rows, with the rows above
   them for context; the count line's figures switch to moved, deferred,
   undecided, or all of its view. */
let relFilter='',relState='in',relKeep=null;
const scopeOf=(d,r)=>(SCOPE[String(d.id)]||{})[r||relFilter];
function relRecalc(){
  relKeep=null;const v=relFilter;
  if(v){relKeep=new Set();DATA.forEach(d=>{const s=scopeOf(d,v);if(!s||(relState!=='all'&&s.s!==relState))return;let c=d;
    while(c&&!relKeep.has(String(c.id))){relKeep.add(String(c.id));c=byId.get(String(c.pa));}});}
}
function setRel(v){relFilter=v;relState='in';relRecalc();render();}
function setRelState(st){relState=st;relRecalc();render();}
function relSelect(){
  if(!RELEASES.length)return '';
  const opt=(v,l)=>`<option value="${esc(v)}"${relFilter===v?' selected':''}>${esc(l)}</option>`;
  return `<span class="sep"></span><select title="Show one release's scope: in, moved, deferred or undecided" onchange="setRel(this.value)">${opt('','All releases')}${RELEASES.map(r=>opt(r.id,r.id+' '+r.t+(r.status!=='Planned'?' ('+r.status.toLowerCase()+')':''))).join('')}</select>`;
}
const REL_WORD={in:'In',moved:'Moved',deferred:'Deferred',undecided:'Undecided'};
function relBadge(d,r){
  const s=scopeOf(d,r);if(!s)return '';
  const text=s.s==='moved'?s.l.replace(/^[^ ]+ - /,''):REL_WORD[s.s];
  return `<span class="rel-b rel-${s.s}" title="${esc(s.l)}${s.src?' ('+esc(s.src)+')':''}">${esc(text)}</span>`;
}
function relWhen(r){
  if(r.status==='Shipped')return `shipped ${r.w?r.w.t:'-'}`;
  if(r.status==='Dropped')return 'dropped';
  return r.w?`plan ${r.w.t}`:'no plan yet';
}
function relLine(){
  const r=RELEASES.find(x=>x.id===relFilter);if(!r)return '';
  const c=r.c||{};
  const chip=(st,text)=>`<button class="rel-b rel-f rel-${st}${relState===st?' on':''}" onclick="setRelState('${st}')" title="${st==='all'?'Show every row in the view, with its state':'Show only the rows '+REL_WORD[st]}">${text}</button>`;
  return `<div class="rel-line"><b>${esc(r.id)} ${esc(r.t)}</b>${r.b?' &middot; '+esc(r.b.t):''} &middot; ${esc(relWhen(r))}${r.ag?' &middot; '+esc(r.ag):''}:
    ${chip('in',`${c.in||0} in${r.dn?' ('+r.dn+' done)':''}`)} ${chip('moved',`${c.moved||0} moved`)}
    ${chip('deferred',`${c.deferred||0} deferred`)} ${chip('undecided',`${c.undecided||0} undecided`)} ${chip('all','all')}
    <span class="muted">counted over Features, and Deliverables with no Feature beneath them; click one to show it</span></div>`;
}
function visible(d){return (showCancelled||d.s!=='Cancelled')&&(!catKeep||catKeep.has(String(d.id)))
  &&(!relKeep||relKeep.has(String(d.id)))&&(!roleKeep||roleKeep.has(String(d.id)));}
function childrenOf(id){return (kids.get(id===null?null:String(id))||[]).filter(visible);}
function roots(){return childrenOf(null);}
function hasKids(d){return childrenOf(d.id).length>0;}
/* A parent's own estimate is the top-down figure its children replaced, so
   sprint hours come from leaves only. Cancelled children do not count. */
function liveParent(d){return (kids.get(String(d.id))||[]).some(k=>k.s!=='Cancelled');}

function descendants(id){
  const out=[],stack=[...childrenOf(id)];
  while(stack.length){const c=stack.pop();out.push(c);childrenOf(c.id).forEach(k=>stack.push(k));}
  return out;
}
function depthOf(d){
  let n=0,cur=d;
  while(cur&&cur.pa!==null&&cur.pa!==undefined&&byId.has(String(cur.pa))){cur=byId.get(String(cur.pa));n++;if(n>50)break;}
  return n;
}
function maxDepth(){return DATA.reduce((m,d)=>Math.max(m,depthOf(d)),0);}

function toggle(id){
  const k=String(id);
  if(collapsed.has(k))collapsed.delete(k);else collapsed.add(k);
  render();
}
function expandAll(){collapsed.clear();render();}
function collapseAll(){DATA.forEach(d=>{if(hasKids(d))collapsed.add(String(d.id));});render();}
function showToLevel(n){
  collapsed.clear();
  DATA.forEach(d=>{if(hasKids(d)&&depthOf(d)>=n)collapsed.add(String(d.id));});
  render();
}

/* Walk the tree honouring collapse, calling fn(node, depth). */
function walk(fn){
  (function rec(list,depth){
    list.forEach(d=>{
      fn(d,depth);
      if(hasKids(d)&&!collapsed.has(String(d.id)))rec(childrenOf(d.id),depth+1);
    });
  })(roots(),0);
}

function twisty(d){
  if(!hasKids(d))return '<span class="leafdot">·</span>';
  const open=!collapsed.has(String(d.id));
  return `<span class="twisty" onclick="toggle('${d.id}')">${open?'▾':'▸'}</span>`;
}

function treeControls(extra){
  const lv=[];
  for(let i=1;i<=Math.max(1,maxDepth());i++)lv.push(`<span class="btn" onclick="showToLevel(${i})">L${i}</span>`);
  return `<div class="filters">
    <span class="btn" onclick="expandAll()">Expand all</span>
    <span class="btn" onclick="collapseAll()">Collapse all</span>
    ${lv.join('')}${catSelect()}${roleSelect()}${relSelect()}${extra||''}</div>${relLine()}`;
}

/* ---------- item detail ---------- */

/* byId is already a Map built above - do not redeclare it. */
function esc(v){return String(v==null?'':v).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));}

// A row's ancestors, top first: what the breadcrumb and a card's path link to.
function ancestors(id){
  const out=[],seen=new Set();let d=byId.get(String(id));
  while(d&&d.pa!=null&&d.pa!==''&&!seen.has(String(d.pa))){
    seen.add(String(d.pa));const p=byId.get(String(d.pa));if(!p)break;out.unshift(p);d=p;}
  return out;
}
const crumbLink=p=>`<button class="idbtn" onclick="openDetail(${p.id})" title="ID ${esc(p.id)}: open this card">${esc(p.t)||esc(p.id)}</button>`;

/* Comments arrive as entries, read once by refresh_wbs.py (comment_entries).
   An "ID 175" in the text opens that card; one named with a project first
   ("P12 ID 41") is another register's, and stays text. */
function linkIds(s){
  return esc(s).replace(/(P\\d+\\s+)?\\b(IDs?)\\s+(\\d+(?![A-Za-z\\d])(?:(?:,\\s*|\\s+and\\s+|\\s*&amp;\\s*)\\d+(?![A-Za-z\\d]))*)/g,(m,proj,w,nums)=>
    proj?m:w+' '+nums.replace(/\\d+/g,n=>byId.has(n)?`<button class="idlink" onclick="openDetail(${n})" title="Open ID ${n}">${n}</button>`:n));
}
const CM_TAG={'closure':'Closure','note':'Note','carried':'Carried','pulled in':'Pulled in','closed out':'Closed out','outside sprint':'Outside sprint','split':'Split'};
const CM_FOLD=280;
function commentEntry(e,open){
  if(e.k==='legacy')return `<div class="cm cm-legacy"><div class="cm-body">${linkIds(e.t)}</div></div>`;
  const tag=`<span class="cm-tag tag-${e.k.replace(/ /g,'-')}">${CM_TAG[e.k]||'Note'}${e.s?' · '+esc(e.s):''}</span>`;
  const date=e.d?`<b class="cm-date">${esc(e.d)}</b>`:'';
  if(e.k==='closure'){
    const secs=e.cs.map(c=>c.ac
      ?`<div class="cm-sec"><span class="cm-sl">Acceptance criteria</span><ul class="cm-ac">${c.ac.map(a=>
          `<li><span class="v v-${a.v?a.v.replace(/ /g,'-'):'none'}">${a.v||'no verdict'}</span><span>${a.n?'<b>('+esc(a.n)+')</b> ':''}${linkIds(a.t)}</span></li>`).join('')}</ul></div>`
      :`<div class="cm-sec">${c.h?`<span class="cm-sl">${esc(c.h)}</span>`:''}${linkIds(c.t)}</div>`).join('');
    return `<div class="cm cm-closure${e.s==='Cancelled'?' cm-cancelled':''}"><div class="cm-head">${tag}${date}</div>${secs}</div>`;
  }
  const title=e.ti?`<span class="cm-title">${esc(e.ti)}</span>`:'';
  if(e.t.length<=CM_FOLD)
    return `<div class="cm"><div class="cm-head">${tag}${date}${title}</div><div class="cm-body">${linkIds(e.t)}</div></div>`;
  const lead=e.t.length>120?e.t.slice(0,120).replace(/\\s+\\S*$/,'')+'…':e.t;
  const snip=e.ti?'':`<span class="cm-snip">${esc(lead)}</span>`;
  return `<details class="cm"${open?' open':''}><summary class="cm-head">${tag}${date}${title}${snip}</summary><div class="cm-body">${linkIds(e.t)}</div></details>`;
}
/* Light formatting people already write: blank-line paragraphs, bullet
   lines, **bold** and `code`; IDs linked as in comments. */
function mdLite(s){
  const inl=t=>linkIds(t).replace(/\\*\\*(.+?)\\*\\*/g,'<b>$1</b>').replace(/`([^`]+)`/g,'<code>$1</code>');
  const bullet=/^\\s*[-*] /;
  return String(s).split(/\\n\\s*\\n/).map(b=>{
    const out=[];let run=[],para=[];
    const flush=()=>{
      if(para.length){out.push(`<p>${para.map(inl).join('<br>')}</p>`);para=[];}
      if(run.length){out.push(`<ul>${run.map(l=>`<li>${inl(l.replace(bullet,''))}</li>`).join('')}</ul>`);run=[];}
    };
    b.split('\\n').filter(l=>l.trim()).forEach(l=>{
      if(bullet.test(l)){if(para.length){const p=para;para=[];out.push(`<p>${p.map(inl).join('<br>')}</p>`);}run.push(l);}
      else{if(run.length)flush();para.push(l);}
    });
    flush();
    return out.join('');
  }).join('');
}
/* A description: its lead, then its labelled parts. A long one folds after
   its first paragraph, labelled or not. */
const DESC_FOLD=110;
function descBlock(parts){
  if(!parts||!parts.length)return '';
  const sec=(h,t)=>`<div class="dsec">${h?`<span class="cm-sl">${esc(h)}</span>`:''}${mdLite(t)}</div>`;
  const words=parts.reduce((n,p)=>n+p.t.split(/\\s+/).length,0);
  if(words<=DESC_FOLD)return `<dt>Description</dt><dd class="desc">${parts.map(p=>sec(p.h,p.t)).join('')}</dd>`;
  const [first,...rest]=parts;
  const paras=first.t.split(/\\n\\s*\\n/);
  const shown=sec(first.h,paras[0]);
  const hidden=(paras.length>1?sec('',paras.slice(1).join('\\n\\n')):'')+rest.map(p=>sec(p.h,p.t)).join('');
  const body=hidden?shown+`<details class="more"><summary>more</summary>${hidden}</details>`:shown;
  return `<dt>Description</dt><dd class="desc">${body}</dd>`;
}
/* Acceptance criteria one per line, numbered; on a closed row each carries
   the verdict its closure note gives it, by number. */
function acBlock(d){
  const items=d.acl||[];
  if(!items.length)return '';
  if(items.length===1&&!items[0].n)return `<dt>Acceptance criteria</dt><dd>${linkIds(items[0].t)}</dd>`;
  const cl=(d.cm||[]).find(e=>e.k==='closure');
  const sec=cl&&cl.cs.find(c=>c.ac);
  const verdict=new Map(sec?sec.ac.filter(a=>a.n).map(a=>[a.n,a.v]):[]);
  return `<dt>Acceptance criteria (${items.filter(a=>a.n).length||items.length})</dt><dd class="acl-dd"><ol class="acl">${items.map(a=>{
    const v=a.n&&verdict.has(a.n)?verdict.get(a.n):null;
    const tag=cl&&a.n?`<span class="v v-${v?v.replace(/ /g,'-'):'none'}">${v||'no verdict'}</span>`:'<span></span>';
    return `<li><span class="acn">${a.n?esc(a.n):'&bull;'}</span><span class="act">${linkIds(a.t)}</span>${tag}</li>`;}).join('')}</ol></dd>`;
}
function commentsBlock(entries){
  if(!entries||!entries.length)return '';
  const newest=entries.findIndex(e=>e.k!=='closure'&&e.k!=='legacy');
  return `<dt>Comments (${entries.length})</dt><dd class="cm-list">${entries.map((e,i)=>commentEntry(e,i===newest)).join('')}</dd>`;
}
// The card open in the details, the cards opened before it (for Back), and the
// address: #item=<ID> opens the dashboard at a card, and the browser's Back works.
let detailId=null,detailTrail=[],hashOwn=false;
function itemFromHash(){const m=location.hash.match(/^#item=(.+)$/);return m&&byId.has(decodeURIComponent(m[1]))?decodeURIComponent(m[1]):null;}
function copyLink(id){
  const url=location.href.split('#')[0]+'#item='+id;
  const show=t=>{const el=document.getElementById('copied');if(el){el.textContent=t;el.hidden=false;}};
  try{navigator.clipboard.writeText(url).then(()=>show('Copied'),()=>show(url));}catch(e){show(url);}
}
window.addEventListener('hashchange',()=>{
  if(hashOwn){hashOwn=false;return;}
  const id=itemFromHash();
  if(id){if(detailTrail.length&&String(detailTrail[detailTrail.length-1])===id)detailTrail.pop();openDetail(id,true);}
  else closeDetail(true);
});

function openDetail(id,viaHash){
  const d=byId.get(String(id)); if(!d)return;
  if(!viaHash){
    if(detailId!=null&&String(detailId)!==String(d.id))detailTrail.push(detailId);
    const h='#item='+d.id; if(location.hash!==h){hashOwn=true;location.hash=h;}
  }
  detailId=d.id;
  const anc=ancestors(d.id);
  const kids=DATA.filter(k=>String(k.pa)===String(d.id));
  const chip=(l,v)=>v?`<span class="chip"><b>${esc(l)}</b> ${esc(v)}</span>`:'';
  const block=(l,v)=>v?`<dt>${esc(l)}</dt><dd>${esc(v)}</dd>`:'';
  const dbox=(l,v)=>`<div><span>${esc(l)}</span>${v?esc(v):'—'}</div>`;
  const done=kids.filter(k=>k.s==='Done').length;
  const rollup=kids.length?`${kids.length} child item(s), ${done} done, `
    +`${kids.reduce((a,k)=>a+(k.e||0),0)+(d.e||0)}h including this row`:'';

  document.getElementById('detail').innerHTML=
   `<div class="backdrop" onclick="if(event.target===this)closeDetail()">
      <div class="sheet" role="dialog" aria-modal="true" aria-label="Item ${esc(d.id)}">
        <div class="sheet-head">
          <div style="flex:1">
            ${anc.length?`<div class="crumbs">${anc.map(crumbLink).join(' &rsaquo; ')} &rsaquo;</div>`:''}
            <h3>${esc(d.t)||'<em>(no title)</em>'}</h3>
            <div class="sheet-sub">${detailTrail.length?'<button class="backbtn" onclick="history.back()">&larr; Back</button><span>&middot;</span>':''}
              <span>ID ${esc(d.id)} · Code ${esc(d.c)||'—'}${anc.length?'':' · top level'}</span>
              <button class="linkbtn" onclick="copyLink(${d.id})" title="Copy a link that opens the dashboard at this card">Copy link</button>
              <span class="copied" id="copied" hidden></span></div>
          </div>
          <button class="x" onclick="closeDetail()" aria-label="Close">&times;</button>
        </div>
        <div class="chips">
          ${chip('Status',d.s)}${chip('Type',d.ty)}${chip('Class',d.cl)}${chip('Nature',d.na)}
          ${chip('Delivers',d.dl)}${chip('Priority',d.p)}${chip('Effort',d.e?d.e+'h':'')}
          ${chip('Horizon',d.hz)}${chip('Key deliverable',d.kd==='Y'?'Yes':'')}
          ${(()=>{const o=ownerOf(d);return chip('Owner',o.v&&o.src?o.v+' ('+o.src+')':o.v);})()}${(()=>{const e=effRole(d);return chip('Role',e.v&&e.from?e.v+' (from '+(e.from.t||e.from.id)+')':e.v);})()}${(()=>{const e=effCat(d);return chip('Category',e.v&&e.from?e.v+' (from '+(e.from.t||e.from.id)+')':e.v);})()}${chip('Phase',d.ph)}
          ${chip('Planned',d.sp)}${chip('Carried',(d.sc||[]).join(', '))}${chip('Added',d.sa)}${chip('Ended',d.se)}
        </div>
        ${(d.jr||[]).length?`<div class="journey" title="The sprints this card went through, and how each ended for it"><b>Journey</b>${d.jr.map(esc).join(' &middot; ')}</div>`:''}
        ${d.ms?(()=>{const m=MILESTONES.find(x=>x.id===d.ms);return `<div class="journey" title="The milestone this row reaches"><b>Milestone</b>&#9670; ${esc(d.ms)}${m?` ${m.st?esc(m.st)+' &middot; ':''}${esc(m.t)} &middot; ${esc(msWhen(m))}${m.rel?' &middot; in '+esc(m.rel):''}`:''}</div>`;})():''}
        ${(()=>{const sc=SCOPE[String(d.id)];if(!sc||!RELEASES.length)return '';
          const parts=RELEASES.filter(r=>r.status!=='Dropped'&&sc[r.id]).map(r=>{const s=sc[r.id];
            return `<span class="rel-b rel-${s.s}">${esc(s.l)}</span>${s.src?` <span class="muted">(${esc(s.src)})</span>`:''}`;});
          return parts.length?`<div class="journey" title="This row's scope in each release whose view it is in"><b>Release</b>${parts.join(' &middot; ')}</div>`:'';})()}
        ${journeyTable(JOURNEYS[String(d.id)])}
        <div class="datebox">
          ${dbox('Baseline start',d.dbs)}${dbox('Baseline end',d.dbe)}
          ${dbox('Planned start',d.dps)}${dbox('Planned end',d.dpe)}
          ${dbox('Actual start',d.das)}${dbox('Actual end',d.dae)}
        </div>
        <dl>
          ${rollup?`<dt>Rolls up</dt><dd>${esc(rollup)}</dd>`:''}
          ${descBlock(d.dp)}
          ${kids.length?`<dt>Children (${kids.length})</dt><dd><div class="kids">${[...kids].sort(byCode).map(k=>
            `<div class="kid"><button class="idbtn" onclick="openDetail(${k.id})" title="Open the full record">${k.id}</button><span class="t">${esc(k.t)||'<em>(no title)</em>'}</span>${badge(k.s)}<span class="h">${k.e?k.e+'h':''}</span></div>`).join('')}</div></dd>`:''}
          ${acBlock(d)}
          ${block('Action plan',d.ap)}
          ${block('Key dependencies',d.dep)}
          ${block('Planning considerations',d.pcon)}
          ${block('Validation approach',d.va)}
          ${block('Control approach',d.capp)}
          ${block('Control tool',d.ctool)}
          ${commentsBlock(d.cm)}
        </dl>
      </div>
    </div>`;
  document.body.style.overflow='hidden';
}
function closeDetail(viaHash){
  document.getElementById('detail').innerHTML='';
  document.body.style.overflow='';
  detailId=null;detailTrail=[];
  if(!viaHash&&location.hash){try{history.replaceState(null,'',location.href.split('#')[0]);}catch(e){}}
}
document.addEventListener('keydown',e=>{if(e.key==='Escape')closeDetail();});

/* ---------- the rest of the plumbing ---------- */

function badge(s){
  const m={'Done':'b-done','Implementing':'b-impl','Not Started':'b-ns','Portfolio Backlog':'b-bl','Funnel':'b-fn','Cancelled':'b-cx'};
  return `<span class="badge ${m[s]||'b-no'}">${s}</span>`;
}
function bars(data,mx){
  return data.map(d=>{
    const w=mx>0?Math.round(d.v/mx*100):0;
    return `<div class="bar-row"><div class="bar-label">${d.l}</div><div class="bar-track"><div class="bar-fill" style="width:${Math.max(w,8)}%;background:${d.c}">${d.v}</div></div></div>`;
  }).join('');
}
function renderKPIs(){
  return `<div class="kpi-strip">
    <div class="kpi"><div class="kpi-val">${S.total}</div><div class="kpi-label">Total Items</div></div>
    <div class="kpi"><div class="kpi-val" style="color:#3b82f6">${S.implementing}</div><div class="kpi-label">Implementing</div></div>
    <div class="kpi"><div class="kpi-val" style="color:#22c55e">${S.done}</div><div class="kpi-label">Done</div></div>
    <div class="kpi"><div class="kpi-val" style="color:#f59e0b">${S.not_started}</div><div class="kpi-label">Not Started</div></div>
    <div class="kpi"><div class="kpi-val">${S.total_effort}h</div><div class="kpi-label">Total Effort</div></div>
    <div class="kpi"><div class="kpi-val">${Object.keys(BOARDS).length}</div><div class="kpi-label">Sprints</div></div>
  </div>`;
}

/* ---------- Breakdown ---------- */

/* A parent's effort is its leaves' sum - bottom-up, the 100% rule: its own
   estimate is never added on top. Where a parent carries one, it shows as the
   original estimate with the difference, so a breakdown that outgrew its
   estimate, or falls short of it, is visible rather than double counted. */
function effortCell(d){
  if(!hasKids(d))return d.e?d.e+'h':'-';
  const g=d.pg, sum=g?g.et:0;
  let s=sum?`<strong>${sum}h</strong>`:'-';
  if(d.e){
    const diff=Math.round((sum-d.e)*100)/100;
    s=`<span class="est" title="The parent's own estimate, made before it was broken down">est. ${d.e}h</span> &rarr; ${s}`
      +(diff?` <span class="${diff>0?'slip-late':'slip-early'}" title="broken down against the original estimate">(${diff>0?'+':''}${diff}h)</span>`:'');
  }
  if(g&&g.ue)s+=`<div class="pg-sub">${g.ue} of ${g.n} unestimated</div>`;
  return s;
}

function renderTree(){
  let h=treeControls();
  h+=`<table><tr><th>ID</th><th>Code</th><th>Item</th><th>Type</th><th>Class</th><th>Delivers</th><th>Nature</th><th>Status</th><th>Effort</th><th>Progress</th><th>Owner</th></tr>`;
  let shown=0;
  walk((d,depth)=>{
    shown++;
    const kd=d.kd==='Y'?'<span class="kdtag">KEY</span>':'';
    const strong=(depth===0||d.kd==='Y')?'font-weight:700':hasKids(d)?'font-weight:600':'';
    const guides=Array.from({length:depth},(_,i)=>`<span class="guide" style="left:${8+i*20+7}px"></span>`).join('');
    const sub=collapsed.has(String(d.id))?descendants(d.id):[];
    const rolled=sub.length?` <span style="color:#6b7280">(${sub.length} hidden)</span>`:'';
    h+=`<tr${depth===0?' class="tree-l1"':''}><td><button class="idbtn" onclick="openDetail(${d.id})" title="Open the full record">${d.id}</button></td><td>${d.c||'-'}</td>
      <td class="tcell" style="padding-left:${8+depth*20}px;${strong}">${guides}<div class="ti">${twisty(d)}<span class="tt">${d.t||'<em class="warn">(no title)</em>'}${kd}${d.rl?roleBadge(d):''}${relFilter?relBadge(d):''}${rolled}</span></div></td>
      <td>${d.ty||'<span class="warn">—</span>'}</td><td>${d.cl==='Product'?'-':(d.cl||'-')}</td><td>${d.dl||'-'}</td><td>${d.na||'-'}</td>
      <td>${badge(d.s)}</td><td>${effortCell(d)}</td><td style="min-width:96px">${hasKids(d)?progressCell(d):''}</td><td>${ownerCell(d)}</td></tr>`;
  });
  h+=`</table>`;
  let reachable=0;walk(()=>reachable++);
  const untyped=DATA.filter(d=>!d.ty).length;
  if(untyped)h+=`<p class="muted">${untyped} row(s) with no Type, shown as —.</p>`;
  return h;
}

/* ---------- Verification ---------- */

/* Each requirement (Feature, Story): what it traces to, how many acceptance
   criteria it states, and whether its closure note says they were met - the
   verified column of a traceability matrix. The reading is done in Python
   (d.vr); this only lays it out. */
let verifyFlaggedOnly=false;
const V_CLASS={'verified':'b-done','partly met':'b-bl','not met':'b-cx-red','no verdict':'b-no','open':'b-ns','referred':'b-no'};
function treeOrder(){
  const out=[];
  (function rec(list){list.forEach(d=>{out.push(d);rec(childrenOf(d.id));});})(roots());
  return out;
}
function traceOf(d){
  let cur=d,deliv=null,n=0;
  while(cur.pa!=null&&byId.has(String(cur.pa))&&n++<50){
    cur=byId.get(String(cur.pa));
    if(cur.ty==='Deliverable'){deliv=cur;break;}
  }
  const parent=d.pa!=null?byId.get(String(d.pa)):null;
  const bits=[];
  if(deliv)bits.push(deliv.t);
  if(parent&&(!deliv||String(parent.id)!==String(deliv.id)))bits.push(parent.t);
  return bits.join(' › ');
}
function renderVerify(){
  const reqs=treeOrder().filter(d=>d.vr);
  const n=reqs.length, withAc=reqs.filter(d=>d.vr.ac).length;
  const cnt=s=>reqs.filter(d=>d.vr.s===s).length;
  const flagged=reqs.filter(d=>d.vr.fl.length);
  let h=`<div class="rm-sum"><div class="rm-sum-txt"><b>${n}</b> requirement${n===1?'':'s'} (Features and Stories) &middot;
    ${withAc} state acceptance criteria &middot; ${cnt('verified')} verified &middot; ${cnt('partly met')+cnt('not met')} partly or not met &middot;
    <span class="${flagged.length?'warn':''}">${flagged.length} flagged</span></div></div>
    <div class="filters"><span class="btn${verifyFlaggedOnly?' on':''}" onclick="verifyFlaggedOnly=!verifyFlaggedOnly;render()">${verifyFlaggedOnly?'Showing flagged only':'Show flagged only'}</span></div>`;
  const rows=verifyFlaggedOnly?flagged:reqs;
  if(!rows.length)return h+'<p class="muted">Nothing to show.</p>';
  h+=`<table><tr><th>ID</th><th>Requirement</th><th>Status</th><th>AC</th><th>Verification</th><th>Gap goes to</th><th>Needs action</th></tr>`;
  rows.forEach(d=>{
    const v=d.vr;
    const gap=(v.s==='partly met'||v.s==='not met')
      ?(v.fi.length?v.fi.map(i=>byId.has(String(i))?`<button class="idbtn" onclick="openDetail(${i})">${i}</button>`:esc(i)).join(', '):esc(v.fu||'-'))
      :(v.s==='referred'?'see the row it was split from':'');
    h+=`<tr><td><button class="idbtn" onclick="openDetail(${d.id})" title="Open the full record">${d.id}</button></td>
      <td>${esc(d.t)}<div class="pg-sub">${esc(traceOf(d))}</div></td><td>${badge(d.s)}</td>
      <td>${v.ac?v.ac:'<span class="warn">none</span>'}</td>
      <td><span class="badge ${V_CLASS[v.s]||'b-no'}">${esc(v.s)}</span></td>
      <td class="muted-s">${gap}</td><td>${v.fl.map(f=>`<div class="warn" style="font-size:11px">${esc(f)}</div>`).join('')}</td></tr>`;
  });
  h+='</table><p class="muted">Verification is read from the AC verdicts in each closure note ("(1) ... - met"). A closure before the register adopted closure notes (<code>meta.settings.closure_notes_from</code>) is shown but not flagged.</p>';
  return h;
}

/* ---------- Deliverables ---------- */

function renderDeliverables(){
  const dels=DATA.filter(d=>d.kd==='Y'&&(!relKeep||relKeep.has(String(d.id)))).sort(byCode);
  const bar=RELEASES.length?`<div class="filters">${relSelect().replace('<span class="sep"></span>','')}</div>${relLine()}`:'';
  if(!dels.length)return bar+(relFilter?`<p class="muted">No key deliverable has rows ${relState==='all'?'in '+esc(relFilter)+"'s view":REL_WORD[relState].toLowerCase()+' for '+esc(relFilter)}.</p>`
    :'<p class="muted">No rows tagged Key Deliverable = Y. Tag a Feature or Enabler to see it here.</p>');
  // The next milestone beneath a deliverable: the first not yet reached, by its date.
  const nextMs=d=>{const j=JOURNEYS[String(d.id)];if(!j)return '-';
    const open=[].concat(...j.columns.map(c=>c.milestones)).filter(m=>m.state!=='reached');
    if(!open.length)return '<span class="ms-state reached">all reached</span>';
    open.sort((a,b)=>String(a.plan||a.baseline||'~').localeCompare(String(b.plan||b.baseline||'~')));
    const m=MILESTONES.find(x=>x.id===open[0].id)||{};
    return `<span class="ms-state ${msClass(m)}">&#9670; ${esc(open[0].id)} ${esc(msWhen(m))}${m.ag?' &middot; '+esc(m.ag):''}</span>`;};
  const anyMs=dels.some(d=>JOURNEYS[String(d.id)]);
  let h=bar+`<table><tr><th>ID</th><th>Code</th><th>Deliverable</th>${relFilter?'<th>'+esc(relFilter)+'</th>':''}<th>Delivers</th><th>Status</th><th>Work items</th><th>Done</th><th>Progress</th><th>Effort</th><th>Planned</th><th>Released</th>${anyMs?'<th>Next milestone</th>':''}<th>Owner</th></tr>`;
  dels.forEach(d=>{
    const sub=descendants(d.id);
    const done=sub.filter(k=>k.s==='Done').length;
    const live=sub.filter(k=>k.s!=='Cancelled').length;
    const pct=live?Math.round(done/live*100):(d.s==='Done'?100:0);
    const effort=sub.reduce((a,k)=>a+(k.e||0),0)+(d.e||0);
    const bar=`<div style="background:#e5e7eb;border-radius:4px;height:14px;width:90px;position:relative">
      <div style="background:${pct===100?'#22c55e':'#4472C4'};width:${pct}%;height:100%;border-radius:4px"></div>
      <span style="position:absolute;inset:0;font-size:10px;text-align:center;line-height:14px;color:#1a1a2e">${pct}%</span></div>`;
    h+=`<tr><td><button class="idbtn" onclick="openDetail(${d.id})" title="Open the full record">${d.id}</button></td><td>${d.c}</td><td><strong>${d.t}</strong></td>${relFilter?`<td>${relBadge(d)}</td>`:''}<td>${d.dl||'-'}</td>
      <td>${badge(d.s)}</td><td>${live}</td><td>${done}</td><td>${bar}</td><td>${effort}h</td>
      <td>${d.rel||'-'}</td><td>${d.relon||'-'}</td>${anyMs?`<td>${nextMs(d)}</td>`:''}<td>${d.o||'-'}</td></tr>`;
  });
  h+=`</table>`;
  const others=DATA.filter(d=>(d.ty==='Deliverable'||d.ty==='Feature')&&d.kd!=='Y').length;
  if(others)h+=`<p class="muted">${others} further Deliverable/Feature row(s) not flagged for an executive report. Key Deliverable is curation, not classification - Class says what kind of value a row serves.</p>`;
  return h;
}

/* ---------- Sprint board ---------- */

/* ---------- Sprints ---------- */

/* Every sprint with work, newest first (the trend across them is in Analytics), drawn from BOARDS - the cards and the
   figures wbs.py gives (sprint_board, sprint_metrics) - so a sprint reads the
   same here as on Current Sprint, in `wbs.py metrics` and in its record. The
   latest sprint opens; the older ones fold to their figures. */
const SP_ROLES=['Committed','Carried in','Pulled in','Closed here'];
let openSprints=null;
function toggleSprint(sp){openSprints.has(sp)?openSprints.delete(sp):openSprints.add(sp);render();}
function sprintTrend(list){
  const mx=Math.max(1,...list.map(s=>{const m=BOARDS[s.Sprint].m;return Math.max(m.committed.h,m.delivered.h);}));
  // Velocity: delivered hours, averaged over the last three sprints that have ended.
  const ended=list.filter(s=>s.Ends<TODAY).slice(-3);
  const avg=ended.length?Math.round(ended.reduce((a,s)=>a+BOARDS[s.Sprint].m.delivered.h,0)/ended.length*10)/10:null;
  const vel=avg==null?'':`<span><b>Velocity ${avg}h</b>: average delivered, last ${ended.length} ended sprint${ended.length===1?'':'s'}</span>`;
  const bar=(cls,v)=>`<i class="${cls}" style="height:${Math.round(v/mx*100)}%"><span>${v}</span></i>`;
  return `<div class="sp-trend"><div class="chart-title">Committed against delivered, hours</div><div class="sp-cols">${list.map(s=>{
    const m=BOARDS[s.Sprint].m;
    return `<div class="sp-col" title="${s.Sprint}: ${m.committed.h}h committed (${m.committed.n}), ${m.pulled_in.h}h pulled in (${m.pulled_in.n}), ${m.delivered.h}h delivered (${m.delivered.n})">
      <div class="sp-bars">${bar('c',m.committed.h)}${bar('d',m.delivered.h)}</div><div class="sp-lbl${s.Sprint===RUNNING?' now':''}">${s.Sprint}${s.Sprint===RUNNING?' (running)':''}</div></div>`;}).join('')}</div>
    <div class="sp-key"><span><i class="c"></i>Committed</span><span><i class="d"></i>Delivered, pulled-in work included</span>${vel}</div></div>`;
}
function renderBoard(){
  const list=SPRINTS.filter(s=>BOARDS[s.Sprint]);
  if(!list.length)return '<p class="muted">No sprint holds any row yet.</p>';
  if(!openSprints)openSprints=new Set([RUNNING&&BOARDS[RUNNING]?RUNNING:list[list.length-1].Sprint]);
  let h='';
  [...list].reverse().forEach(s=>{
    const b=BOARDS[s.Sprint],open=openSprints.has(s.Sprint);
    h+=`<div class="sprint-section"><div class="sprint-header sp-toggle" onclick="toggleSprint('${s.Sprint}')">
      <span class="twisty">${open?'&#9662;':'&#9656;'}</span><div class="sprint-name">${s.Sprint}</div>
      <div class="sprint-meta">${kbWhen(s)}${s.Sprint===RUNNING?' &middot; current':''}</div></div>${kbFigures(b.m)}`;
    if(open)h+=peoplePanel(s.Sprint);
    if(open){
      const cards=Object.entries(b.cards).map(([id,x])=>({d:byId.get(id),role:x.r,h:x.h,pa:x.pa,oc:x.oc,ok:x.ok,st:x.st})).filter(c=>c.d&&(visible(c.d)||c.st==='out'));
      SP_ROLES.forEach(role=>{
        const cs=cards.filter(c=>c.role===role).sort((a,b)=>byCode(a.d,b.d));
        if(!cs.length)return;
        h+=`<div class="sp-group">${role} <span>${cs.length}</span></div>
          <table><tr><th>ID</th><th>Item</th><th>Status</th><th>Effort</th><th>Type</th><th>Owner &middot; role</th></tr>`;
        cs.forEach(c=>{
          const d=c.d,a=ancestors(d.id),p=a[a.length-1];
          const parent=p?`<div class="kb-path" title="${esc(a.map(x=>x.t||x.id).join(' > '))}"><span>&rsaquo;</span><button class="idbtn" onclick="openDetail(${p.id})">${esc(p.t)||esc(p.id)}</button></div>`:'';
          h+=`<tr><td><button class="idbtn" onclick="openDetail(${d.id})" title="Open the full record">${d.id}</button></td>
            <td><div>${esc(d.t)||'<em class="warn">(no title)</em>'}</div>${parent}</td><td>${badge(d.s)}${c.oc?` <span class="kb-out o-${esc(c.ok||'')}" title="What became of it in this sprint">${esc(c.oc)}</span>`:''}</td>
            <td>${c.pa?(c.h?c.h+'h in sprint':'-'):(d.e?d.e+'h':'-')}</td><td>${d.ty||'-'}</td><td>${ownerCell(d)}${roleBadge(d)}</td></tr>`;
        });
        h+=`</table>`;
      });
    }
    h+=`</div>`;
  });
  const none=DATA.filter(d=>visible(d)&&!Object.values(BOARDS).some(b=>b.cards[String(d.id)])).length;
  if(none)h+=`<p class="muted">${none} row(s) are in no sprint: see <button class="linkbtn" onclick="activeTab='tree';render()">Breakdown</button>.</p>`;
  return h;
}

/* ---------- Current Sprint ---------- */

/* Which sprint is current is decided when the page opens, from the calendar -
   the rule the Roadmap's Today line follows - so the board stays right between
   refreshes. Which rows are in each sprint, and the header's figures, come
   from wbs.py (BOARDS), never recomputed here. */
const TODAY=(()=>{const t=new Date();return t.getFullYear()+'-'+String(t.getMonth()+1).padStart(2,'0')+'-'+String(t.getDate()).padStart(2,'0');})();
const RUNNING=(SPRINTS.find(s=>s.Starts<=TODAY&&TODAY<=s.Ends)||{}).Sprint||null;
const WITH_CARDS=SPRINTS.map(s=>s.Sprint).filter(k=>BOARDS[k]);
let boardSprint=RUNNING||WITH_CARDS[WITH_CARDS.length-1]||null;
let boardLanes=true;
// Mid-sprint, the board is what the dashboard is opened for.
if(RUNNING&&BOARDS[RUNNING])activeTab='current';

/* Each card arrives with its lane (what the work is for) and the path from
   the lane down to it, both decided in wbs.py's sprint_board(). The flat view
   shows the whole chain instead, lane included. */
function fullPath(c){
  const lane=c.lane!=null?byId.get(String(c.lane)):null;
  return lane&&String(lane.id)!==String(c.d.id)?[lane.t,...c.path]:c.path;
}
const KB_COLS=[['todo','To do'],['doing','Doing'],['done','Done']];
// An ended sprint, or one whose close-out has begun, shows a fourth column:
// the cards it let go, each with what was decided.
const KB_OUT=['out','Closed out'];
let kbCols=KB_COLS,kbAsk=false;
// Where the card stood in the sprint shown, not where it stands today: the
// state comes from wbs.py; without one, the status places it.
function kbCol(c){
  if(c.st==='out')return 'out';
  if(c.st==='done')return 'done';
  const d=c.d;return d.s==='Implementing'?'doing':(d.s==='Done'||d.s==='Cancelled')?'done':'todo';
}
// Leaves only: a parent card's hours are its children's, already on the board.
// A card dropped at the close-out keeps its hours: they were committed here.
const kbHours=cs=>Math.round(cs.reduce((a,c)=>a+((c.d.s==='Cancelled'&&c.st!=='out')||c.pa?0:(c.d.e||0)),0)*100)/100;

function kbCard(c,laned){
  const d=c.d,path=laned?c.path:fullPath(c),col=kbCol(c);
  const tag=c.role==='Committed'?'':`<span class="kb-tag${c.role==='Pulled in'?' pull':''}">${c.role}</span>`;
  // A committed card still in the backlog is a status nobody moved at planning;
  // a parked one is in the backlog because the close-out sent it there.
  let flag=(d.s==='Portfolio Backlog'||d.s==='Funnel')&&c.st!=='out'
    ?`<div class="kb-flag" title="Committed to the sprint, but Status is ${esc(d.s)} - a commitment means Not Started">&#9873; still ${esc(d.s)}</div>`:'';
  if(kbAsk&&(col==='todo'||col==='doing'))
    flag=kbAsk==='today'
      ?`<div class="kb-flag" title="The close-out is under way: finish it in the sprint, or decide where it goes (wbs.py closeout)">&#9873; to decide</div>`
      :`<div class="kb-flag" title="The sprint has ended and the close-out has not decided where this card goes: wbs.py closeout">&#9873; no decision</div>`;
  const out=c.oc?`<div class="kb-out o-${esc(c.ok||'')}" title="What the close-out decided">${esc(c.oc)}</div>`:'';
  return `<div class="kb-card${d.s==='Cancelled'?' cx':''}" style="border-left-color:${SCOL[d.s]||'#e5e7eb'}">
    <div class="kb-top"><button class="idbtn" onclick="openDetail(${d.id})" title="Open the full record">${d.id}</button>${tag}</div>
    <div class="kb-title">${esc(d.t)||'<em class="warn">(no title)</em>'}</div>
    ${(()=>{const a=ancestors(d.id),p=a[a.length-1];
      // In a lane its head is already named above the card, so a parent that is the head is not repeated.
      if(!p||(laned&&String(p.id)===String(c.lane)))return '';
      const chain=a.map(x=>x.t||x.id).join(' > ');
      return `<div class="kb-path" title="${esc(chain)}"><span>&rsaquo;</span><button class="idbtn" onclick="openDetail(${p.id})">${esc(p.t)||esc(p.id)}</button></div>`;})()}
    <div class="kb-meta">${[d.ty,c.pa?(c.h?c.h+'h in sprint':'no work in sprint'):(d.e?d.e+'h':'no estimate'),d.p].filter(Boolean).map(esc).join(' &middot; ')}${roleBadge(d)}</div>${out}${flag}</div>`;
}
function kbCells(cards,laned){
  return `<div class="kb-cols${kbCols.length>3?' four':''}">${kbCols.map(([k,l])=>{
    const cs=cards.filter(c=>kbCol(c)===k).sort((a,b)=>byCode(a.d,b.d));
    return `<div class="kb-cell" data-col="${l}">${cs.map(c=>kbCard(c,laned)).join('')||'<div class="kb-empty">&mdash;</div>'}</div>`;
  }).join('')}</div>`;
}
function kbWhen(s){
  const days=(a,b)=>Math.round((new Date(b)-new Date(a))/864e5);
  const day=iso=>{const p=iso.split('-');return Number(p[2])+' '+MON[Number(p[1])-1];};
  const span=`${day(s.Starts)} &ndash; ${day(s.Ends)}`;
  if(TODAY<s.Starts)return `${span} &middot; starts in ${days(TODAY,s.Starts)} day(s)`;
  if(TODAY>s.Ends)return `${span} &middot; ended`;
  const left=days(TODAY,s.Ends)+1;
  return `${span} &middot; <b>${left} day${left===1?'':'s'} left</b>`;
}
/* The same figures, in the same words, as `wbs.py metrics --sprint`. */
function kbFigures(m){
  if(!m)return '';
  const c=m.committed,p=m.pulled_in,dl=m.delivered,co=m.carryover;
  const pc=(a,b)=>b?Math.round(a/b*100)+'%':'-';
  const parts=[`<span>Committed <b>${c.n}</b> &middot; ${c.h}h</span>`];
  if(p.n)parts.push(`<span>Pulled in <b>${p.n}</b> &middot; ${p.h}h</span>`);
  parts.push(`<span>Delivered <b>${dl.n}</b> &middot; ${dl.h}h</span>`);
  parts.push(c.n?`<span>Completion <b>${pc(dl.n,c.n)}</b> of items, <b>${pc(dl.h,c.h)}</b> of hours</span>`
                :`<span class="warn">No completion figure: nothing carries Sprint Planned = this sprint</span>`);
  const oc=o=>{const w={carry:'carried',land:'landed',park:'parked',drop:'dropped'};
    return Object.entries(o||{}).map(([k,n])=>`${w[k]||k} ${n}`).join(', ');};
  if(co.n)parts.push(`<span>Committed, not yet delivered <b>${co.n}</b> &middot; ${co.h}h${co.by_outcome?` (${oc(co.by_outcome)})`:''}</span>`);
  const pu=m.pulled_unfinished;
  if(pu&&pu.n)parts.push(`<span>Pulled in, not finished <b>${pu.n}</b> &middot; ${pu.h}h (${oc(pu.by_outcome)})</span>`);
  if(c.n&&c.estimated<c.n)parts.push(`<span class="warn">${c.n-c.estimated} committed row(s) have no estimate</span>`);
  return `<div class="kb-figs">${parts.join('')}</div>`;
}

function renderCurrent(){
  if(!boardSprint)return '<p class="muted">No sprint to show: this register has no sprint calendar, or no row names a sprint. Import the calendar with <code>wbs.py sprints import</code>.</p>';
  const s=SPRINTS.find(x=>x.Sprint===boardSprint);
  const b=BOARDS[boardSprint]||{cards:{},m:null};
  const opts=SPRINTS.filter(x=>BOARDS[x.Sprint]||x.Sprint===RUNNING);
  const picker=`<select onchange="boardSprint=this.value;render()">${opts.map(o=>`<option value="${o.Sprint}"${o.Sprint===boardSprint?' selected':''}>${o.Sprint}${o.Sprint===RUNNING?' (current)':''}</option>`).join('')}</select>`;
  let h=`<div class="kb-head"><div class="sprint-name">${boardSprint}</div>${picker}
    <div class="sprint-meta">${s?kbWhen(s):''}</div>
    <span class="btn${boardLanes?' on':''}" onclick="boardLanes=!boardLanes;render()" title="Group the cards by the deliverable they serve">By deliverable</span></div>
    ${kbFigures(b.m)}`;
  if(!RUNNING)h+=`<p class="muted">No sprint in this register's calendar runs today, so this is ${boardSprint}, the latest sprint with cards.</p>`;
  // A card dropped at this sprint's close-out stays on its board whatever the
  // Cancelled toggle says: the sprint committed it and let it go.
  const cards=Object.entries(b.cards).map(([id,x])=>({d:byId.get(id),role:x.r,lane:x.l,path:x.p,h:x.h,pa:x.pa,st:x.st,ok:x.ok,oc:x.oc}))
    .filter(c=>c.d&&(visible(c.d)||c.st==='out'));
  if(!cards.length)return h+`<p class="muted">No card from this project is in ${boardSprint}.</p>`;
  // The close-out runs on the sprint's last day, or earlier when the day
  // calls for it: its first decision is the sign it began. From then the
  // board shows what it has let go and what is still to decide.
  const started=cards.some(c=>c.st==='out'&&['carry','land','park','drop'].includes(c.ok));
  const closing=s&&(TODAY>=s.Ends||started);
  kbCols=closing||cards.some(c=>c.st==='out')?[...KB_COLS,KB_OUT]:KB_COLS;
  kbAsk=closing&&b.rule?(TODAY>s.Ends?'ended':'today'):false;
  if(kbAsk){
    const open=cards.filter(c=>['todo','doing'].includes(kbCol(c))).length;
    const decided=cards.filter(c=>c.st==='out'&&['carry','land','park','drop'].includes(c.ok)).length;
    h+=open?`<div class="kb-progress">Close-out: <b>${decided} of ${decided+open}</b> unfinished card(s) decided &middot; <b>${open}</b> to go</div>`
           :`<div class="kb-progress done">Close-out complete: every unfinished card is decided${decided?` (${decided})`:''}.</div>`;
  }
  h+=`<div class="kb-cols kb-colheads${kbCols.length>3?' four':''}">${kbCols.map(([k,l])=>{
    const cs=cards.filter(c=>kbCol(c)===k);
    return `<div class="kb-colhead">${l}<span>${cs.length} &middot; ${kbHours(cs)}h</span></div>`;}).join('')}</div>`;
  if(!boardLanes)return h+`<div class="kb-lane flat">${kbCells(cards,false)}</div>`;
  const lanes=new Map();
  cards.forEach(c=>{
    const l=c.lane!=null?byId.get(String(c.lane)):null,k=l?String(l.id):'';
    if(!lanes.has(k))lanes.set(k,{lane:l,cards:[]});
    lanes.get(k).cards.push(c);
  });
  // Largest share of the sprint first; the
  // cards with no deliverable last, where the gap is read as one.
  [...lanes.values()].sort((a,b)=>(a.lane?0:1)-(b.lane?0:1)||kbHours(b.cards)-kbHours(a.cards)).forEach(g=>{
    const l=g.lane,done=g.cards.filter(c=>kbCol(c)==='done'&&c.d.s==='Done');
    const head=l
      ?`<button class="idbtn" onclick="openDetail(${l.id})" title="Open the full record">${l.id}</button>
         <div class="t">${esc(l.t)}${l.kd==='Y'?' <span class="kdtag" title="Key Deliverable">&#9733; KEY</span>':''}</div>
         <div class="pgw" title="Progress of the whole deliverable, not only this sprint">${progressCell(l)}</div>`
      :`<div class="t warn">No deliverable &mdash; these cards have no parent</div>`;
    h+=`<div class="kb-lane"><div class="kb-lanehead">${head}
      <div class="h">${kbHours(g.cards)}h in sprint &middot; ${kbHours(done)}h done</div></div>${kbCells(g.cards,true)}</div>`;
  });
  return h;
}

/* ---------- Analytics ---------- */

function renderAnalytics(){
  const C=['#4472C4','#22c55e','#f59e0b','#8b5cf6','#ec4899','#ef4444'];
  const mk=o=>Object.keys(o).map((k,i)=>({l:k,v:o[k],c:C[i%C.length]}));
  const sd=mk(S.statuses),pd=mk(S.priorities),td=mk(S.types);
  const list=SPRINTS.filter(s=>BOARDS[s.Sprint]);
  const bl=backlogByRole();
  return `${list.length?sprintTrend(list):''}${roleTrend()}${bl?`<div class="chart-row">${bl}</div>`:''}<div class="chart-row"><div class="chart-box"><div class="chart-title">Status Distribution</div>${bars(sd,Math.max(...sd.map(d=>d.v),1))}</div>
  <div class="chart-box"><div class="chart-title">Priority Breakdown</div>${bars(pd,Math.max(...pd.map(d=>d.v),1))}</div></div>
  <div class="chart-row"><div class="chart-box"><div class="chart-title">Type Distribution</div>${td.length?bars(td,Math.max(...td.map(d=>d.v),1)):'<p class="muted">No types assigned</p>'}</div></div>`;
}

/* ---------- roadmap ---------- */

const DAY=86400000;
const PIN=4+286+112;   // stripe + label + progress, all pinned left
const num=iso=>Date.parse(iso+'T00:00:00Z');
const MON=['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
function fmt(ms,mode){
  const d=new Date(ms),y=String(d.getUTCFullYear()).slice(2),m=d.getUTCMonth();
  if(mode==='day')return `${d.getUTCDate()}-${MON[m]}`;
  if(mode==='quarter')return `Q${Math.floor(m/3)+1}-${y}`;
  return `${MON[m]}-${y}`;
}

/* Every resolved instant on a row, so the span covers whatever exists. */
function instants(d){
  const out=[];
  if(d.d)for(const k in d.d){out.push(num(d.d[k].s));out.push(num(d.d[k].e));}
  return out;
}
function dated(d){return d.d&&Object.keys(d.d).length>0;}

function roadmapSpan(){
  let lo=Infinity,hi=-Infinity;
  DATA.filter(visible).forEach(d=>instants(d).forEach(v=>{if(v<lo)lo=v;if(v>hi)hi=v;}));
  SPRINTS.forEach(s=>{const a=num(s.Starts),b=num(s.Ends);if(a<lo)lo=a;if(b>hi)hi=b;});
  liveMilestones().concat(liveReleases()).forEach(m=>[m.b,m.w].forEach(x=>{if(!x)return;const v=num(x.e);if(v<lo)lo=v;if(v>hi)hi=v;}));
  if(!isFinite(lo))return null;
  const pad=Math.max((hi-lo)*0.02,3*DAY);
  return {lo:lo-pad,hi:hi+pad};
}

/* Zoom changes the tick density, not the geometry: once a sprint has dates,
   the sprint view IS the date view at sprint granularity. */
function ticks(span){
  const out=[];
  if(zoom==='sprint'){
    SPRINTS.forEach(s=>{const a=num(s.Starts);
      if(a>=span.lo&&a<=span.hi)out.push({at:a,label:s.Sprint});});
    if(out.length)return out;
  }
  const step=zoom==='day'?7:0;
  if(step){for(let t=span.lo;t<=span.hi;t+=step*DAY)out.push({at:t,label:fmt(t,'day')});return out;}
  const start=new Date(span.lo),cur=new Date(Date.UTC(start.getUTCFullYear(),
      zoom==='quarter'?Math.floor(start.getUTCMonth()/3)*3:start.getUTCMonth(),1));
  while(cur.getTime()<=span.hi){
    if(cur.getTime()>=span.lo)out.push({at:cur.getTime(),label:fmt(cur.getTime(),zoom)});
    cur.setUTCMonth(cur.getUTCMonth()+(zoom==='quarter'?3:1));
  }
  return out;
}

const SCOL={'Done':'#22c55e','Implementing':'#3b82f6','Not Started':'#9ca3af',
  'Portfolio Backlog':'#f59e0b','Funnel':'#ec4899','Cancelled':'#d1d5db'};

/* Effort where it is estimated, count where it is not. Saying "3 of 7 items"
   on a row whose hours are unknown is honest; inventing hours to get a
   percentage is not. */
function progress(d){
  const g=d.pg; if(!g)return null;
  const byEffort=g.et>0;
  const frac=byEffort?(g.et?g.eh/g.et:0):(g.n?g.dn/g.n:0);
  return {frac:frac,byEffort:byEffort,done:g.dn,n:g.n,eh:g.eh,et:g.et};
}
function progressCell(d){
  const p=progress(d); if(!p)return '';
  const pc=Math.round(p.frac*100);
  const detail=p.byEffort?`${p.eh}h of ${p.et}h`:`${p.done} of ${p.n}`;
  const full=pc===100?' full':'';
  return `<div class="pg" title="${p.done} of ${p.n} item${p.n===1?'':'s'} done`
    +(p.byEffort?` · ${p.eh}h of ${p.et}h estimated`:' · no effort estimates, counting items')+`">
    <div class="pg-bar"><i class="pg-fill${full}" style="width:${pc}%"></i></div>
    <span class="pg-num${full}">${pc}%</span><span class="pg-sub">${detail}</span></div>`;
}

function slipText(d){
  if(!d.v)return '';
  const n=d.v.a,unit=d.v.u+(Math.abs(n)===1?'':'s');
  const txt=n===0?'on plan':`${Math.abs(n)} ${unit} ${n>0?'late':'early'}`;
  return txt+(d.sl?` · moved ${d.sl} time${d.sl===1?'':'s'}`:'');
}

/* The slip drawn as the distance it is: a band from where it was promised to
   where it now lands. Nothing to read in a column, and nothing at all on a
   row that never had a baseline to miss. */
function slipBand(d,s,pct,num,DAY){
  if(!d.v||d.v.a===0||!s.be||!s.pe)return '';
  const late=d.v.a>0;
  const a=num(late?s.be.e:s.pe.e)+DAY, b=num(late?s.pe.e:s.be.e)+DAY;
  const l=pct(Math.min(a,b)), w=Math.max(pct(Math.max(a,b))-l,0.3);
  const n=d.sl>1?`<b>${d.sl}×</b>`:'';
  return `<div class="rm-band ${late?'late':'early'}" style="left:${l}%;width:${w}%"
    title="${slipText(d)}"><i class="from"></i><i class="to"></i>${n}</div>`;
}

/* Milestones: named, dated events beside the rows, reached when the
   rows naming them are done. State and dates come from wbs.py. */
const liveMilestones=()=>MILESTONES.filter(m=>m.state!=='dropped'&&(m.b||m.w));
function msWhen(m){
  if(m.state==='reached')return `reached ${m.w?m.w.t:'-'}`;
  if(m.state==='no work')return 'no work tied';
  return `${m.state==='in progress'?'in progress, ':''}plan ${m.w?m.w.t:'-'}`;
}
function msClass(m){return m.state==='reached'?'reached':m.ag==='late'?'late':m.state==='no work'?'nowork':'open';}
function msRow(m,pct,alt){
  const at=x=>pct(num(x.e)+DAY);
  let track='';
  // The same slip band as a row's: from the promise to where it lands.
  if(m.b&&m.w&&m.ag&&m.ag!=='on plan'){
    const a=at(m.b),b=at(m.w),l=Math.min(a,b),w=Math.max(Math.abs(b-a),0.3);
    track+=`<div class="rm-band ${m.ag==='late'?'late':'early'}" style="left:${l}%;width:${w}%" title="${m.ag} against baseline ${m.b.t}"><i class="from"></i><i class="to"></i></div>`;
  }
  if(m.b)track+=`<i class="ms-dia" style="left:${at(m.b)}%" title="${esc(m.id)} baseline ${esc(m.b.t)}"></i>`;
  if(m.w)track+=`<i class="ms-dia at ${msClass(m)}" style="left:${at(m.w)}%" title="${esc(m.id)} ${esc(msWhen(m))}"></i>`;
  return `<div class="rm-row rm-msrow${alt?' alt':''}"><i class="rm-st" style="background:transparent"></i>
    <div class="rm-label" title="${esc(m.id)} ${esc(m.t)} - ${m.dn} of ${m.n} row(s) done"><b class="ms-id">&#9670; ${esc(m.id)}</b> ${m.st?`<span class="ms-stage">${esc(m.st)}</span> `:''}${esc(m.t)}</div>
    <div class="rm-pg"><span class="ms-state ${msClass(m)}">${esc(msWhen(m))}${m.ag&&m.state!=='no work'?` &middot; ${esc(m.ag)}`:''}</span></div>
    <div class="rm-track">${track}</div></div>`;
}
/* Releases share the milestone lane, with a square where a milestone
   has a diamond: baseline hollow, plan or ship date filled, the slip band between. */
const liveReleases=()=>RELEASES.filter(r=>r.status!=='Dropped'&&(r.b||r.w));
const relClass=r=>r.status==='Shipped'?'reached':r.ag==='late'?'late':'open';
function relRow(r,pct,alt){
  const at=x=>pct(num(x.e)+DAY);
  let track='';
  if(r.b&&r.w&&r.ag&&r.ag!=='on plan'){
    const a=at(r.b),b=at(r.w),l=Math.min(a,b),w=Math.max(Math.abs(b-a),0.3);
    track+=`<div class="rm-band ${r.ag==='late'?'late':'early'}" style="left:${l}%;width:${w}%" title="${r.ag} against baseline ${r.b.t}"><i class="from"></i><i class="to"></i></div>`;
  }
  if(r.b)track+=`<i class="rel-sq" style="left:${at(r.b)}%" title="${esc(r.id)} baseline ${esc(r.b.t)}"></i>`;
  if(r.w)track+=`<i class="rel-sq at ${relClass(r)}" style="left:${at(r.w)}%" title="${esc(r.id)} ${esc(relWhen(r))}"></i>`;
  const c=r.c||{};
  return `<div class="rm-row rm-msrow${alt?' alt':''}"><i class="rm-st" style="background:transparent"></i>
    <div class="rm-label" title="${esc(r.id)} ${esc(r.t)}: ${c.in||0} in, ${c.moved||0} moved, ${c.deferred||0} deferred, ${c.undecided||0} undecided"><b class="ms-id">&#9632; ${esc(r.id)}</b> <span class="ms-stage">Release</span> ${esc(r.t)}</div>
    <div class="rm-pg"><span class="ms-state ${relClass(r)}">${esc(relWhen(r))}${r.ag?` &middot; ${esc(r.ag)}`:''}</span></div>
    <div class="rm-track">${track}</div></div>`;
}
/* A row's delivery journey: its children by the stages (or milestones)
   named beneath it, as wbs.py journey() gives it. */
function journeyTable(j){
  if(!j)return '';
  const cell=c=>c.state==='done'?`<span class="jy-done">&#10003; ${esc(c.date||'')}</span>`
    :c.state==='none'?'<span class="jy-none">&mdash;</span>'
    :`${esc(c.state)}${c.date?' '+esc(c.date):''}`;
  const head=j.columns.map(c=>`<th>${esc(c.label)}<div class="jy-sub">${c.milestones.map(m=>
    `${esc(m.id)} &middot; ${m.state==='reached'?'reached '+esc(m.actual||''):esc((m.baseline?'baseline '+m.baseline:'')+(m.against?' · '+m.against:''))}`).join('<br>')}</div></th>`).join('');
  return `<div class="jy"><h4>Delivery journey</h4><table class="jy-table"><tr><th>Item</th>${head}</tr>${j.rows.map(r=>
    `<tr><td><button class="idbtn" onclick="openDetail(${r.id})">${r.id}</button> ${esc(r.title)}</td>${r.cells.map(c=>`<td>${cell(c)}</td>`).join('')}</tr>`).join('')}</table></div>`;
}

function renderRoadmap(){
  const span=roadmapSpan();
  if(!span)return '<p class="muted">No dates yet. Set Baseline, Planned or Actual dates to see a roadmap.</p>';
  const pct=ms=>(ms-span.lo)/(span.hi-span.lo)*100;
  const zoomBtns=['day','month','quarter','sprint'].map(z=>
    `<span class="btn${zoom===z?' on':''}" onclick="zoom='${z}';render()">${z[0].toUpperCase()+z.slice(1)}</span>`).join('');
  let h=treeControls(`<span class="sep"></span>${zoomBtns}`);
  /* The question a roadmap gets asked second, after "when": how much of it
     is actually done. Summed over visible leaves, so nothing double-counts
     and cancelled work neither helps nor hurts. */
  let tn=0,td=0,te=0,teh=0;
  DATA.filter(d=>visible(d)&&!hasKids(d)&&d.pg).forEach(d=>{
    tn+=d.pg.n;td+=d.pg.dn;te+=d.pg.et;teh+=d.pg.eh;});
  const opc=te>0?Math.round(teh/te*100):(tn?Math.round(td/tn*100):0);
  h+=`<div class="rm-sum">
    <div class="rm-sum-bar"><i style="width:${opc}%"></i></div>
    <div class="rm-sum-txt"><b>${opc}%</b> of planned work done
      <span class="muted">— ${td} of ${tn} items${te>0?`, ${Math.round(teh)}h of ${Math.round(te)}h estimated`:''}</span></div></div>`;

  h+=`<div class="legend"><b>Bars</b>
    <span class="sw sw-base"></span> Baseline
    <span class="sw sw-plan"></span> Planned
    <span class="sw sw-derived"></span> Rolled up
    <span class="sw sw-act"></span> Actual
    <span class="sw sw-slip"></span> Slip vs baseline
    <span class="sw sw-plan" style="outline:1px dotted rgba(0,0,0,.45);outline-offset:-1px"></span> From sprint
    ${liveMilestones().length?`<i class="ms-dia leg"></i> Milestone baseline <i class="ms-dia leg at open"></i> plan <i class="ms-dia leg at reached"></i> reached`:''}
    ${liveReleases().length?`<i class="rel-sq leg"></i> Release baseline <i class="rel-sq leg at open"></i> plan <i class="rel-sq leg at reached"></i> shipped`:''}
    <span class="sep"></span><b>Status</b>
    ${Object.keys(SCOL).filter(k=>showCancelled||k!=='Cancelled')
      .map(k=>`<i class="rm-st leg" style="background:${SCOL[k]}"></i>${k}`).join(' ')}</div>`;

  /* A tick needs room for its own label. At day or sprint zoom that is more
     room than the page has, so the track grows and scrolls rather than
     crushing the labels into each other - the name and the slip stay pinned. */
  const tk=ticks(span);
  const PER={day:58,month:84,quarter:112,sprint:78}[zoom];
  const trackW=Math.max(tk.length*PER,560);
  h+=`<div class="rm-scroll"><div class="rm-inner" style="width:${PIN+trackW}px">`;
  h+=`<div class="rm-grid" style="left:${PIN}px">`+tk.map(t=>`<i style="left:${pct(t.at)}%"></i>`).join('')+`</div>`;
  /* Where "now" falls is the reference every other bar is read against, so it
     gets its own layer rather than becoming one more gridline. */
  const now=Date.now();
  const showNow=now>=span.lo&&now<=span.hi;
  if(showNow)h+=`<div class="rm-nowline" style="left:${PIN}px"><i style="left:${pct(now)}%"></i></div>`;
  /* A faint guide at each milestone's date, so the bars that met it line up
     against it. */
  const mls=liveMilestones(),rls=liveReleases();
  if(mls.length||rls.length)h+=`<div class="rm-msline" style="left:${PIN}px">${mls.concat(rls).filter(m=>m.w).map(m=>
    `<i style="left:${pct(num(m.w.e)+DAY)}%"></i>`).join('')}</div>`;
  h+=`<div class="rm-row rm-head"><i class="rm-st" style="background:transparent"></i><div class="rm-label">Work Item</div><div class="rm-pg">Progress</div><div class="rm-track">`;
  tk.forEach(t=>{h+=`<div class="rm-tick" style="left:${pct(t.at)}%"><span>${t.label}</span></div>`;});
  if(showNow)h+=`<div class="rm-now-lab" style="left:${pct(now)}%">Today</div>`;
  h+=`</div></div>`;
  if(mls.length||rls.length){
    h+=`<div class="rm-group">${mls.length&&rls.length?'Milestones and releases':mls.length?'Milestones':'Releases'}</div>`;
    mls.forEach((m,i)=>{h+=msRow(m,pct,i%2);});
    rls.forEach((r,i)=>{h+=relRow(r,pct,(mls.length+i)%2);});
    h+=`<div class="rm-group">Work items</div>`;
  }

  /* A pair may be half-present, and both halves mean something. "Deliver by
     Q1-26" is an end with no start - the commonest shape a commitment takes -
     and it draws across the quarter it was promised in, because that is
     exactly how precise the promise was. A start with no end is work under
     way, drawn open-ended. */
  const lane=(a,b,cls,title,pgFrac)=>{
    if(!a&&!b)return '';
    const fill=(pgFrac!==undefined&&pgFrac>0)?`<i class="rm-done" style="width:${Math.round(pgFrac*100)}%"></i>`:'';
    const from=num(a?a.s:b.s),to=num(b?b.e:a.e);
    const l=pct(from),w=Math.max(pct(to+DAY)-l,0.6);
    const derived=(a&&a.d)||(b&&b.d);
    const fromSp=(a&&a.sp)||(b&&b.sp);
    const open=a&&!b?' open':'';
    const text=(b&&b.t)||(a&&a.t)||'';
    const tip=title+(fromSp?` — from sprint ${text}`:(text?': '+text:' (derived from children)'))
              +(open?' — started, no end date':'');
    return `<div class="rm-bar ${cls}${derived?' derived':''}${fromSp?' fromsprint':''}${open}" style="left:${l}%;width:${w}%" title="${tip}">${fill}${text}</div>`;
  };

  const undated=[];
  let rowi=0;
  walk((d,depth)=>{
    if(!dated(d)){undated.push(d);return;}
    const s=d.d;
    h+=`<div class="rm-row${(rowi++%2)?' alt':''}"><i class="rm-st" style="background:${SCOL[d.s]||'#e5e7eb'}" title="${d.s}"></i>
      <div class="rm-label" style="padding-left:${depth*14}px" title="ID ${d.id} · ${(d.t||'').replace(/"/g,'')} — ${d.s}">${twisty(d)} <button class="idbtn" onclick="event.stopPropagation();openDetail(${d.id})" title="Open the full record">${d.id}</button> ${d.c}. ${d.t||''}</div>
      <div class="rm-pg">${progressCell(d)}</div>
      <div class="rm-track">${slipBand(d,s,pct,num,DAY)}
        <div class="rm-lane">${lane(s.bs,s.be,'b-base','Baseline')}</div>
        <div class="rm-lane">${lane(s.ps,s.pe,'b-plan','Planned',(progress(d)||{}).frac)}</div>
        <div class="rm-lane">${lane(s.as,s.ae,'b-act','Actual')}</div>
      </div></div>`;
  });

  /* An undated row in a roadmap is a gap to fix, and hiding it hides the gap. */
  /* Inside the pane, not after it: one scroll surface, and the undated rows
     line up under the same columns as everything else. */
  if(undated.length){
    h+=`<div class="rm-undated"><h3>No dates yet — ${undated.length} item${undated.length===1?'':'s'}</h3>`;
    undated.forEach(d=>{
      const hz=d.hz?`<span class="hz">${d.hz}</span>`:'';
      h+=`<div class="rm-row${(rowi++%2)?' alt':''}"><i class="rm-st" style="background:${SCOL[d.s]||'#e5e7eb'}" title="${d.s}"></i>
        <div class="rm-label"><button class="idbtn" onclick="event.stopPropagation();openDetail(${d.id})" title="Open the full record">${d.id}</button> ${d.c}. ${d.t||''}</div><div class="rm-pg">${progressCell(d)}</div>
        <div class="rm-track rm-empty">${hz}${badge(d.s)}</div></div>`;
    });
    h+=`</div>`;
  }
  h+=`</div></div>`;
  return h;
}

/* ---------- shell ---------- */

function render(){
  const tabs=[['current','Current Sprint'],['tree','Breakdown'],['deliverables','Deliverables'],['verify','Verification'],['roadmap','Roadmap'],['sprints','Sprints'],['analytics','Analytics']];
  const body={current:renderCurrent,tree:renderTree,deliverables:renderDeliverables,verify:renderVerify,roadmap:renderRoadmap,sprints:renderBoard,analytics:renderAnalytics}[activeTab]();
  document.getElementById('app').innerHTML=`${renderKPIs()}
  <div class="tabs">${tabs.map(([k,l])=>`<div class="tab ${activeTab===k?'active':''}" onclick="activeTab='${k}';render()">${l}</div>`).join('')}</div>
  ${S.cancelled?`<div class="filters"><span class="btn${showCancelled?' on':''}" onclick="showCancelled=!showCancelled;render()">${showCancelled?'Hiding nothing':'Show '+S.cancelled+' cancelled'}</span></div>`:''}
  <div class="panel active">${body}</div>
  <div class="timestamp">Generated __TIMESTAMP__</div>`;
  if(!document.getElementById('detail')){const m=document.createElement('div');m.id='detail';document.body.appendChild(m);}
}
render();
(()=>{const id=itemFromHash();if(id)openDetail(id,true);})();
'''

SHELL = '''<!DOCTYPE html>
<html lang="en">
<head>
<meta name="generator" content="register" data-values-hash="__HASH__">
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>__PROJECT__ — WBS Dashboard</title>
<style>__CSS__</style>
</head>
<body>
<div class="header">
  <h1>__PROJECT__ — WBS Dashboard</h1>
  <div class="sub">AI-First Project Management · Generated __TIMESTAMP__</div>__LAYOUT__
</div>
<div id="app"></div>
<script>__JS__</script>
</body>
</html>'''


def generate_html(project_name, items, stats, schedule=None, sprints=None,
                  boards=None, closure_rule_from=None, milestones=None, journeys=None,
                  releases=None, scope=None, people=None):
    """Assemble the dashboard.

    The JS and CSS are plain strings, not f-strings, so braces stay as the
    language wrote them. Values arrive through the __PLACEHOLDER__ markers
    below - substituted in dependency order, since JS is injected into SHELL
    and carries placeholders of its own.
    """
    import wbs as W
    order = [s['Sprint'] for s in (sprints or [])]
    compact = []
    for it in items:
        compact.append({
            'id': it.get('ID'),
            'pa': it.get('Parent') if it.get('Parent') not in (None, '') else None,
            'c': str(it.get('Code', '')),
            't': str(it.get('Title', '')),
            's': str(it.get('Status', 'No Status') or 'No Status'),
            'p': str(it.get('Priority', '') or ''),
            'e': it.get('Estimated Effort (h)', 0) or 0,
            'sp': str(it.get('Sprint Planned', '') or ''),
            'sc': [str(s) for s in carried(it)],
            # The sprints it went through and how each ended for it.
            'jr': journey(W, it, order),
            'ms': str(it.get('Milestone', '') or ''),
            'sa': str(it.get('Sprint Added', '') or ''),
            'se': str(it.get('Sprint Ended', '') or ''),
            'ty': str(it.get('Type', '') or ''),
            'cl': str(it.get('Class', '') or ''),
            'na': str(it.get('Nature', '') or ''),
            'dl': str(it.get('Delivers', '') or ''),
            'kd': str(it.get('Key Deliverable', '') or ''),
            'hz': str(it.get('Horizon', '') or ''),
            'cat': str(it.get('Category', '') or ''),
            'rl': str(it.get('Role', '') or ''),
            'o': str(it.get('Owner', '') or ''),
            # Everything below is for the detail view only - never rendered in a
            # table. The tables stayed readable by shipping a subset, which also
            # meant the dashboard could show a row's title and nothing else about
            # it, and the register had to be opened in an editor to read an
            # acceptance criterion.
            'de': str(it.get('Description', '') or ''),
            'dp': desc_parts(str(it.get('Description', '') or '')),
            'ac': str(it.get('Acceptance Criteria', '') or ''),
            'acl': ac_list(str(it.get('Acceptance Criteria', '') or '')),
            'ap': str(it.get('Action Plan', '') or ''),
            'cm': comment_entries(str(it.get('Comments', '') or '')),
            'dep': str(it.get('Key Dependencies', '') or ''),
            'pcon': str(it.get('Planning Considerations', '') or ''),
            'va': str(it.get('Validation Approach', '') or ''),
            'capp': str(it.get('Control Approach', '') or ''),
            'ctool': str(it.get('Control Tool', '') or ''),
            'ph': str(it.get('Project Phase', '') or ''),
            'dbs': str(it.get('Baseline Start', '') or ''),
            'dbe': str(it.get('Baseline End', '') or ''),
            'dps': str(it.get('Planned Start', '') or ''),
            'dpe': str(it.get('Planned End', '') or ''),
            'das': str(it.get('Actual Start', '') or ''),
            'dae': str(it.get('Actual End', '') or ''),
        })

    timestamp = datetime.now().strftime('%Y-%m-%d %H:%M')
    for row in compact:
        entry = (schedule or {}).get(str(row['id']))
        if entry:
            row.update(entry)
    # Each live requirement's AC count, verification and flags.
    for row, it in zip(compact, items):
        if it.get('Type') in REQUIREMENT_TYPES and it.get('Status') != 'Cancelled':
            v = verification(it)
            row['vr'] = {'ac': ac_count(it.get('Acceptance Criteria')), 's': v['state'],
                         'fu': v.get('follow_up') or '', 'fi': v.get('follow_ids') or [],
                         'fl': verification_flags(it, v, closure_rule_from)}
    js = (JS.replace('__SPRINTS__', json.dumps(sprints or []))
            .replace('__BOARDS__', json.dumps(boards or {}))
            .replace('__MILESTONES__', json.dumps(milestones or []))
            .replace('__JOURNEYS__', json.dumps(journeys or {}))
            .replace('__RELEASES__', json.dumps(releases or []))
            .replace('__SCOPE__', json.dumps(scope or {}))
            .replace('__PEOPLE__', json.dumps(people or {'roles': [], 'team': [], 'sprints': {},
                                                         'backlog': [], 'owners': {}}))
            .replace('__ITEMS__', json.dumps(compact))
            .replace('__STATS__', json.dumps({
                'total': stats['total'], 'done': stats['done'],
                'implementing': stats['implementing'],
                'not_started': stats['not_started'],
                'backlog': stats['backlog'], 'funnel': stats['funnel'],
                'cancelled': stats['cancelled'], 'no_status': stats['no_status'],
                'total_effort': stats['total_effort'],
                'statuses': stats['statuses'], 'priorities': stats['priorities'],
                'types': stats['types'], 'categories': stats.get('categories') or [],
            }))
            .replace('__TIMESTAMP__', timestamp))
    return (SHELL.replace('__CSS__', CSS)
                 .replace('__JS__', js)
                 .replace('__PROJECT__', project_name)
                 .replace('__TIMESTAMP__', timestamp))


def main():
    if len(sys.argv) < 4:
        print("Usage: refresh_wbs.py <register.json> <output-html-path> <project-name>")
        sys.exit(1)

    register_path = sys.argv[1]
    html_path = sys.argv[2]
    project_name = sys.argv[3]

    register = R.load(register_path)
    # JSON rows omit their empty fields; the dashboard wants a rectangular table.
    rows = R.rows(register, "items")
    fields = []
    for row in rows:
        for name in row:
            if name not in fields:
                fields.append(name)
    items = [dict((f, row[f]) for f in fields if row.get(f) is not None)
             for row in rows]
    stats = compute_stats(items)
    # The register's categories, in order: the filter lists them first.
    stats['categories'] = list((((register.get('meta') or {}).get('settings') or {})
                                .get('vocabularies') or {}).get('category') or [])
    sprints = [s for s in (register.get('sprints') or [])
               if s.get('Starts') and s.get('Ends')]
    sprints.sort(key=lambda s: s['Starts'])
    schedule = build_schedule(items, register.get('schedule_log'), sprints)
    boards = build_boards(register, sprints)
    rule_from = ((register.get('meta') or {}).get('settings') or {}).get('closure_notes_from')
    milestones, journeys = build_milestones(register)
    releases, scope = build_releases(register)
    people = build_people(register, sprints)
    html = generate_html(project_name, items, stats, schedule, sprints, boards, rule_from,
                         milestones, journeys, releases, scope, people)

    html = html.replace('__HASH__', register['meta'].get('values_hash',''))
    # A project whose Execution folders differ from the standard says so in the
    # header, from its own declaration; a standard project shows nothing.
    import html as H
    import wbs as W
    labels = {'folder': 'Execution', 'inputs': 'Inputs', 'deliverables': 'Deliverables'}
    deviations = W.execution_layout(register, register_path)['deviations']
    layout = ('<div class="sub">Folders: ' + ' · '.join(
        '%s <code>%s</code>' % (labels[k], H.escape(v)) for k, v in deviations)
        + '</div>') if deviations else ''
    html = html.replace('__LAYOUT__', layout)
    Path(html_path).write_text(html, encoding='utf-8')
    print(f"Dashboard generated: {html_path}")
    dated = sum(1 for e in schedule.values() if e.get('d'))
    print(f"  Items: {stats['total']}, Done: {stats['done']}, "
          f"Sprints: {len(stats['sprints'])}")
    print(f"  Calendar: {len(sprints)} sprint(s) | {dated} item(s) with dates")


if __name__ == '__main__':
    main()
