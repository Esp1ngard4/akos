# -*- coding: utf-8 -*-
"""The JSON register format, shared by every register tool here.

A register is one JSON file: a `meta` envelope plus one or more named
collections of rows. The envelope is identical across tools; the collections
are whatever that tool holds.

    {
      "meta": {
        "kind": "artifact-register",
        "version": 1,
        "scope": "Atlas",
        "updated": "2026-09-01T09:40:00",
        "values_hash": "sha256:4f2a...",
        "settings": {"id_width": 2}
      },
      "artifacts": [ {...}, {...} ],
      "locations": [ {...} ]
    }

Why JSON and not a spreadsheet: every write went through a script anyway, and
the spreadsheet cost a subprocess to read, a dependency to install, and a file
lock whenever the sync client or the application had it open. What the
spreadsheet gave back - validated dropdowns at the point of typing - is now the
audit's job, which catches the same errors slightly later.

`values_hash` fingerprints the rows, not the file. A generated view records the
hash it was built from, so it can say it has gone stale rather than quietly
showing old numbers. It ignores formatting, so reindenting the file is not a
data change.

Two writers can hold the same register. Each save rewrites the whole file, so
a writer saving a copy it read before someone else's save would erase that
save without a trace. `load` therefore remembers a fingerprint of the file's
bytes, and `save` refuses when the file on disk no longer matches it: nothing
is written, and the writer reloads and makes its change again. The whole file
is fingerprinted, not `values_hash`, because a change to `meta` alone is still
someone's change.

`meta.version` is the format the register was written in. A reader compares
it with its own `FORMAT_VERSION` and refuses a newer one rather than guess at
fields it does not know: the register is then read by the tools installed
with it, or named as not read. Every tool keeps its own copy of this module,
and the copies are kept identical, so the check is the same everywhere.

This module is intentionally standard-library only, so a tool that uses it has
no install step at all.
"""
import datetime as dt
import hashlib
import io
import json
import os

FORMAT_VERSION = 1

class NewerFormat(SystemExit):
    """A register written by a newer tool than this reader.

    A SystemExit, so a tool that cannot read it stops with the message; a
    reader that can carry on without it (a portfolio reading many registers)
    catches this and names it as not read."""


def format_of(data):
    """The format a register was written in; one where it says none."""
    try:
        return int(data.get("meta", {}).get("version", 1))
    except (TypeError, ValueError):
        return 1


# What each loaded register looked like on disk: id(data) -> (data, path,
# fingerprint). Holding `data` keeps its id from being reused by another object.
_LOADED = {}


# --- reading and writing ----------------------------------------------------

def load(path):
    """Read a register. Raises SystemExit with a usable message if it cannot."""
    if not os.path.isfile(path):
        raise SystemExit("No register at %s" % path)
    with io.open(path, "rb") as fh:
        raw = fh.read()
    try:
        data = json.loads(raw.decode("utf-8"))
    except ValueError as exc:
        raise SystemExit("%s is not valid JSON: %s" % (path, exc))
    if "meta" not in data:
        raise SystemExit("%s has no 'meta' block - is it a register?" % path)
    if format_of(data) > FORMAT_VERSION:
        raise NewerFormat("%s was written by a newer tool (format %d; this one reads up to %d). Not read: "
                          "use the tools installed with it." % (path, format_of(data), FORMAT_VERSION))
    _LOADED[id(data)] = (data, os.path.abspath(path), _fingerprint(raw))
    return data


