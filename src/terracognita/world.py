"""One analysis of a repository: what the page is sent."""

import hashlib
import json
import tempfile
from collections import Counter
from pathlib import Path

from . import diff, geometry, highlights, source
from .layout import layout
from .references import trace

SENT = ("name", "term", "kind", "parent", "file", "spans", "state", "reasons", "unreadable", "inside",
        "language")


def tell_apart(sent, symbols):
    """Put the folder in front of a module's name where two modules share a name."""
    names = Counter((s["language"], s["name"]) for s in sent.values() if s["kind"] == "container")
    for symbol in sent.values():
        if symbol["kind"] == "container" and names[symbol["language"], symbol["name"]] > 1:
            if parent := symbols.get(symbol["parent"]):
                symbol["name"] = f"{parent['name']}.{symbol['name']}"


class World:
    def __init__(self, id, repo, plugin, from_rev=None, to_rev=None):
        self.id, self.repo, self.plugin = id, Path(repo).resolve(), plugin
        self.scratch = tempfile.TemporaryDirectory(prefix="terracognita-")
        described = plugin.request("describe")
        self.icons = described["icons"]
        self.without_imports = set(described["without_imports"])
        self.old, self.new, self.graphs, self.diff = diff.analyse(
            self.repo, plugin, from_rev, to_rev, self.scratch.name)
        self.compared = [self.old.label, self.new.label]
        # An agent's highlights replace the rules on what is urgent.
        self.highlights = highlights.load(self.repo, self.old, self.new)
        if self.highlights is not None:
            diff.highlight(self.diff, self.highlights)
        self.plan = highlights.load(self.repo, self.old, self.new, "plan")
        # Kept now, so that line numbers still fit if the files are edited afterwards.
        self.contents = [{s["file"]: side.read(s["file"])
                          for s in graph["symbols"] if s["file"] in side.files}
                         for side, graph in zip((self.old, self.new), self.graphs)]
        self.files = {f["path"]: tuple(diff.contents(f["path"], side) or b""
                                       for side in (self.old, self.new))
                      for f in self.diff["files"]}
        self.baseline = bool(self.graphs[0]["symbols"])
        symbols = self.diff["symbols"]
        # Traced before the layout, which puts things that refer to each other side by side.
        self.found = self.ask(self.new, sorted(symbols.keys()
                                               & {s["id"] for s in self.graphs[1]["symbols"]}))
        self.before, self.after = ({s["id"]: s for s in g["symbols"]} for g in self.graphs)
        self.broken = {f["path"] for f in self.graphs[1]["files"] if f["problem"]}
        # The links in each file, old and new. Those on the globe are looked up now, while
        # the plugin has them at hand, and the rest when a window first needs them.
        self.linked = [{}, {}]
        self.find_links(1, {s["file"] for s in symbols.values() if s["file"] in self.new.files})
        self.cells, self.borders, self.outlines, places = geometry.draw(
            layout(symbols, self.found["edges"]), symbols)
        self.places = places
        self.traced = None

    def payload(self):
        symbols = {id: {**{key: s[key] for key in SENT}, **self.places[id]}
                   for id, s in self.diff["symbols"].items() if id in self.places}
        tell_apart(symbols, self.diff["symbols"])
        return {
            "id": self.id, "repository": self.repo.name, "from": self.old.label,
            "to": self.new.label, "baseline": self.baseline, "symbols": symbols,
            "removed": self.diff["removed"], "files": self.diff["files"],
            "plan": self.plan, "icons": self.icons, "cells": self.cells, "borders": self.borders, "outlines": self.outlines,
        }

    def find_links(self, which, paths):
        """Ask for the links in any of these files that have not been asked about."""
        side, known = (self.old, self.new)[which], self.linked[which]
        wanted = sorted(set(paths) & set(side.files) - known.keys())
        if not wanted:
            return
        known.update({path: {} for path in wanted})
        for link in self.plugin.request("links", root=str(side.root), files=side.files,
                                        paths=wanted)["links"]:
            known[link["file"]].setdefault(link["line"], []).append(link)

    def links(self, which, path):
        """{line number: links} for one file, old (0) or new (1)."""
        self.find_links(which, [path])
        return self.linked[which].get(path, {})

    def source(self, id):
        """One definition's diff, or None if there is no such symbol in this analysis."""
        previous = self.before.get(id)
        current = self.diff["symbols"].get(id) or self.after.get(id)
        symbol = current or previous
        if not symbol:
            return None
        path, sides, note = symbol["file"], [], None
        unreadable = path in self.broken
        for which, found in enumerate((previous, current)):
            data = self.contents[which].get(path, b"")
            if unreadable:  # its lines are unknown, so show the file
                spans = [[1, len(data.splitlines())]]
                note = "This file could not be read, so here is all of it."
            else:
                spans = found["spans"] if found else []
            links = self.links(which, path) if spans else {}
            sides.append(source.lines(data, spans, path or "", links))
        return self.shown(symbol["name"], symbol["term"], path, sides, note)

    def file(self, path):
        """A whole file's diff, for one that is not on the globe, or None if it is not one."""
        listed = next((f for f in self.diff["files"] if f["path"] == path), None)
        if not listed:
            return None
        old, new = self.files[path]
        note, sides = None, ([], [])
        links = [side.others.get(path) for side in (self.old, self.new)]
        if any(links):
            note = f"This is not a file: {links[1] or links[0]}."
        elif b"\0" in old + new:
            note = "This is a binary file, so there are no lines to show."
        elif max(len(old), len(new)) > source.MAX_BYTES:
            note = "This file is too large to show."
        else:
            sides = [source.whole(data, path, self.links(which, path))
                     for which, data in enumerate((old, new))]
        return self.shown(path.split("/")[-1], listed["role"], path, sides, note)

    def shown(self, name, term, path, sides, note):
        """What a code window is sent."""
        rows = source.rows(*sides)
        if len(rows) > source.LIMIT:
            note = f"Only the first {source.LIMIT:,} of {len(rows):,} lines are shown."
        return {"name": name, "term": term, "path": path, "rows": rows[:source.LIMIT], "note": note}

    def fingerprint(self, id, inside=False):
        """A summary of this code that differs once the code does. KeyError if there is none.

        A change to something inside it counts only if `inside` is true.
        """
        symbols = self.diff["symbols"]
        if id not in symbols:
            if any(s["id"] == id for s in self.diff["removed"]):
                return "removed"
            return hashlib.sha256(self.files[id][1]).hexdigest()
        hashes = []
        for other, symbol in symbols.items():
            if other == id or inside and self.is_inside(other, id):
                hashes.append([other, symbol["hashes"]])
                if symbol["unreadable"]:  # so its own hashes say nothing
                    data = self.contents[1].get(symbol["file"], b"")
                    hashes.append(hashlib.sha256(data).hexdigest())
        return hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()

    def is_inside(self, id, ancestor):
        """Whether one symbol holds another. A module does not hold its submodules."""
        symbols = self.diff["symbols"]
        while id in symbols and symbols[id]["kind"] != "container":
            id = symbols[id]["parent"]
            if id == ancestor:
                return True
        return False

    def references(self):
        """The lines between symbols, plus states that changed. Traced once."""
        if self.traced is None:
            self.traced = trace(self)
        return self.traced

    def ask(self, side, ids):
        # The names of what was removed, so that code still using them is noticed.
        gone = sorted({s["name"] for s in self.diff["removed"]})
        return self.plugin.request("references", root=str(side.root), files=side.files,
                                   symbols=ids, gone=gone)

    def lines(self, edges, to="at"):
        """Edges that have both ends on the globe, with the path to draw.

        `to` is which of a place's points to join: its city ("at") or its name ("label").
        """
        lines = []
        for edge in edges:
            ends = [self.places.get(edge[end]) for end in ("source", "target")]
            if all(ends):
                lines.append({**edge, "path": geometry.line(ends[0][to], ends[1][to])})
        return lines

    def counts(self):
        return Counter(s["state"] for s in self.diff["symbols"].values())

    def close(self):
        self.scratch.cleanup()
