# -*- coding: utf-8 -*-
"""The release plan: what a project is about to release.

    python report.py release-plan [--project "<folder>" ...]
                                  [--scenario NAME|FILE] [--from YYYY-MM] [--months N]

One lane per project (the folder it runs in, or each --project) on a shared
month axis, with rows for its content plans, its communications and its
releases, and what is not yet decided beside it. Read only: the content
system, the WBS registers and the stakeholder registers are never written.

Each source is read by its own tool's rules. A content piece is placed by
content-review's rule (TD.6, *Where a piece sits*): its published date, else
its WBS row's Planned End, else its sprint's window, else undated. A
communication is projected from its Last Done by its cadence (stk_register).
A release is a WBS release (TD.1, release scope).

What is derived from today (overdue, below target, the findings) is derived
when the page is drawn, from the record's as_of, and never stored.

Standard library only. `RP` is report.py, bound by report._release_plan().
"""
import glob
import io
import json
import os
import re
import sys
from datetime import date, datetime, timedelta

RP = None          # report.py, bound at import by report._release_plan()

KIND = "release-plan"
FIELD = re.compile(r"^\*\*(.+?):\*\*\s*(.*?)\s*$")
ARC_HEAD = "| Working title |"
LINK_TEXT = re.compile(r"\[([^\]]+)\]")
ISO_MONTH = re.compile(r"^(\d{4})-(\d{2})$")
ISO_DAY = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
DONE_STATES = ("published", "shipped", "sent")


# ─── Small helpers ───────────────────────────────────────────────────────────

def when(text):
    """{text, start, end} from any form dates.py reads, or an ISO day or month."""
    if not text:
        return None
    text = str(text).strip()
    m = ISO_DAY.match(text)
    if m:
        return {"text": text, "start": text, "end": text}
    m = ISO_MONTH.match(text)
    if m:
        y, mo = int(m.group(1)), int(m.group(2))
        last = (date(y + (mo == 12), mo % 12 + 1, 1) - timedelta(days=1)).isoformat()
        return {"text": text, "start": "%s-01" % text, "end": last}
    r = RP.D.resolve(text)
    return {"text": r["text"], "start": r["start"], "end": r["end"]} if r else None


def month_of(iso):
    return iso[:7] if iso else None