def save(path, data, touch=True, force=False):
    """Write a register, refreshing its hash and timestamp.

    Sorted keys and a trailing newline so that a diff shows what changed rather
    than a reshuffle. Refuses, writing nothing, when the file changed on disk
    after `data` was loaded from it; `force=True` overwrites deliberately. A
    register built in memory rather than loaded is not checked.
    """
    target = os.path.abspath(path)
    if format_of(data) > FORMAT_VERSION:
        raise NewerFormat("%s is format %d, newer than this tool's %d: nothing was saved, since writing it "
                          "here would drop what this tool does not know." % (path, format_of(data), FORMAT_VERSION))
    seen = _LOADED.get(id(data))
    if (not force and seen and seen[0] is data and seen[1] == target
            and os.path.exists(path)):
        with io.open(path, "rb") as fh:
            if _fingerprint(fh.read()) != seen[2]:
                raise SystemExit(
                    "%s changed on disk after it was loaded - another session or "
                    "a sync wrote to it. Nothing was saved. Reload the register "
                    "and make the change again." % path)
    if touch:
        data["meta"]["updated"] = dt.datetime.now().replace(microsecond=0).isoformat()
        data["meta"]["values_hash"] = values_hash(data)
    data["meta"].setdefault("version", FORMAT_VERSION)
    text = json.dumps(data, indent=2, ensure_ascii=False, sort_keys=True)
    tmp = path + ".tmp"
    with io.open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text + "\n")
    if os.path.exists(path):
        os.remove(path)
    os.rename(tmp, path)          # written whole, so a crash never truncates it
    _LOADED[id(data)] = (data, target, _fingerprint((text + "\n").encode("utf-8")))
    return path


def new(kind, scope, collections, settings=None):
    data = {"meta": {"kind": kind, "version": FORMAT_VERSION, "scope": scope,
                     "settings": settings or {}}}
    data.update(collections)
    return data


# --- identity ---------------------------------------------------------------

def _fingerprint(raw):
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def values_hash(data):
    """Fingerprint the rows, ignoring the envelope.

    Excludes `meta` deliberately: the timestamp and the hash itself live there,
    so including them would make every write look like a data change.
    """
    payload = dict((k, v) for k, v in data.items() if k != "meta")
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False,
                      default=str).encode("utf-8")
    return "sha256:" + hashlib.sha256(blob).hexdigest()


# --- generated views --------------------------------------------------------

VIEW_MARKER = 'data-values-hash="'


def stale_views(register_path):
    """Generated views beside the register that no longer match it.

    Returns [(filename, reason)]. A view stamps the hash it was built from, so
    this is a read of two small files - cheap enough to run after every edit,
    which is when it matters: the commands change the register and do not
    regenerate anything, so a dashboard is stale the moment you use one.
    """
    folder = os.path.dirname(os.path.abspath(register_path)) or "."
    try:
        current = load(register_path)["meta"].get("values_hash")
    except SystemExit:
        return []
    stale = []
    for name in sorted(os.listdir(folder)):
        if not name.lower().endswith(".html"):
            continue
        path = os.path.join(folder, name)
        try:
            with io.open(path, encoding="utf-8", errors="replace") as fh:
                head = fh.read(8192)
        except OSError:
            continue
        if VIEW_MARKER not in head:
            continue
        built_from = head.split(VIEW_MARKER, 1)[1].split('"', 1)[0]
        if built_from != current:
            stale.append((name, "built from different data - regenerate it"))
    return stale


# --- collection helpers -----------------------------------------------------

def rows(data, name):
    return data.get(name, [])


def add_row(data, name, row):
    """Append a row, creating the collection when the register has none yet.

    `rows` hands back a fresh empty list for a missing collection, so a row
    appended to it would be lost without a word. It stays as it is: creating
    the collection on a read would write an empty one into a register that
    never had it, and change its hash.
    """
    data.setdefault(name, []).append(row)
    return row


def get(data, name, key, value):
    for row in rows(data, name):
        if str(row.get(key, "")).strip() == str(value).strip():
            return row
    return None


def next_id(data, name, key="ID"):
    used = [int(r[key]) for r in rows(data, name)
            if str(r.get(key, "")).strip().lstrip("-").isdigit()]
    return max(used) + 1 if used else 0


def clean(value):
    """A cell as a stripped string, treating placeholders as empty."""
    if value is None:
        return ""
    text = str(value).strip()
    return "" if text in ("-", "N/A") else text


def setting(data, name, default=None):
    return data.get("meta", {}).get("settings", {}).get(name, default)