def months_from(first, n):
    y, m = int(first[:4]), int(first[5:7])
    out = []
    for _ in range(n):
        out.append("%04d-%02d" % (y, m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def read(path):
    with io.open(path, encoding="utf-8") as fh:
        return fh.read()


def norm(text):
    return re.sub(r"\s+", " ", (text or "").strip()).lower()


# ─── The content system (TSP.6), read by its contracts ────────────────────────
#
# The content system keeps no parser of its own, by design (its contracts,
# *What must not be built*); this one follows strategy-file-format.md and
# posts-format.md and writes nothing. If TSP.6 ever gains a reader, this moves
# to it.

def find_content(start, given=None):
    """The content system: `--content`, else `content-system/` in the project
    folder or the nearest folder above it, stopping at the repository root."""
    if given:
        return os.path.abspath(given) if os.path.isdir(given) else None
    here = os.path.abspath(start)
    while True:
        hit = os.path.join(here, "content-system")
        if os.path.isdir(os.path.join(hit, "strategies")):
            return hit
        parent = os.path.dirname(here)
        if parent == here or os.path.exists(os.path.join(here, ".git")):
            return None
        here = parent


def table_rows(lines, i):
    """The rows of the markdown table whose header is lines[i], as cell lists."""
    head = [c.strip() for c in lines[i].strip().strip("|").split("|")]
    rows = []
    for line in lines[i + 2:]:
        if not line.strip().startswith("|"):
            break
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        rows.append(dict(zip(head, cells + [""] * (len(head) - len(cells)))))
    return rows


def parse_strategy(path, scope):
    """A scope's plans: fields by their bold labels, and a campaign's arc."""
    plans, cur, lines = [], None, read(path).split("\n")
    for i, line in enumerate(lines):
        if line.startswith("## "):
            cur = None
            if line.startswith("## Plan:"):
                cur = {"name": line[len("## Plan:"):].strip(), "fields": {}, "arc": []}
                plans.append(cur)
            continue
        if cur is None:
            continue
        m = FIELD.match(line)
        if m:
            cur["fields"][m.group(1)] = m.group(2)
        elif line.startswith(ARC_HEAD):
            cur["arc"] = table_rows(lines, i)
    out = []
    for p in plans:
        f = p["fields"]
        target = {}
        for part in (f.get("Monthly target") or "").split(","):
            m = re.match(r"^\s*([\w-]+)\s+(\d+)\s*$", part)
            if m:
                target[m.group(1).lower()] = int(m.group(2))
        out.append({"name": p["name"], "serves": f.get("Serves") or "", "shape": (f.get("Shape") or "").strip().lower(),
                    "channels": [c.strip().lower() for c in (f.get("Channel") or "").split(",") if c.strip()],
                    "target": target, "started": (f.get("Started") or "").strip() or None,
                    "arc": p["arc"], "scope": scope, "file": path})
    return out


def front_matter(text):
    out = {}
    if not text.startswith("---"):
        return out
    for line in text.split("\n")[1:]:
        if line.strip() == "---":
            break
        k, _, v = line.partition(":")
        v = re.split(r"\s+#", v, maxsplit=1)[0].strip()     # a comment; a Ref's own # has no space before it
        if k.strip() and v:
            out[k.strip()] = v
    return out


def parse_index(path):
    """posts/index.md: one row per artifact, with its bundle from the link."""
    if not os.path.isfile(path):
        return []
    lines = read(path).split("\n")
    i = next((n for n, l in enumerate(lines) if l.startswith("| Date | Title |")), None)
    if i is None:
        return []
    out = []
    for r in table_rows(lines, i):
        link = LINK_TEXT.search(r.get("Link") or "")
        bundle = (link.group(1) if link else "").split("/")[0]
        out.append({"title": r.get("Title", ""), "type": r.get("Type", ""), "channel": (r.get("Channel") or "").lower(),
                    "scopes": [s.strip() for s in (r.get("Scope") or "").split(",") if s.strip()],
                    "published": (r.get("Published") or "").strip() or None, "bundle": bundle})
    return out


def read_content(csys):
    """Strategies (with their plans) and pieces (bundles), as plain data."""
    plans = []
    sdir = os.path.join(csys, "strategies")
    for cat in sorted(os.listdir(sdir)) if os.path.isdir(sdir) else []:
        for f in sorted(glob.glob(os.path.join(sdir, cat, "*.md"))):
            scope = "%s/%s" % (cat, os.path.basename(f)[:-3])
            plans.extend(parse_strategy(f, scope))
    index = parse_index(os.path.join(csys, "posts", "index.md"))
    pieces = {}
    pdir = os.path.join(csys, "posts")
    for b in sorted(os.listdir(pdir)) if os.path.isdir(pdir) else []:
        bb = os.path.join(pdir, b, "backbone.md")
        if not os.path.isfile(bb):
            continue
        fm = front_matter(read(bb))
        arts = [a for a in index if a["bundle"] == b]
        status = fm.get("status")
        if not status:     # older bundles: read from the index, never written back (posts-format.md)
            status = ("published" if arts and all(a["published"] for a in arts)
                      else "locked" if arts else "drafting")
        pub = fm.get("published") or (max(a["published"] for a in arts) if arts and all(a["published"] for a in arts) else None)
        scope = fm.get("scope") or (arts[0]["scopes"][0] if arts and arts[0]["scopes"] else None)
        pieces[b] = {"bundle": b, "status": status, "published": pub, "wbs": fm.get("wbs"), "scope": scope,
                     "title": arts[0]["title"] if arts else b[11:].replace("-", " "),
                     "artifacts": [{"type": a["type"], "channel": a["channel"], "published": a["published"]} for a in arts]}
    return plans, pieces, index


# ─── WBS registers (TSP.1) ───────────────────────────────────────────────────

class Registers(object):
    """Every WBS register under the project folders and the folders holding
    their content systems, by meta.scope: a piece's Ref may point at any of
    them (posts-format.md, *WBS Ref*)."""

    def __init__(self, roots):
        import wbs as WBS
        self.WBS = WBS
        self.by_scope, self.paths, seen = {}, [], set()
        for root in roots:
            for p in WBS.wbs_registers(root):
                k = os.path.normcase(os.path.realpath(p))
                if k not in seen:
                    seen.add(k)
                    self.paths.append(p)
        for p in self.paths:
            try:
                w = RP.Wbs(p)
            except SystemExit:
                continue
            self.by_scope.setdefault(norm(w.scope), []).append(w)

    def row(self, ref):
        """(Wbs, row) for `<scope>#<ID>`, else (None, why)."""
        scope, _, rid = (ref or "").rpartition("#")
        if not scope or not rid.strip().isdigit():
            return None, "not a WBS Ref"
        hits = self.by_scope.get(norm(scope)) or []
        if len(hits) != 1:
            return None, "no WBS register is scoped %s" % scope if not hits else "two registers are scoped %s" % scope
        w = hits[0]
        row = w.items.get(int(rid))
        return (w, row) if row else (None, "%s has no row %s" % (scope, rid))

    def placed(self, ref):
        """content-review's rule past `published`: the row's Planned End, else
        the window of its sprint. (when, None) or (None, why)."""
        w, row = self.row(ref)
        if not w:
            return None, row
        if row.get("Status") == "Cancelled":
            return None, "its row is Cancelled"
        pe = when(row.get("Planned End"))
        if pe:
            return pe, None
        sprint = row.get("Sprint Planned") or row.get("Sprint Added")
        for s in RP.R.rows(w.data, "sprints"):
            if s.get("Sprint") == sprint:
                return {"text": "%s (ends %s)" % (sprint, s["Ends"]), "start": s["Starts"], "end": s["Ends"]}, None
        return None, "its row has no Planned End and no sprint"


# ─── Scopes ──────────────────────────────────────────────────────────────────

def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")


def new_scope(key, name, folder=None):
    return {"key": key, "name": name, "folder": folder, "plans": [], "other": [], "comms": [],
            "releases": [], "held": {}, "missing": [], "wbs_scopes": []}


def scope_name(folder, paths):
    """A project's name: its registers' scope, else its folder's name."""
    for p in paths:
        try:
            s = RP.R.load(p).get("meta", {}).get("scope")
        except SystemExit:
            s = None
        if s:
            return s
    return os.path.basename(os.path.abspath(folder))


def content_lane(scope_path, served, extra):
    """The lane a content scope belongs to: the one project its content system
    serves; else the project whose name its slug carries (`projects/atlas` ->
    Atlas); else a lane of its own, named by the scope."""
    if len(served) == 1:
        return served[0]
    s = (scope_path or "").partition("/")[2]
    for lane in served:
        if s and (slug(lane["name"]) == s or s.startswith(slug(lane["name"]) + "-")):
            return lane
    if not scope_path:
        return None
    if scope_path not in extra:
        extra[scope_path] = new_scope(scope_path, scope_path)
    return extra[scope_path]


def shown(path, base):
    try:
        return os.path.relpath(path, base)
    except ValueError:
        return path


# ─── Building the record ─────────────────────────────────────────────────────

def content_item(title, kind_bits, bundle, state, at, ref=None, why=None):
    it = {"title": title, "what": kind_bits, "bundle": bundle, "state": state}
    if at:
        it.update(date=at["end"], date_text=at["text"])
    if ref:
        it["ref"] = ref
    if why:
        it["why"] = why
    return it


def piece_place(piece, regs):
    """(state, when, why) for a started piece, by content-review's rule."""
    st = piece["status"]
    if st == "dropped":
        return st, None, None
    if st == "published":
        return st, when(piece["published"]), None if piece["published"] else "published with no date"
    if piece.get("wbs"):
        at, why = regs.placed(piece["wbs"])
        return st, at, why
    return st, None, "no WBS Ref"


def plan_of(p, regs, pieces, in_arc, base):
    """A plan as drawn: its arc read as pieces, by content-review's rule."""
    plan = {"name": p["name"], "serves": p["serves"], "shape": p["shape"], "channels": p["channels"],
            "target": p["target"], "started": p["started"], "content_scope": p["scope"],
            "file": shown(p["file"], base), "items": [], "pointers": []}
    groups = []                 # arc rows of one bundle read as one piece
    for row in p["arc"]:
        sl = (LINK_TEXT.search(row.get("Piece") or "") or [None, None])[1]
        gk = sl or row.get("Bundle") or row.get("Working title")
        g = next((x for x in groups if x["key"] == gk), None)
        if not g:
            g = {"key": gk, "slug": sl, "rows": []}
            groups.append(g)
        g["rows"].append(row)
    for g in groups:
        title = g["rows"][0].get("Working title", "")
        bits = ", ".join(" ".join(x for x in (r.get("Type"), r.get("Channel")) if x) for r in g["rows"])
        ref = next((r.get("WBS") for r in g["rows"] if r.get("WBS")), None)
        piece = pieces.get(g["slug"]) if g["slug"] else None
        if g["slug"]:
            in_arc.add(g["slug"])
        if piece:
            st, at, why = piece_place(dict(piece, wbs=piece.get("wbs") or ref), regs)
            if st != "dropped":
                plan["items"].append(content_item(title, bits, g["slug"], st, at, piece.get("wbs") or ref, why))
        elif g["slug"]:
            plan["items"].append(content_item(title, bits, g["slug"], "committed", None, ref, "its piece folder is not found"))
        elif ref:
            at, why = regs.placed(ref)
            plan["items"].append(content_item(title, bits, g["key"], "committed", at, ref, why))
        else:
            plan["items"].append(content_item(title, bits, g["key"], "candidate", None))
    return plan


def build(args):
    as_of = date.fromisoformat(args.as_of) if args.as_of else date.today()
    stk = RP._stk()
    folders = []
    for f in args.project or [os.getcwd()]:
        f = os.path.abspath(f)
        if f not in folders:
            folders.append(f)
    base = os.path.dirname(folders[0])
    csys_of = {f: find_content(f, args.content) for f in folders}
    regs = Registers(folders + sorted({os.path.dirname(c) for c in csys_of.values() if c}))
    window = months_from(args.start or (as_of.replace(day=1) - timedelta(days=1)).strftime("%Y-%m"), args.months)

    scopes, extra = [], {}
    for f in folders:
        wbs_paths = regs.WBS.wbs_registers(f)
        stk_paths = stk.all_registers(f) if stk else []
        name = scope_name(f, wbs_paths + stk_paths[:1])
        lane = new_scope(name, name, f)
        lane["_wbs"], lane["_stk"] = wbs_paths, (stk_paths[0] if stk_paths else None)
        lane["wbs_scopes"] = [RP.R.load(p).get("meta", {}).get("scope") for p in wbs_paths]
        scopes.append(lane)
    sources = {"content": None, "wbs": len(regs.paths), "stakeholders": 0, "not_found": []}

    # Content, per content system, each read once.
    found = sorted({c for c in csys_of.values() if c})
    if found:
        sources["content"] = "; ".join(shown(c, base) for c in found)
    else:
        sources["not_found"].append("content system")
    content_plans = set()
    for csys in found:
        served = [l for l in scopes if csys_of[l["folder"]] == csys]
        plans, pieces, index = read_content(csys)
        in_arc = set()
        for p in plans:
            lane = content_lane(p["scope"], served, extra)
            plan = plan_of(p, regs, pieces, in_arc, base)
            if p["shape"] == "always-on":
                # Rate per month and channel: index rows of the scope, counted
                # by Published (content-review, *Rate delivery*).
                plan["rate"] = [{"month": mon, "channel": ch, "target": plan["target"].get(ch),
                                 "published": sum(1 for a in index if a["published"] and a["published"][:7] == mon
                                                  and a["channel"] == ch and p["scope"] in a["scopes"])}
                                for mon in window for ch in plan["channels"]]
            lane["plans"].append(plan)
            content_plans.add((norm(p["scope"]), norm(p["name"])))
        # Pieces outside any arc: on an always-on plan of their scope, else "Other pieces".
        for b, piece in sorted(pieces.items()):
            if b in in_arc:
                continue
            lane = content_lane(piece.get("scope"), served, extra)
            if not lane:
                continue
            st, at, why = piece_place(piece, regs)
            if st == "dropped":
                continue
            if not piece["artifacts"] and piece.get("wbs"):     # no index row yet: the WBS row names it
                _w, row = regs.row(piece["wbs"])
                if _w:
                    piece["title"] = row.get("Title") or piece["title"]
            bits = ", ".join(" ".join(x for x in (a["type"], a["channel"]) if x) for a in piece["artifacts"])
            item = content_item(piece["title"], bits, b, st, at, piece.get("wbs"), why)
            chans = {a["channel"] for a in piece["artifacts"]}
            home = next((pl for pl in lane["plans"] if pl["shape"] == "always-on" and chans & set(pl["channels"])), None)
            (home["items"] if home else lane["other"]).append(item)

    # Communications, from each project's stakeholder register; none, none drawn.
    for lane in scopes:
        reg = lane.pop("_stk")
        if not reg:
            lane["missing"].append("stakeholder register")
            continue
        sources["stakeholders"] += 1
        data = RP.R.load(reg)
        sprints = stk.sprint_calendar(reg)
        for c in RP.R.rows(data, "communications"):
            if not stk.S.is_active(c):
                continue
            comm = {"id": c.get("ID"), "what": c.get("What", ""), "cadence": c.get("Cadence", ""),
                    "channel": c.get("Channel", ""), "last_done": c.get("Last Done")}
            if stk.is_content(c):
                text = stk.S.clean(c.get("Channel"))[len("content:"):].strip()
                cs, pn = [t.strip() for t in (re.split(r"\s*(?:›|>)\s*", text, maxsplit=1) + [""])[:2]]
                comm["points_to"] = {"scope": cs, "plan": pn,
                                     "found": (norm(cs), norm(pn)) in content_plans if found else None}
                for l in scopes + list(extra.values()):
                    for pl in l["plans"]:
                        if comm["points_to"]["found"] and norm(pl["content_scope"]) == norm(cs) and norm(pl["name"]) == norm(pn):
                            pl["pointers"].append("%s %s" % (lane["name"], comm["id"]))
            elif stk.S.cadence_kind(c.get("Cadence")) == "on event":
                comm["event"] = True
            else:
                comm["markers"] = project_comm(c, sprints, as_of, window)
            lane["comms"].append(comm)

    # Releases, from each project's WBS registers.
    for lane in scopes:
        for path in lane.pop("_wbs"):
            data = RP.R.load(path)
            for rel in regs.WBS.releases(data):
                st = regs.WBS.release_state(data, rel)
                if st["status"] == "Dropped":
                    continue
                shipped = st["status"] == "Shipped"
                at = when(st["shipped_on"] if shipped else (st["plan"] or st["baseline"]))
                item = {"id": st["id"], "title": st["title"], "state": "shipped" if shipped else "planned",
                        "baseline": st["baseline"], "counts": regs.WBS.counts_text(st["counts"], st["done"]),
                        "scope": data["meta"].get("scope")}
                if at:
                    item.update(date=at["end"], date_text=at["text"])
                lane["releases"].append(item)

    lanes = scopes + list(extra.values())
    for lane in lanes:
        lane["held"] = {"plans": len(lane["plans"]), "communications": len(lane["comms"]),
                        "releases": len(lane["releases"])}
        if lane["folder"]:
            if not csys_of[lane["folder"]]:
                lane["missing"].append("content system")
            elif not lane["plans"] and not lane["other"]:
                lane["missing"].append("content strategy")
            lane["folder"] = shown(lane["folder"], base)

    rec = {"kind": KIND, "as_of": as_of.isoformat(), "generated": datetime.now().isoformat(timespec="seconds"),
           "window": window, "narrowed": None, "sources": sources, "scopes": lanes}
    return rec, regs


def project_comm(c, sprints, as_of, window):
    """Markers for a communication in the window: `sent` at Last Done, `due`
    at each date its cadence brings it due. Past `due` markers collapse to the
    latest missed one; the view calls it overdue."""
    stk = RP._stk()
    lo = date.fromisoformat(window[0] + "-01")
    y, m = int(window[-1][:4]), int(window[-1][5:7])
    hi = date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1)
    last = date.fromisoformat(c["Last Done"]) if c.get("Last Done") else None
    out = []
    if last and lo <= last <= hi:
        out.append({"date": last.isoformat(), "kind": "sent"})
    kind = stk.S.cadence_kind(c.get("Cadence"))
    due = []
    if kind == "per sprint" and sprints:
        for s, e in sprints:
            if e < lo:
                continue
            if s > hi:
                break
            if last and s <= last:      # done in this sprint, or the sprint ended before it was last done
                continue
            due.append(e)
    else:
        step = stk.PERIODS.get(kind) or (lambda d: d + timedelta(days=14))
        d = step(last) if last else as_of
        while d <= hi:
            if d >= lo:
                due.append(d)
            d = step(d)
    past = [d for d in due if d < as_of]
    for d in ([past[-1]] if past else []) + [d for d in due if d >= as_of]:
        out.append({"date": d.isoformat(), "kind": "due"})
    return out


# ─── Scenarios ───────────────────────────────────────────────────────────────

def scenario_path(name, out_dir):
    if name.lower().endswith(".json") or os.path.sep in name or "/" in name:
        return os.path.abspath(name)
    return os.path.join(out_dir, "Scenarios", name + ".json")


def lane_for(rec, text):
    """A lane by its name, or by the scope of one of its WBS registers."""
    for l in rec["scopes"]:
        if norm(l["name"]) == norm(text) or norm(text) in [norm(s) for s in l.get("wbs_scopes") or []]:
            return l
    return None


def apply_scenario(rec, path, root, regs):
    """Each proposal resolved to a lane and a row, drawn as proposed. A ref
    that does not resolve is listed, never drawn and never dropped."""
    raw = json.load(io.open(path, encoding="utf-8"))
    props = raw.get("proposals") if isinstance(raw, dict) else raw
    name = (raw.get("name") if isinstance(raw, dict) else None) or os.path.basename(path)[:-5]
    out = {"name": name, "file": os.path.relpath(path, root) if path.startswith(root) else path,
           "proposals": [], "unresolved": []}
    for p in props or []:
        ref, at = (p.get("ref") or "").strip(), when(p.get("month"))
        hit, why = None, None
        if not at:
            why = "the month %r is not a date this tool reads" % p.get("month")
        elif ref.lower().startswith("content:"):
            parts = [t.strip() for t in re.split(r"\s*(?:›|>)\s*", ref[len("content:"):].strip())]
            if len(parts) != 3:
                why = "a content ref is content: <scope> › <plan> › <working title>"
            else:
                for l in rec["scopes"]:
                    for pl in l["plans"]:
                        if norm(pl["content_scope"]) == norm(parts[0]) and norm(pl["name"]) == norm(parts[1]):
                            it = next((i for i in pl["items"] if norm(i["title"]) == norm(parts[2])), None)
                            if it:
                                hit = {"lane": l["key"], "row": "plan:" + pl["name"], "title": it["title"],
                                       "real": it.get("date_text")}
                why = None if hit else "no plan item %s in %s › %s" % (parts[2], parts[0], parts[1])
        else:
            scope, _, tail = ref.rpartition("#")
            lane = lane_for(rec, scope) if scope else None
            if not lane:
                why = "no scope %s in this plan" % (scope or ref)
            elif re.match(r"^R\d+$", tail):
                rel = next((r for r in lane["releases"] if r["id"] == tail), None)
                hit = rel and {"lane": lane["key"], "row": "releases", "title": "%s %s" % (tail, rel["title"]),
                               "real": rel.get("date_text")}
                why = None if hit else "%s has no release %s" % (lane["name"], tail)
            elif re.match(r"^C\.\d+$", tail):
                c = next((c for c in lane["comms"] if c["id"] == tail), None)
                hit = c and {"lane": lane["key"], "row": "comms", "title": "%s %s" % (tail, c["what"]), "real": None}
                why = None if hit else "%s has no communication %s" % (lane["name"], tail)
            elif tail.isdigit():
                for pl in lane["plans"]:
                    it = next((i for i in pl["items"] if norm(i.get("ref")) == norm(ref)), None)
                    if it:
                        hit = {"lane": lane["key"], "row": "plan:" + pl["name"], "title": it["title"],
                               "real": it.get("date_text")}
                if not hit:
                    w, row = regs.row(ref)
                    hit = w and {"lane": lane["key"], "row": "releases", "title": "#%s %s" % (tail, row["Title"]),
                                 "real": (when(row.get("Planned End")) or {}).get("text")}
                    why = None if hit else row
            else:
                why = "not a ref this tool reads"
        if hit:
            hit.update(ref=ref, date=at["end"], date_text=at["text"], note=p.get("note"))
            out["proposals"].append(hit)
        else:
            out["unresolved"].append({"ref": ref, "month": p.get("month"), "why": why})
    rec["scenario"] = out
    return rec


# ─── Findings, derived when drawn ────────────────────────────────────────────

def findings(rec):
    as_of = rec["as_of"]
    this_month = as_of[:7]
    out = []
    for l in rec["scopes"]:
        for it in [i for pl in l["plans"] for i in pl["items"]] + l["other"]:
            if it["state"] in ("committed", "drafting", "locked") and not it.get("date"):
                out.append(("Committed, no date", "%s: %s, %s" % (it["title"], it["state"], it.get("why") or "no date"),
                            it.get("ref") or it["bundle"]))
            elif it["state"] in ("committed", "drafting", "locked") and it["date"] < as_of:
                out.append(("Overdue piece", "%s: planned %s, %s" % (it["title"], it["date_text"], it["state"]),
                            it.get("ref") or it["bundle"]))
        for pl in l["plans"]:
            src = "%s › %s" % (pl["content_scope"], pl["name"])
            if not pl["serves"]:
                out.append(("Plan with no goal", "%s names no goal in Serves" % src, pl["file"]))
            started = pl.get("started") or "0000-00"
            for r in pl.get("rate") or []:
                if r["target"] and started <= r["month"] < this_month and r["published"] < r["target"]:
                    out.append(("Below target", "%s, %s %s: %d of %d published" % (src, r["month"], r["channel"],
                                                                                 r["published"], r["target"]), pl["file"]))
        for c in l["comms"]:
            missed = [m for m in c.get("markers") or [] if m["kind"] == "due" and m["date"] < as_of]
            if missed:
                out.append(("Overdue communication", "%s %s: due %s, last done %s" % (c["id"], c["what"], missed[-1]["date"],
                                                                                    c["last_done"] or "never"),
                            "%s %s" % (l["name"], c["id"])))
            pt = c.get("points_to")
            if pt and pt["found"] is False:
                out.append(("Content plan not found", "%s %s points to %s › %s, which the content system does not hold"
                            % (c["id"], c["what"], pt["scope"], pt["plan"]), "%s %s" % (l["name"], c["id"])))
    return out


# ─── The view ────────────────────────────────────────────────────────────────

STATE_CLASS = {"published": "done", "shipped": "done", "sent": "done", "committed": "plan", "planned": "plan",
               "drafting": "work", "locked": "work", "due": "due", "overdue": "late", "proposed": "prop",
               "candidate": "none"}

CSS = """
table.rp { table-layout:fixed; min-width:820px; }
table.rp th, table.rp td { border-bottom:1px solid var(--grid); padding:4px 5px; vertical-align:top; text-align:left; }
table.rp col.lab { width:190px; }
table.rp thead th { font-size:11px; color:var(--ink2); font-weight:600; }
table.rp th.now, table.rp td.now { background:rgba(42,120,214,0.06); }
table.rp tr.rp-scope th { padding-top:14px; font-size:13px; border-bottom:1px solid var(--border);
  text-transform:none; letter-spacing:0; color:var(--ink); }
table.rp tr.rp-scope th .small { font-weight:400; margin-left:6px; }
table.rp td.rp-lab { color:var(--ink2); font-size:12px; overflow:hidden; text-overflow:ellipsis; }
table.rp tr.rp-load td { font-size:11px; color:var(--ink2); }
.rp-bar { display:block; height:5px; border-radius:3px; background:var(--s1); margin-top:2px; opacity:.6; }
.rpc { display:block; font-size:11px; line-height:1.3; border-radius:6px; padding:2px 6px; margin:2px 0;
  border:1px solid var(--border); background:var(--surface); overflow-wrap:anywhere; }
.rpc b { font-weight:600; }
.rpc.done { background:var(--donebg); } .rpc.plan { border-color:var(--s1); }
.rpc.work { background:var(--nonebg); border-color:var(--s1); } .rpc.due { background:var(--warnbg); }
.rpc.late { background:var(--critbg); color:var(--critink); border-color:var(--crit); }
.rpc.prop { border:1.5px dashed var(--ink2); background:transparent; }
.rpc.none { color:var(--ink2); background:var(--nonebg); }
.rp-und .rpc { display:inline-block; margin-right:4px; }
.rp-rate { font-size:11px; color:var(--ink2); }
.rp-rate .miss { color:var(--critink); font-weight:600; }
.rp-banner { border:1.5px dashed var(--ink2); border-radius:10px; padding:10px 14px; margin-bottom:14px; background:var(--warnbg); }
.rp-legend .rpc { display:inline-block; margin-right:6px; }
"""


def chip(state, title, extra=""):
    return '<span class="rpc %s" title="%s"><b>%s</b> · %s%s</span>' % (
        STATE_CLASS.get(state, "none"), RP.e("%s: %s" % (state, title)), RP.e(state), RP.e(title),
        (" · " + RP.e(extra)) if extra else "")


def cell_of(iso, window):
    """The window month a date falls in; open work before it stays in the
    first column (shown overdue), anything after it is counted as later."""
    m = month_of(iso)
    if m < window[0]:
        return "before"
    if m > window[-1]:
        return "after"
    return m


def render(rec):
    RP_e = RP.e
    as_of, window = rec["as_of"], rec["window"]
    now = as_of[:7]
    scen = rec.get("scenario")
    props = (scen or {}).get("proposals") or []
    load = {m: 0 for m in window}

    def live_state(it):
        st = it["state"]
        if st in ("committed", "drafting", "locked", "planned") and it.get("date") and it["date"] < as_of:
            return "overdue"
        return st

    def row_cells(items, label_title, extra_cells=None):
        cells = {m: [] for m in window}
        later = 0
        for it in items:
            if not it.get("date"):
                continue
            c = cell_of(it["date"], window)
            st = live_state(it)
            if c == "before":
                if st in DONE_STATES:
                    continue
                c = window[0]
            if c == "after":
                later += 1
                continue
            cells[c].append(it["html"] if "html" in it else chip(st, it["title"], it.get("date_text")))
            load[c] += 1
        for m, h in (extra_cells or {}).items():
            if m in cells:
                cells[m].insert(0, h)
        lab = label_title + (' <span class="muted">· %d later</span>' % later if later else "")
        return "<tr><td class=\"rp-lab\">%s</td>%s</tr>" % (lab, "".join(
            '<td%s>%s</td>' % (' class="now"' if m == now else "", "".join(cells[m])) for m in window))

    head = "".join('<th%s>%s</th>' % (' class="now"' if m == now else "",
                                      datetime(int(m[:4]), int(m[5:7]), 1).strftime("%b %Y")) for m in window)
    body, quiet = [], []
    for l in rec["scopes"]:
        mine = [p for p in props if p["lane"] == l["key"]]
        rows, undecided = [], []
        for pl in l["plans"]:
            label = "Content · %s%s" % (RP_e(pl["name"]), ' <span class="muted">· %s points here</span>'
                                        % RP_e(", ".join(pl["pointers"])) if pl["pointers"] else "")
            items = [dict(i) for i in pl["items"]]
            for p in mine:
                if p["row"] == "plan:" + pl["name"]:
                    items.append({"title": p["title"], "date": p["date"], "state": "proposed",
                                  "html": chip("proposed", p["title"], p["date_text"] + (" (now %s)" % p["real"] if p.get("real") else " (now undated)"))})
            rate = {}
            if pl.get("rate") is not None:
                started = pl.get("started") or "0000-00"
                for m in window:
                    bits = []
                    for r in [r for r in pl["rate"] if r["month"] == m]:
                        if m < now:
                            scored = r["target"] and m >= started
                            miss = scored and r["published"] < r["target"]
                            bits.append('<span class="%s">%s %d%s</span>' % ("miss" if miss else "", RP_e(r["channel"]), r["published"],
                                                                            "/%d" % r["target"] if scored else ""))
                        elif m == now:
                            bits.append("%s %d%s so far" % (RP_e(r["channel"]), r["published"], "/%d" % r["target"] if r["target"] else ""))
                        elif r["target"]:
                            bits.append("%s target %d" % (RP_e(r["channel"]), r["target"]))
                    if bits:
                        rate[m] = '<div class="rp-rate">%s</div>' % " · ".join(bits)
            if any(i.get("date") for i in items) or rate:
                rows.append(row_cells(items, label, rate))
            undecided += [i for i in pl["items"] if not i.get("date")]
        if l["other"]:
            if any(i.get("date") for i in l["other"]):
                rows.append(row_cells(l["other"], "Content · other pieces"))
            undecided += [i for i in l["other"] if not i.get("date")]
        comm_items = []
        for c in l["comms"]:
            if c.get("points_to") or c.get("event"):
                continue
            by_month = {}
            for mk in c.get("markers") or []:
                st = "overdue" if mk["kind"] == "due" and mk["date"] < as_of else mk["kind"]
                by_month.setdefault((month_of(mk["date"]), st), []).append(mk["date"])
            for (m, st), ds in sorted(by_month.items()):
                comm_items.append({"date": ds[0], "state": st, "title": "%s %s" % (c["id"], c["what"]),
                                   "html": chip(st, "%s %s" % (c["id"], c["what"]), ("×%d" % len(ds)) if len(ds) > 1 else ds[0])})
        comm_items += [{"date": p["date"], "state": "proposed", "title": p["title"],
                        "html": chip("proposed", p["title"], p["date_text"])} for p in mine if p["row"] == "comms"]
        if comm_items:
            rows.append(row_cells(comm_items, "Communications"))
        rel_items = [dict(r, title="%s %s" % (r["id"], r["title"])) for r in l["releases"]]
        for r in rel_items:
            r["html"] = chip(live_state(r), r["title"], "%s · %s" % (r.get("date_text") or "", r["counts"]))
        rel_items += [{"date": p["date"], "state": "proposed", "title": p["title"],
                       "html": chip("proposed", p["title"], p["date_text"] + (" (now %s)" % p["real"] if p.get("real") else ""))}
                      for p in mine if p["row"] == "releases"]
        if rel_items:
            rows.append(row_cells(rel_items, "Releases"))
        undecided += [r for r in l["releases"] if not r.get("date")]
        events = [c for c in l["comms"] if c.get("event")]
        held = l["held"]
        held_text = ", ".join("%d %s" % (n, k[:-1] if n == 1 else k) for k, n in held.items() if n)
        missing = (" · not found: %s" % ", ".join(l["missing"])) if l["missing"] else ""
        if not rows and not undecided and not events:
            quiet.append("%s%s" % (l["name"], " (%s)" % held_text if held_text else ""))
            continue
        und = "".join(chip(i["state"], i["title"], i.get("what") or i.get("why") or "") for i in undecided)
        und += "".join(chip("candidate", "%s %s" % (c["id"], c["what"]), c["cadence"]) for c in events)
        body.append('<tr class="rp-scope"><th colspan="%d">%s<span class="small">%s%s</span></th></tr>'
                    % (len(window) + 1, RP_e(l["name"]), RP_e(held_text or "nothing held"), RP_e(missing)))
        body += rows
        if und:
            body.append('<tr class="rp-und"><td class="rp-lab">Undecided</td><td colspan="%d">%s</td></tr>' % (len(window), und))
    peak = max(load.values() or [1]) or 1
    load_row = '<tr class="rp-load"><td class="rp-lab">Load</td>%s</tr>' % "".join(
        '<td%s>%d<span class="rp-bar" style="width:%d%%"></span></td>' % (' class="now"' if m == now else "", load[m], 100 * load[m] // peak)
        for m in window)
    table = ('<table class="rp"><colgroup><col class="lab">%s</colgroup><thead><tr><th></th>%s</tr></thead>'
             '<tbody>%s%s</tbody></table>' % ("<col>" * len(window), head, load_row, "".join(body)))
    if not body:
        table = '<p class="muted">Nothing to go out in this window: no dated pieces, communications or releases, and nothing undecided.</p>'
    legend = '<p class="small rp-legend">%s</p>' % "".join(
        chip(s, w) for s, w in (("published", "out"), ("committed", "promised, not started"), ("drafting", "being written"),
                                ("due", "a communication falls due"), ("overdue", "past its date, not out"),
                                ("candidate", "not decided"), ("proposed", "a scenario's pencilled date")))
    src = rec["sources"]
    reads = ["content: %s" % (src["content"] or "no content system found"), "%d WBS registers" % src["wbs"],
             "%d stakeholder register%s" % (src["stakeholders"], "" if src["stakeholders"] == 1 else "s")]
    fs = findings(rec)
    fhtml = ('<section class="card"><h2>Findings</h2><table><tbody>%s</tbody></table></section>'
             % "".join("<tr><td>%s</td><td>%s</td><td class=\"small\">%s</td></tr>" % (RP_e(k), RP_e(t), RP_e(s)) for k, t, s in fs)
             if fs else '<section class="card"><h2>Findings</h2><p class="muted">None.</p></section>')
    banner = ""
    if scen:
        banner = ('<div class="rp-banner"><b>Scenario: %s</b> · %d proposal%s from %s. Proposed dates are pencilled, not '
                  'commitments: nothing in the registers has changed.%s</div>'
                  % (RP_e(scen["name"]), len(props), "" if len(props) == 1 else "s", RP_e(scen["file"]),
                     "".join("<br>Not drawn: %s (%s), %s" % (RP_e(u["ref"]), RP_e(u["month"]), RP_e(u["why"]))
                             for u in scen["unresolved"])))
    quiet_html = ('<p class="small">Nothing to go out: %s.</p>' % RP_e("; ".join(quiet))) if quiet else ""
    body_html = ('<style>%s</style>%s<section class="card"><h2>What goes out, by month%s</h2>%s%s%s</section>%s'
                 % (CSS, banner, RP.info_tip(RP_e(INFO)), legend, table, quiet_html, fhtml))
    sub = "As of %s · %s to %s · read %s%s" % (
        as_of, window[0], window[-1], "; ".join(reads),
        " · %s" % rec["narrowed"] if rec.get("narrowed") else "")
    title = "Release plan" + (" · scenario %s" % scen["name"] if scen else "")
    return RP.page(title, RP_e(sub), body_html,
                   footer="Generated from the content system, the WBS and the stakeholder registers; nothing in them is "
                          "written. Overdue and below target are read against the as-of date when the page is drawn.")


INFO = ("One lane per area or project. Content pieces sit where the content roadmap puts them: published date, else "
        "the WBS row's planned end, else its sprint. Communications are projected from when they were last done by "
        "their cadence. Releases are the WBS's. Undecided lists what has no date yet: candidates, committed work "
        "with no date, and communications sent on an event.")


# ─── The command ─────────────────────────────────────────────────────────────

def cmd(args):
    rec, regs = build(args)
    first = os.path.abspath((args.project or [os.getcwd()])[0])
    out_dir = os.path.join(args.out_dir or RP.reports_root(first), "Release Plan")
    if args.scenario:
        path = scenario_path(args.scenario, out_dir)
        if not os.path.isfile(path):
            sys.exit("No scenario file at %s.\nWrite one: {\"name\": ..., \"proposals\": "
                     "[{\"ref\": ..., \"month\": \"Feb-27\", \"note\": ...}]}" % path)
        apply_scenario(rec, path, os.path.dirname(first), regs)
        page_path = path[:-5] + ".html"
        with io.open(page_path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(render(rec))
        s = rec["scenario"]
        print("Scenario %s: %d drawn, %d not drawn -> %s" % (s["name"], len(s["proposals"]), len(s["unresolved"]), page_path))
        for u in s["unresolved"]:
            print("  not drawn: %s - %s" % (u["ref"], u["why"]))
        return 0
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, "%s Release Plan.json" % rec["as_of"])
    RP.write_record(path, rec)
    lanes = [l for l in rec["scopes"]]
    print("Release plan %s to %s: %d scopes -> %s" % (rec["window"][0], rec["window"][-1], len(lanes), path[:-5] + ".html"))
    print("  read: content %s; %d WBS registers; %d stakeholder registers"
          % (rec["sources"]["content"] or "not found", rec["sources"]["wbs"], rec["sources"]["stakeholders"]))
    for k, t, s in findings(rec):
        print("  %s: %s  [%s]" % (k, t, s))
    return 0
